"""调整分录行明细维度（spec adjustment-detail-dimensions）。

判据：①规范化：只认五个键、去空白、空值丢弃、过长 / 未知键 / 非文字值拒绝 ②登记表覆盖 D~N 主底稿全部科目码、键 / 来源合法、
底稿明细条目与字段在前端存在、最长前缀优先 ③创建 / 修改 / 响应带维度往返 ④底稿同步：只改维度算内容变化；没带维度的签名与升级前一致
⑤D1：类别（票据种类）维度精确定到种类行，写错种类不分配 ⑥导入：维度列读回、不合法写进错误。
"""
from __future__ import annotations

import json
import re
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.audit_platform_models import AccountCategory, AccountChart, AccountDirection, AccountSource, AdjustmentType
from app.models.audit_platform_schemas import AdjustmentCreate, AdjustmentLineItem, AdjustmentSyncLineItem, AdjustmentUpdate
from app.models.base import Base
from app.models.core import Project, ProjectStatus, ProjectType
from app.services import adjustment_detail_dims as dd

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON
ROOT = Path(__file__).resolve().parents[2]
USER_ID = uuid.uuid4()


# ── ① 规范化 ────────────────────────────────────────────────────────────────


def test_normalize_keeps_known_keys_trims_and_drops_empty() -> None:
    assert dd.normalize_dims({"aging": " 1-2年 ", "counterparty": "阜阳市人民医院", "item": "  ", "category": None}) == {
        "counterparty": "阜阳市人民医院", "aging": "1-2年"}
    assert list(dd.normalize_dims({"aging": "1年以内", "counterparty": "甲"})) == ["counterparty", "aging"], "键序固定"
    assert dd.normalize_dims({}) is None and dd.normalize_dims(None) is None and dd.normalize_dims({"item": ""}) is None
    assert dd.normalize_dims('{"category": "银行承兑汇票"}') == {"category": "银行承兑汇票"}


@pytest.mark.parametrize("raw, message", [
    ({"customer": "甲"}, "未知的明细维度"), ({"item": "x" * 101}, "超过 100 字"), ({"item": ["a"]}, "必须是文字"),
    (["a"], "必须是"), ("{bad", "不是合法 JSON"), ({"item": True}, "必须是文字"),
])
def test_normalize_rejects_bad_input_with_chinese_reason(raw, message) -> None:
    with pytest.raises(dd.DetailDimsError, match=message):
        dd.normalize_dims(raw)


def test_schema_rejects_bad_dims_with_422_style_error() -> None:
    with pytest.raises(ValueError, match="未知的明细维度"):
        AdjustmentLineItem(standard_account_code="1122", detail_dims={"customer": "甲"})
    line = AdjustmentSyncLineItem(account_name="应收账款", detail_dims={"counterparty": " 甲 "})
    assert line.detail_dims == {"counterparty": "甲"}


# ── ② 登记表 ────────────────────────────────────────────────────────────────


def _mapping() -> dict[str, list[str]]:
    data = json.loads((ROOT / "backend/data/wp_account_mapping.json").read_text("utf-8"))["mappings"]
    return {m["wp_code"]: m["account_codes"] for m in data if re.fullmatch(r"[D-N]\d+", m["wp_code"])}


#: 备抵 / 减值科目（不在 wp_account_mapping 的主码里，但调整常见）→ 所属底稿
CONTRA = {"1231-01": "D1", "1231-02": "D2", "1231-03": "K1", "1231-04": "F1", "1231-05": "D6", "1142": "D6", "1512": "G7",
          "1124": "D5", "2702": "L5"}


def test_registry_covers_every_d_to_n_primary_account_code() -> None:
    mapping = _mapping()
    registered = {e["prefix"]: e["wp_code"] for e in dd.load_registry()}
    missing = sorted(f"{wp}:{code}" for wp, codes in mapping.items() if wp[0] in "DEFGHIJKLMN"
                     for code in codes if code not in registered and not re.fullmatch(r"[DFHL]0", wp))
    assert not missing, f"D~N 主底稿科目码没登记明细维度：{missing}"
    for prefix, wp in registered.items():
        assert prefix in mapping.get(wp, []) or CONTRA.get(prefix) == wp, f"{prefix} 登记在 {wp}，但该底稿科目映射里没有它"


def test_registry_keys_and_wp_rows_sources_exist_in_frontend() -> None:
    front = ROOT / "audit-platform/frontend/src"
    texts = [p.read_text("utf-8", errors="replace") for p in front.rglob("*") if p.suffix in (".ts", ".vue")
             and "__tests__" not in p.parts]
    for entry in dd.load_registry():
        assert entry["dims"], f"{entry['prefix']} 没登记维度"
        for dim in entry["dims"]:
            assert dim["key"] in dd.DIM_KEYS
            for src in dim["sources"]:
                if src["type"] != "wp_rows":
                    continue
                files = [t for t in texts if f"'{src['item_id']}'" in t or f'"{src["item_id"]}"' in t]
                assert files, f"{entry['prefix']}: 前端没有条目 {src['item_id']}"
                assert any(re.search(rf"\b{src['field']}\b", t) for t in files), (
                    f"{entry['prefix']}: {src['item_id']} 所在文件里没有字段 {src['field']}")


