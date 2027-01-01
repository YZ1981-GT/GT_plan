"""整张底稿裁剪判定（spec trim-refresh-sampling-defect-closure R1）。

表级裁剪键是模板页签编码，底稿编码来自 wp_account_mapping，同号不同义（页签 D2-6 ≠ 底稿 D2-6 整册）。
整张底稿只在「程序行粗裁裁掉了它」或「打开后显示的页签全部已裁」时算已裁。
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

import app.models  # noqa: E402, F401
from app.models.base import Base, ProjectStatus  # noqa: E402
from app.models.core import Project  # noqa: E402
from app.models.procedure_models import ProcedureInstance, WorkpaperSheetTrim  # noqa: E402
from app.models.workpaper_models import WorkpaperSheetClassification as Cls  # noqa: E402
from app.services import sheet_trim_state as sts  # noqa: E402
from app.services.c_class_trim_profile import load_profile  # noqa: E402
from app.services.procedure_scope_retention import TrimmedScope  # noqa: E402

REASON = "C 类业务按简化方案裁剪"
#: 与真库分类表一致的整册页签键（去掉底稿目录）
D2_INSPECTION = frozenset({"D2-6", "D2-7", "D2-8", "D2-9", "D2-10", "D2-11", "D2-12", "D2-13", "附注上市", "附注国企"})
E1_IPO = frozenset({"E26A", "E1-26", "E1-27", "E1-28", "E1-29", "E1-30", "E1-31", "E1-32"})


def _judge(trims=(), rows=(), workbooks=None, row_reasons=None) -> sts.WorkpaperTrimJudge:
    state = sts.SheetTrimState(load_profile(), {k: REASON for k in trims}, TrimmedScope.from_rows(rows),
                               dict(row_reasons or {}))
    return sts.WorkpaperTrimJudge(state, dict(workbooks or {}))


C_CLASS_DEFAULT = ("D2-5", "D2-6", "D2-8", "D2-10", "D2-13", "E26A", "E1-26", "E1-27", "E1-28", "E1-29",
                   "E1-30", "E1-31", "E1-32", "F1-6", "K8-5")


@pytest.mark.parametrize("wp_code, workbooks, expected", [
    # 同号不同义：底稿 D2-6 是「D2-6至D2-13」整册，D2-7 检查表等保留 ⇒ 不算整张已裁
    ("D2-6", {"D2-6": D2_INSPECTION}, False),
    # 整册只有一张页签、且已裁 ⇒ 已裁
    ("F1-6", {"F1-6": frozenset({"F1-6"})}, True),
    ("K8-5", {"K8-5": frozenset({"K8-5"})}, True),
    # IPO 专项整册全部默认裁（子程序表 E26A 随组进表级记录）⇒ 已裁
    ("E1-27", {"E1-27": E1_IPO}, True),
    # 编码没有分类记录时按候选回退到母码（与 render-config 同一候选顺序）：K8 整册含审定表 ⇒ 不算；
    # F1-6-1 回退到 F1-6 整册（只有一张已裁页签）⇒ 算
    ("K8-5", {"K8": frozenset({"K8-1", "K8-5", "附注国企"})}, False),
    ("F1-6-1", {"F1-6": frozenset({"F1-6"})}, True),
    # 分类表没有记录 ⇒ 不知道打开后有哪些页签，不算（表级键同号也不算）
    ("D2-5", {}, False),
    # 只有底稿目录 / 旧页签 ⇒ 空集，不算
    ("D2-5", {"D2-5": frozenset()}, False),
])
def test_whole_workpaper_by_displayed_sheets(wp_code, workbooks, expected):
    judge = _judge(trims=C_CLASS_DEFAULT, workbooks=workbooks)
    assert judge.is_trimmed(wp_code) is expected


def test_reason_text_single_and_multi_sheet():
    judge = _judge(trims=C_CLASS_DEFAULT, workbooks={"F1-6": frozenset({"F1-6"}), "E1-26": E1_IPO})
    assert judge.reason("f1-6") == REASON  # 大小写不敏感
    assert judge.reason("E1-26") == f"所含 8 张表均已裁剪：{REASON}"
    assert judge.reason("") is None and judge.reason(None) is None


@pytest.mark.parametrize("wp_code, rows", [
    ("S33-1", [("S33", "skip")]),                              # S 循环粗裁（旧列表口径漏掉）
    ("D2-6至D2-13", [("D2-6至D2-13", "not_applicable")]),        # 区间编码底稿
    ("D2-7", [("D2-6至D2-13", "not_applicable")]),               # 区间成员
    ("B22A-4", [("B22A", "skip")]),                             # 母码行决定
])
def test_coarse_trim_decides_any_code(wp_code, rows):
    judge = _judge(rows=rows, row_reasons={rows[0][0]: "无业务"})
    assert judge.reason(wp_code) == f"随程序行 {rows[0][0]} 裁剪：无业务"


def test_coarse_execute_keeps_even_if_all_sheets_listed():
    """子码自己有执行行：粗裁不裁；页签没有全裁也不裁。"""
    judge = _judge(trims=("D2-6",), rows=[("B22A", "skip"), ("B22A-4", "execute")],
                   workbooks={"D2-6": D2_INSPECTION})
    assert not judge.is_trimmed("B22A-4")
    assert not judge.is_trimmed("D2-6")


# ─── 读分类表 ───────────────────────────────────────────────────────────────


@pytest.fixture
async def db():
    sts.reset_workbook_cache()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    sts.reset_workbook_cache()
    await engine.dispose()


@pytest.mark.asyncio
async def test_load_workbook_sheet_keys_skips_index_and_legacy(db):
    db.add_all([
        Cls(wp_code="d2-6", sheet_name="关联方及交易检查表D2-6"), Cls(wp_code="D2-6", sheet_name="应收账款检查表D2-7"),
        Cls(wp_code="D2-6", sheet_name="底稿目录"), Cls(wp_code="D2-6", sheet_name="GT_Custom"),
        Cls(wp_code="X9", sheet_name="说明（原）"),
    ])
    await db.flush()
    keys = await sts.load_workbook_sheet_keys(db)
    assert keys["D2-6"] == frozenset({"D2-6", "D2-7"})
    assert keys["X9"] == frozenset()  # 有记录但没有可判定页签


@pytest.mark.asyncio
async def test_loader_caches_per_session_and_clear_resets(db):
    project = Project(id=uuid.uuid4(), name="【测试】整张判定", client_name="【测试】整张判定",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    db.add(Cls(wp_code="F1-6", sheet_name="关联方及交易检查表F1-6"))
    await db.flush()
    first = await sts.load_workpaper_trim_judge(db, project.id)
    assert not first.is_trimmed("F1-6")
    assert await sts.load_workpaper_trim_judge(db, str(project.id)) is first
    db.add(WorkpaperSheetTrim(project_id=project.id, trim_key="F1-6", kind="sheet", account_code="F1", reason=REASON))
    db.add(ProcedureInstance(project_id=project.id, audit_cycle="S", procedure_code="S33", wp_code="S33",
                             procedure_name="专项", status="skip", skip_reason="不适用"))
    await db.flush()
    sts.clear_trim_caches(db)
    second = await sts.load_workpaper_trim_judge(db, project.id)
    assert second.is_trimmed("F1-6") and second.is_trimmed("S33-1")


@pytest.mark.asyncio
async def test_try_loader_fails_open_and_strict_loader_raises(db, monkeypatch):
    async def _boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    pid = uuid.uuid4()
    assert await sts.try_load_workpaper_trim_judge(db, pid) is None
    with pytest.raises(RuntimeError):
        await sts.load_workpaper_trim_judge(db, pid)


# ─── Profile 兜底判定（分类表无记录时用清单聚合页签键） ─────────────────────


def test_profile_fallback_when_no_classification():
    """分类表没有记录时，从 Profile 清单兜底聚合 sheet 键。

    D2 科目在清单里有多张表（D2-1 审定表锁定 + D2-2~D2-13 等），其中非锁定表全裁
    才算整科目裁。只裁部分 ⇒ 不算。
    """
    profile = load_profile()
    # 确认 D2 在清单里有非锁定的 sheet 条目
    d2_items = [i for i in profile.items.values() if i.account == "D2" and i.kind == "sheet" and not i.locked]
    assert len(d2_items) > 0, "D2 在清单里应有可裁剪的 sheet"

    # 只裁一部分 D2 的表 ⇒ 分类表无记录时兜底判定应该返回 False
    partial_trims = [d2_items[0].key]
    judge = _judge(trims=partial_trims, workbooks={})
    assert not judge.is_trimmed("D2"), "只裁部分表时 D2 不应判为已裁"

    # 把 D2 所有非锁定表全裁 ⇒ 兜底判定应该返回 True
    all_trims = [i.key for i in d2_items]
    judge_all = _judge(trims=all_trims, workbooks={})
    assert judge_all.is_trimmed("D2"), "所有非锁定表全裁时 D2 应判为已裁"


def test_profile_fallback_not_used_when_classification_exists():
    """分类表有记录时优先用分类表，不用清单兜底。"""
    # 分类表说 D2 有 2 张页签：D2-2（可裁）和 D2-3（可裁），只裁了 D2-2
    # ⇒ D2-3 未裁 ⇒ D2 不算已裁（分类表数据生效）
    judge = _judge(trims=("D2-2",), workbooks={"D2": frozenset({"D2-2", "D2-3"})})
    assert not judge.is_trimmed("D2"), "分类表有记录且部分页签未裁时，D2 不应判为已裁"


def test_profile_fallback_excludes_locked_categories():
    """兜底集合只含非锁定类型的 sheet，审定表/披露表/底稿目录不在其中。"""
    judge = _judge(trims=(), workbooks={})
    keys = judge._profile_sheet_keys("D2")
    profile = load_profile()
    for key in keys:
        item = profile.items.get(key)
        assert item is not None, f"兜底键 {key} 应在清单里"
        assert not item.locked, f"兜底键 {key} 不应是锁定类型（{item.category}）"
