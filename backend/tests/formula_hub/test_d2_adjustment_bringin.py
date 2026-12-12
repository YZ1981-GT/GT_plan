"""D2：已审批 1122 调整 → D2-2 客户行 AJE / RJE（spec formula-hub-data-chain-closure §8.11）。

判据：①分录写到唯一客户名才分配（长名优先、多客户 / 没写客户 / 同名多行 / 已录同类调整不分配并写原因）②目标格 = 当前 + 净额、
重算期末审定 ③台账防重复；撤回 / 金额变了冲回补足；手工带入的组不动 ④旧页面保存冲回写前值时补回 ⑤D2-1 SUMIF 跟着变。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d2_adjudication
from app.services.formula_hub import d2_adjustment_bringin as b
from app.services.formula_hub.d2_detail_seed import recalc_row
from tests.formula_hub.test_d2_push_note import env  # noqa: F401


def _rows():
    rows = [{"rowId": "r1", "customerName": "阜阳市人民医院", "creditRiskClassification": "账龄组合", "priorUnadjusted": 100,
             "debitOccurrence": 0, "creditOccurrence": 0, "currentAje": 0, "currentRje": 0},
            {"rowId": "r2", "customerName": "人民医院", "creditRiskClassification": "单项计提", "priorUnadjusted": 50,
             "debitOccurrence": 0, "creditOccurrence": 0, "currentAje": 0, "currentRje": 0}]
    return [recalc_row(r) for r in rows]


def _g(gid, net, names=(), desc=(), typ="aje"):
    return {"group_id": gid, "type": typ, "net": net, "names": list(names), "descriptions": list(desc), "no": gid.upper()}


def _remarks(rows=None, ledger=None):
    out = {d2_adjudication.DETAIL_ITEM: json.dumps(rows if rows is not None else _rows(), ensure_ascii=False)}
    if ledger is not None:
        out[b.LEDGER_ITEM] = json.dumps(ledger, ensure_ascii=False)
    return out


def _by_id(raw):
    return {r["rowId"]: r for r in json.loads(raw)}


def test_applies_to_the_unique_customer_named_in_the_entry_longest_name_wins() -> None:
    detail, ledger, results = b.plan(_remarks(), [_g("g1", 30, ["应收账款-阜阳市人民医院"])])
    rows = _by_id(detail)
    assert rows["r1"]["currentAje"] == 30 and rows["r1"]["currentAudited"] == 130 and rows["r2"]["currentAje"] == 0
    assert results[0]["status"] == "applied" and results[0]["customer"] == "阜阳市人民医院"
    stored = json.loads(ledger)
    assert {k: stored["g1"][k] for k in ("by", "rowId", "customer", "field", "type", "amount", "parts")} == {
        "by": "backend", "rowId": "r1", "customer": "阜阳市人民医院", "field": "currentAje", "type": "aje", "amount": 30,
        "parts": [{"rowKey": "r1", "field": "currentAje", "amount": 30}]}
    assert stored["_cells"] == {"r1|currentAje": [0, 30]}
    assert results[0]["by"] == "name" and "账龄" in results[0]["hint"], "没带维度 ⇒ 标明按摘要猜、账龄要人工分配"
    model = d2_adjudication.totals_from_remarks({d2_adjudication.DETAIL_ITEM: detail})
    assert next(c for c in model["classes"] if c["rowKey"] == "aging")["current"]["aje"] == 30, "D2-1 SUMIF 跟着变"


def test_ambiguous_or_unnamed_or_already_adjusted_rows_are_skipped_with_reason() -> None:
    rows = _rows() + [{**_rows()[1], "rowId": "r3"}]
    _d, _l, results = b.plan(_remarks(rows), [_g("dup", 5, ["人民医院"]), _g("none", 5, ["应收账款"]),
                                              _g("two", 5, ["阜阳市人民医院"], ["及人民医院"])])
    by = {r["group_id"]: r for r in results}
    assert by["dup"]["status"] == "skipped" and "有多行" in by["dup"]["reason"]
    assert by["none"]["status"] == "skipped" and "没写到" in by["none"]["reason"]
    assert by["two"]["status"] == "applied", "「人民医院」被「阜阳市人民医院」包含 ⇒ 只算长名"
    pre = _rows()
    pre[0]["currentRje"] = 7
    _d, _l, results = b.plan(_remarks(pre), [_g("rje", 5, ["阜阳市人民医院"], typ="rje")])
    assert results[0]["status"] == "skipped" and "已录RJE" in results[0]["reason"]


def test_revoked_or_changed_groups_are_reverted_and_manual_groups_untouched() -> None:
    detail, ledger, _r = b.plan(_remarks(), [_g("g1", 30, ["阜阳市人民医院"])])
    state = {d2_adjudication.DETAIL_ITEM: detail, b.LEDGER_ITEM: ledger}
    again, ledger2, _r = b.plan(state, [_g("g1", 30, ["阜阳市人民医院"])])
    assert again is None and ledger2 is None, "台账已有、金额没变 ⇒ 不重复带入"
    changed, ledger3, results = b.plan(state, [_g("g1", 45, ["阜阳市人民医院"])])
    assert _by_id(changed)["r1"]["currentAje"] == 45, "金额变了 ⇒ 冲回 30 再带入 45"
    assert {r["status"] for r in results} == {"reverted", "applied"}
    revoked, ledger4, _r = b.plan(state, [])
    assert _by_id(revoked)["r1"]["currentAje"] == 0 and "g1" not in json.loads(ledger4)
    manual = {d2_adjudication.DETAIL_ITEM: json.dumps(_rows()), b.LEDGER_ITEM: json.dumps({"g9": {"by": "manual"}})}
    assert b.plan(manual, [])[0] is None and b.plan(manual, [_g("g9", 9, ["阜阳市人民医院"])])[0] is None


def test_stale_page_overwrite_is_restored_and_user_edit_is_accepted() -> None:
    detail, ledger, _r = b.plan(_remarks(), [_g("g1", 30, ["阜阳市人民医院"])])
    stale = json.loads(detail)
    stale[0]["currentAje"] = 0  # 旧页面整批保存冲回写前值
    restored, _l, results = b.plan({d2_adjudication.DETAIL_ITEM: json.dumps(stale), b.LEDGER_ITEM: ledger},
                                   [_g("g1", 30, ["阜阳市人民医院"])])
    assert _by_id(restored)["r1"]["currentAje"] == 30 and results[0]["status"] == "restored"
    edited = json.loads(detail)
    edited[0]["currentAje"] = 31  # 审计师又改了
    none, ledger2, _r = b.plan({d2_adjudication.DETAIL_ITEM: json.dumps(edited), b.LEDGER_ITEM: ledger},
                               [_g("g1", 30, ["阜阳市人民医院"])])
    assert none is None and "_cells" not in json.loads(ledger2), "接受人工修改、不再跟踪"


SEGMENTS = [("within1", "1年以内", 0), ("y1to2", "1-2年", 366)]


def _part(net, dims=None, names=()):
    return {"net": net, "dims": dims or {}, "names": list(names)}


def test_detail_dims_target_the_customer_and_aging_segment_exactly() -> None:
    """分录行带往来单位 + 账龄段 ⇒ 按维度精确定到客户行，金额同时加到该行这一段审定账龄；摘要写别的客户也不影响。"""
    rows = _rows()
    rows[0]["agingAudited"] = {"within1": 100, "y1to2": 0}
    group = {**_g("g1", 30, ["应收账款"], ["补记人民医院收入"]),
             "parts": [_part(30, {"counterparty": "阜阳市人民医院", "aging": "1-2年"}, ["应收账款"])]}
    detail, ledger, results = b.plan(_remarks(rows), [group], SEGMENTS)
    row = _by_id(detail)["r1"]
    assert row["currentAje"] == 30 and row["agingAudited"] == {"within1": 100, "y1to2": 30}
    assert results[0]["by"] == "dims" and "hint" not in results[0]
    stored = json.loads(ledger)
    assert stored["_cells"]["r1|agingAudited.y1to2"] == [0, 30]
    reverted, _l, results = b.plan({d2_adjudication.DETAIL_ITEM: detail, b.LEDGER_ITEM: ledger}, [], SEGMENTS)
    assert _by_id(reverted)["r1"]["agingAudited"]["y1to2"] == 0 and _by_id(reverted)["r1"]["currentAje"] == 0


def test_group_parts_are_allocated_separately_and_all_or_nothing() -> None:
    """一组里两行分别是两个客户（净额 0 的客户间重分类）⇒ 各写各的；有一行的客户不在明细 ⇒ 整组不带入。"""
    group = {**_g("g1", 0, typ="rje"), "parts": [_part(20, {"counterparty": "阜阳市人民医院"}),
                                                  _part(-20, {"counterparty": "人民医院"})]}
    detail, _l, results = b.plan(_remarks(), [group], SEGMENTS)
    rows = _by_id(detail)
    assert rows["r1"]["currentRje"] == 20 and rows["r2"]["currentRje"] == -20 and results[0]["status"] == "applied"
    bad = {**group, "parts": [_part(20, {"counterparty": "新客户"}), _part(-20, {"counterparty": "人民医院", "aging": "9年"})]}
    detail, _l, results = b.plan(_remarks(), [bad], SEGMENTS)
    assert detail is None and results[0]["status"] == "skipped" and "9年" in results[0]["reason"], (
        "有一部分定不了 ⇒ 整组不带入，前一部分刚插的行也不留")


def test_missing_counterparty_inserts_a_row_and_revoke_removes_it() -> None:
    """分录的往来单位不在 D2-2 ⇒ 插一行（组合 / 账龄段取自维度，D2-1 按组合 SUMIF）；撤回后该行全为 0 ⇒ 删掉。"""
    group = {**_g("g1", 40), "parts": [_part(40, {"counterparty": "合肥新客户", "classification": "账龄组合",
                                                  "aging": "1年以内"})]}
    detail, ledger, results = b.plan(_remarks(), [group], SEGMENTS)
    rows = json.loads(detail)
    new = next(r for r in rows if r["customerName"] == "合肥新客户")
    assert new["currentAje"] == 40 and new["currentAudited"] == 40 and new["agingAudited"]["within1"] == 40
    assert new["creditRiskClassification"] == "账龄组合" and results[0]["inserted"] == ["合肥新客户"]
    model = d2_adjudication.totals_from_remarks({d2_adjudication.DETAIL_ITEM: detail})
    assert next(c for c in model["classes"] if c["rowKey"] == "aging")["current"]["aje"] == 40, "D2-1 跟着变"
    assert json.loads(ledger)["g1"]["inserted"] == [new["rowId"]]
    again, ledger2, _r = b.plan({d2_adjudication.DETAIL_ITEM: detail, b.LEDGER_ITEM: ledger}, [group], SEGMENTS)
    assert again is None and ledger2 is None, "再跑不重复插行"
    reverted, _l, _r = b.plan({d2_adjudication.DETAIL_ITEM: detail, b.LEDGER_ITEM: ledger}, [], SEGMENTS)
    assert "合肥新客户" not in {r["customerName"] for r in json.loads(reverted)}, "撤回后插的行删掉"
    edited = json.loads(detail)
    next(r for r in edited if r["customerName"] == "合肥新客户")["priorUnadjusted"] = 5  # 有人在这行补了数
    kept, _l, _r = b.plan({d2_adjudication.DETAIL_ITEM: json.dumps(edited), b.LEDGER_ITEM: ledger}, [], SEGMENTS)
    assert "合肥新客户" in {r["customerName"] for r in json.loads(kept)}, "补录过的行不删"
    no_class = {**_g("g2", 5), "parts": [_part(5, {"counterparty": "无组合客户"})]}
    _d, _l, results = b.plan(_remarks(), [no_class], SEGMENTS)
    assert "没有信用风险组合" in results[0]["hint"]


def test_dims_change_reverts_and_reapplies_and_legacy_ledger_still_matches() -> None:
    """同一组改了往来单位（金额不变）⇒ 冲回旧客户、带到新客户；升级前的台账条目（没有签名）按净额比，不会被重带。"""
    first = {**_g("g1", 30), "parts": [_part(30, {"counterparty": "阜阳市人民医院"})]}
    detail, ledger, _r = b.plan(_remarks(), [first], SEGMENTS)
    moved = {**first, "parts": [_part(30, {"counterparty": "人民医院"})]}
    again, _l, results = b.plan({d2_adjudication.DETAIL_ITEM: detail, b.LEDGER_ITEM: ledger}, [moved], SEGMENTS)
    rows = _by_id(again)
    assert rows["r1"]["currentAje"] == 0 and rows["r2"]["currentAje"] == 30
    assert {r["status"] for r in results} == {"reverted", "applied"}
    legacy_rows = _rows()
    legacy_rows[0]["currentAje"] = 30
    legacy = {"g1": {"by": "backend", "rowId": "r1", "customer": "阜阳市人民医院", "field": "currentAje", "type": "aje",
                     "amount": 30}}
    none, ledger2, _r = b.plan(_remarks(recalc_rows(legacy_rows), legacy), [_g("g1", 30, ["阜阳市人民医院"])], SEGMENTS)
    assert none is None and ledger2 is None
    reverted, _l, _r = b.plan(_remarks(recalc_rows(legacy_rows), legacy), [], SEGMENTS)
    assert _by_id(reverted)["r1"]["currentAje"] == 0, "旧台账也能冲回"


def recalc_rows(rows):
    return [recalc_row(r) for r in rows]


def test_single_row_detail_takes_unnamed_entries() -> None:
    detail, _l, results = b.plan(_remarks(_rows()[:1]), [_g("g1", -10, ["应收账款"])])
    assert _by_id(detail)["r1"]["currentAje"] == -10 and results[0]["status"] == "applied"


async def test_linkage_brings_approved_adjustment_into_d2_2_and_reverts_on_revoke(env, monkeypatch) -> None:  # noqa: F811
    """统一刷新 / 审批事件的关联一步：已审批 1122 调整带入 D2-2 客户行，D2-1 跟着变；撤回后冲回。"""
    import uuid

    import sqlalchemy as sa

    from app.models.audit_platform_models import Adjustment, AdjustmentEntry, TrialBalance
    from app.models.base import Base
    from app.models.formula_value_models import FormulaValueProvenance, FormulaValueRun
    from app.services.formula_hub import linkage_d2
    from app.services.formula_hub.table_linkage import ADJUSTMENT_LINKED, link_workpaper
    from app.services.formula_push.engine import _read_entries
    from tests.formula_hub.test_d2_push_note import _seed_d2

    assert ADJUSTMENT_LINKED["D2"] == ("1122", "1231-02"), "审批 / 撤回 1122 或坏账准备-应收账款调整时重新关联 D2"
    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[
            FormulaValueRun.__table__, FormulaValueProvenance.__table__, TrialBalance.__table__, Adjustment.__table__,
            AdjustmentEntry.__table__]))
        await db.commit()
    await _seed_d2(env, {"D2-detail-rows": _rows()})

    async def segments(*_a):
        return [("within1", "1年以内", 0)]

    async def no_tb(*_a):
        return None

    monkeypatch.setattr(linkage_d2, "_segments", segments)
    monkeypatch.setattr(linkage_d2, "_tb_1122", no_tb)
    gid = uuid.uuid4()
    async with env.factory() as db:
        for line_no, (no, code, name, debit, credit) in enumerate((("AJE-1", "1122", "应收账款-阜阳市人民医院", 30, 0),
                                                                    ("AJE-1", "6001", "主营业务收入", 0, 30)), start=1):
            adj_id = uuid.uuid4()
            db.add(Adjustment(id=adj_id, project_id=env.pid, year=2025, company_code="001", adjustment_no=no,
                              adjustment_type="aje", account_code=code, account_name=name, debit_amount=debit,
                              credit_amount=credit, entry_group_id=gid, review_status="approved", created_by=env.user_id
                              if hasattr(env, "user_id") else uuid.uuid4()))
            await db.flush()
            db.add(AdjustmentEntry(adjustment_id=adj_id, entry_group_id=gid, line_no=line_no, standard_account_code=code,
                                   account_name=name, debit_amount=debit, credit_amount=credit))
        await db.commit()

    async def detail():
        async with env.factory() as db:
            snap = await _read_entries(db, env.d2_wp_id, "D2")
        return {k: v for k, (v, _ver) in snap.items()}

    async with env.factory() as db:
        first = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
    assert first["status"] == "linked" and first["adjustments"][0]["status"] == "applied"
    remarks = await detail()
    model = d2_adjudication.totals_from_remarks(remarks)
    assert next(c for c in model["classes"] if c["rowKey"] == "aging")["current"]["aje"] == 30
    async with env.factory() as db:
        again = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
    assert again["status"] == "unchanged"
    async with env.factory() as db:
        await db.execute(sa.update(Adjustment).where(Adjustment.entry_group_id == gid).values(review_status="draft"))
        await db.commit()
        revoked = await link_workpaper(db, env.pid, 2025, "D2")
        await db.commit()
    assert revoked["status"] == "linked" and revoked["adjustments"][0]["status"] == "reverted"
    assert _by_id((await detail())[d2_adjudication.DETAIL_ITEM])["r1"]["currentAje"] == 0


def test_ledger_entry_whose_target_row_is_gone_is_voided_and_reapplied_to_current_rows() -> None:
    """明细重新导入 / 种子换了行（rowId 变了）⇒ 台账里的目标行不在明细里：原先一直当「已带入」，调整静默丢失。"""
    detail, ledger, _r = b.plan(_remarks(), [_g("g1", 30, ["阜阳市人民医院"])])
    reimported = [{**r, "rowId": f"new-{r['rowId']}"} for r in _rows()]  # 重新导入：同客户、新 rowId、不含调整
    again, ledger2, results = b.plan({d2_adjudication.DETAIL_ITEM: json.dumps(reimported), b.LEDGER_ITEM: ledger},
                                     [_g("g1", 30, ["阜阳市人民医院"])])
    rows = _by_id(again)
    assert rows["new-r1"]["currentAje"] == 30 and rows["new-r1"]["currentAudited"] == 130
    by = [r["status"] for r in results]
    assert by == ["reverted", "applied"] and "不在明细里" in results[0]["reason"]
    assert json.loads(ledger2)["g1"]["rowId"] == "new-r1"
    # 目标行还在 ⇒ 照旧不动（不能因为这条规则反复冲回 / 带入）
    assert b.plan({d2_adjudication.DETAIL_ITEM: again, b.LEDGER_ITEM: ledger2}, [_g("g1", 30, ["阜阳市人民医院"])])[:2] == (None, None)