def test_entry_for_prefers_the_longest_prefix_and_accepts_raw_code_forms() -> None:
    assert dd.entry_for("1231-02")["wp_code"] == "D2" and dd.entry_for("1231.02")["wp_code"] == "D2"
    assert dd.entry_for("1122")["wp_code"] == "D2" and dd.entry_for("1122.01")["wp_code"] == "D2"
    assert dd.entry_for("1601")["dims"][0]["label"] == "资产类别"
    assert dd.entry_for("9999") is None
    assert dd.aging_key("1-2年", [("within1", "1年以内"), ("y1to2", "1-2年")]) == "y1to2"
    assert dd.aging_key("1年以内（含1年）", [("within1", "1年以内"), ("y1to2", "1-2年")]) == "within1"
    assert dd.aging_key("10年", [("within1", "1年以内")]) is None
    # 包含关系兜底只认唯一命中：「1年」同时含在两个段名里 ⇒ 不猜
    assert dd.aging_key("1年", [("within1", "1年以内"), ("over1", "1年以上")]) is None


@pytest.mark.asyncio
async def test_wp_row_options_skip_subtotal_rows_and_dedupe() -> None:
    """底稿明细行候选值去掉小计 / 合计行（「客户类型组合小计」不是可选的客户类型）。"""
    rows = [json.dumps([{"label": "客户类型组合小计"}, {"label": "应收国有企业客户组合"}, {"label": "合计"},
                        {"label": " 应收国有企业客户组合 "}, {"label": ""}], ensure_ascii=False), "not json"]

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return rows

    class _Db:
        async def execute(self, *_a, **_k):
            return _Result()

    got = await dd._wp_row_options(_Db(), "p", "D2", "D2-bd-customer-rows", "label")
    assert got == ["应收国有企业客户组合"]


def test_nested_prefixes_resolve_to_the_longest_regardless_of_file_order(tmp_path, monkeypatch) -> None:
    """登记表里先写短前缀（1231 坏账准备总科目）、后写长前缀（1231-02 应收账款坏账）⇒ 仍取长前缀。"""
    reg = tmp_path / "dims.json"
    reg.write_text(json.dumps({"entries": [
        {"prefix": "1231", "wp_code": "D9", "label": "坏账准备", "dims": []},
        {"prefix": "1231-02", "wp_code": "D2", "label": "坏账准备-应收账款", "dims": []},
    ]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(dd, "REGISTRY_PATH", reg)
    dd.load_registry.cache_clear()
    try:
        assert dd.entry_for("1231-02")["wp_code"] == "D2" and dd.entry_for("123102")["wp_code"] == "D2"
        assert dd.entry_for("1231-01")["wp_code"] == "D9"
    finally:
        dd.load_registry.cache_clear()


# ── ③④ 写入链路 ────────────────────────────────────────────────────────────

_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session


@pytest_asyncio.fixture
async def pid(db: AsyncSession):
    project = Project(id=uuid.uuid4(), name="维度测试_2025", client_name="维度测试", project_type=ProjectType.annual,
                      status=ProjectStatus.planning, created_by=USER_ID)
    db.add(project)
    await db.flush()
    for code, name, cat in [("1122", "应收账款", AccountCategory.asset), ("6001", "主营业务收入", AccountCategory.revenue)]:
        db.add(AccountChart(project_id=project.id, account_code=code, account_name=name, direction=AccountDirection.debit,
                            level=1, category=cat, source=AccountSource.standard))
    await db.commit()
    return project.id


def _lines(dims):
    return [AdjustmentLineItem(standard_account_code="1122", debit_amount=Decimal("30"), detail_dims=dims),
            AdjustmentLineItem(standard_account_code="6001", credit_amount=Decimal("30"))]


@pytest.mark.asyncio
async def test_create_update_and_response_round_trip_dims(db, pid) -> None:
    from app.services.adjustment_service import AdjustmentService

    svc = AdjustmentService(db)
    dims = {"counterparty": "阜阳市人民医院", "aging": "1-2年"}
    created = await svc.create_entry(pid, AdjustmentCreate(adjustment_type=AdjustmentType.aje, year=2025, description="补记",
                                                           line_items=_lines(dims)), USER_ID)
    assert created.line_items[0].detail_dims == dims and created.line_items[1].detail_dims is None
    listed = await svc.list_entries(pid, 2025)
    items = listed["items"] if isinstance(listed, dict) else listed
    assert items[0]["line_items"][0]["detail_dims"] == dims, "列表（导出 / 带入都读它）带维度"
    updated = await svc.update_entry(pid, created.entry_group_id, AdjustmentUpdate(
        expected_revision=created.content_revision, line_items=_lines({"counterparty": "人民医院"})), USER_ID)
    assert updated.line_items[0].detail_dims == {"counterparty": "人民医院"}


def test_sync_signature_includes_dims_but_is_unchanged_without_them() -> None:
    from app.services.adjustment_sync_service import AdjustmentSyncService as S

    plain = [AdjustmentSyncLineItem(account_name="应收账款", debit_amount=Decimal("30")),
             AdjustmentSyncLineItem(account_name="主营业务收入", credit_amount=Decimal("30"))]
    with_dims = [plain[0].model_copy(update={"detail_dims": {"counterparty": "甲"}}), plain[1]]
    sig = S._compute_content_signature(AdjustmentType.aje, "x", ["1122", "6001"], plain)
    assert sig != S._compute_content_signature(AdjustmentType.aje, "x", ["1122", "6001"], with_dims), "只改维度也算变化"

    class Row:  # 升级前写入的行：没有 detail_dims
        def __init__(self, code, name, d, c):
            self.standard_account_code, self.account_name, self.report_line_code = code, name, None
            self.debit_amount, self.credit_amount, self.detail_dims = Decimal(d), Decimal(c), None

    head = type("H", (), {"adjustment_type": AdjustmentType.aje, "description": "x"})()
    existing = S._compute_existing_signature([head], [Row("1122", "应收账款", "30", "0"), Row("6001", "主营业务收入", "0", "30")])
    assert existing == sig, "没带维度的签名与升级前一致 ⇒ 历史底稿分录不会被判内容变化而退回草稿"


# ── ⑤ D1 按票据种类 ─────────────────────────────────────────────────────────


def test_d1_note_type_dim_targets_the_category_row_exactly() -> None:
    from app.services.formula_hub import d1_adjustment_bringin as b

    cats = [{"slug": "bank", "label": "银行承兑汇票"}, {"slug": "trade", "label": "商业承兑汇票"}]
    assert b._target_slug({"names": ["应收票据"], "dims": {"category": "商业承兑汇票"}}, cats, ["bank", "trade"]) == ("trade", "")
    slug, reason = b._target_slug({"names": ["应收票据-银行承兑"], "dims": {"category": "财务公司承兑汇票"}}, cats, ["bank"])
    assert slug is None and "财务公司承兑汇票" in reason, "写了维度就按维度，不回落到科目名猜"
    assert b._target_slug({"names": ["应收票据-银行承兑"]}, cats, ["bank", "trade"]) == ("bank", ""), "没维度照旧按名称"


def test_d1_missing_note_type_is_inserted_into_d1_2_and_removed_when_unused() -> None:
    """分录写的票据种类 D1-2 没有 ⇒ 插一行该种类；分录撤回、台账也不再记它、且没人补录金额 ⇒ 删掉。"""
    from app.services.formula_hub import d1_adjustment_bringin as b

    base = {"D1-cat-rows": {"remark": json.dumps([{"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 10}],
                                                 ensure_ascii=False)}}
    group = {"group_id": "g1", "type": "aje", "net": 5, "names": [], "descriptions": [], "no": "A1",
             "parts": [{"net": 5, "dims": {"category": "信用证"}, "names": []}]}
    raw = b.reconcile_categories(base, [group])
    rows = json.loads(raw)
    assert [r["category"] for r in rows] == ["银行承兑汇票", "信用证"] and rows[1]["insertedBy"] == "adjustment"
    state = {"D1-cat-rows": {"remark": raw}}
    assert b.reconcile_categories(state, [group]) is None, "已有该种类 ⇒ 不重复插"
    slug_key = "gross-" + __import__("app.services.formula_hub.linkage_d1", fromlist=["x"]).category_slug(
        rows[1]["rowId"], "信用证")
    with_ledger = {**state, b.LEDGER_KEY: {"remark": json.dumps({"g1": {"by": "backend", "parts": [
        {"rowKey": slug_key, "field": "current-aje", "amount": 5}]}})}}
    assert b.reconcile_categories(with_ledger, []) is None, "台账还记着（本次才冲回）⇒ 这次先不删"
    assert [r["category"] for r in json.loads(b.reconcile_categories(state, []))] == ["银行承兑汇票"]


# ── ⑥ 导入 ─────────────────────────────────────────────────────────────────


def test_import_rows_read_dim_columns_and_report_bad_values() -> None:
    from app.services.adjustment_import_service import AccountResolver, build_import_groups

    resolver = AccountResolver({"1122", "6001"}, {"应收账款": "1122", "主营业务收入": "6001"}, {})
    rows = [{"编号": "A1", "类型": "AJE", "摘要": "补记", "二级科目名称": "应收账款", "借方金额": 30, "往来单位": "甲",
             "账龄段": "1-2年"},
            {"编号": "A1", "类型": "AJE", "摘要": "补记", "二级科目名称": "主营业务收入", "贷方金额": 30},
            {"编号": "A2", "类型": "AJE", "摘要": "坏", "二级科目名称": "应收账款", "借方金额": 1, "项目": "x" * 101},
            {"编号": "A2", "类型": "AJE", "摘要": "坏", "二级科目名称": "主营业务收入", "贷方金额": 1}]
    groups, _w = build_import_groups(rows, resolver)
    by = {g.key: g for g in groups}
    assert by["A1"].lines[0].dims == {"counterparty": "甲", "aging": "1-2年"} and by["A1"].lines[1].dims is None
    assert any("超过 100 字" in e for e in by["A2"].pre_errors)
