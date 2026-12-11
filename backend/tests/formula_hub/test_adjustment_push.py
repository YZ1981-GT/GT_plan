"""通用关联底稿的已审批调整推送 ``adjustment_push.plan``（spec adjustment-detail-dimensions）。

用 H1 的真实登记（``wp_table_linkage.json``）与同一归一化器：按「类别」维度定审定表行、缺行插行、
组内全有全无、手工台账不动、已录调整不叠加、旧页面覆盖补回、撤回冲回并删插的行。
"""
from __future__ import annotations

import json

from app.services.formula_hub import adjustment_push as ap
from app.services.formula_hub import table_linkage as tl

ENTRY = tl.load_registry()["H1"]
NORMALIZE = tl.NORMALIZERS[ENTRY["detail"]["normalizer"]]


def _row(category: str, **kw):
    return {**ENTRY["row_template"], "rowId": f"row-c-{category}", "category": category, **kw}


def _blocks(cost=None):
    return {"H1-1-cost-rows": cost if cost is not None else [_row("机器设备"), _row("运输设备")],
            "H1-1-dep-rows": [], "H1-1-impair-rows": []}


def _group(gid, net, *parts, type_="aje"):
    return {"group_id": gid, "no": gid.upper(), "type": type_, "net": net,
            "parts": [{"dims": d, "net": n} for d, n in parts]}


def _plan(blocks, ledger, groups):
    return ap.plan(ENTRY, blocks, ledger, groups, NORMALIZE)


def _cost(changed):
    return {r["category"]: r for r in changed["H1-1-cost-rows"]}


def test_category_dim_hits_the_normalized_row_and_missing_category_inserts_before_subtotal():
    cost = [_row("机器设备"), {**_row("小计"), "rowId": "row-c-subtotal", "isSubtotal": True}]
    changed, ledger, results = _plan(_blocks(cost), None, {"1601": [
        _group("g1", 10, ({"category": "运输工具"}, 10)),          # 归一化 ⇒ 运输设备（审定表没有 ⇒ 插行）
        _group("g2", 3, ({"category": " 机器设备 "}, 3)),
    ]})
    rows = changed["H1-1-cost-rows"]
    assert [r["category"] for r in rows] == ["机器设备", "运输设备", "小计"], "插在小计前"
    assert rows[1]["insertedBy"] == "adjustment" and rows[1]["aje"] == 10 and rows[1]["detailMissing"] is True
    assert rows[0]["aje"] == 3
    data = json.loads(ledger)
    assert data["g1@1601"]["inserted"] == ["H1-1-cost-rows:row-c-运输设备"]
    assert {r["status"] for r in results} == {"applied"}


def test_group_is_all_or_nothing_and_rows_inserted_for_a_failed_group_are_dropped():
    changed, ledger, results = _plan(_blocks(), None, {"1601": [
        _group("g1", 15, ({"category": "电子设备"}, 10), ({}, 5)),   # 一部分没带类别 ⇒ 整组不带入
    ]})
    assert changed == {} and ledger is None
    assert results[0]["status"] == "skipped" and "不猜" in results[0]["reason"]
    # 同一块里另有一组成功 ⇒ 块会写回；失败组试插的「办公设备」行不能跟着留下
    changed, ledger, results = _plan(_blocks(), None, {"1601": [
        _group("g1", 15, ({"category": "电子设备"}, 10), ({}, 5)),
        _group("g2", 3, ({"category": "机器设备"}, 3)),
    ]})
    assert [r["category"] for r in changed["H1-1-cost-rows"]] == ["机器设备", "运输设备"]
    assert [r["status"] for r in results] == ["skipped", "applied"]
    assert [k for k in json.loads(ledger) if not k.startswith("_")] == ["g2@1601"]


def test_manual_ledger_groups_and_existing_unowned_adjustments_are_left_alone():
    ledger = json.dumps({"g1@1601": {"by": "manual", "allocations": []}})
    cost = [_row("机器设备", aje=7.0), _row("运输设备")]
    changed, out, results = _plan(_blocks(cost), ledger, {"1601": [
        _group("g1", 10, ({"category": "运输设备"}, 10)),            # 手工带入过 ⇒ 不再推
        _group("g2", 4, ({"category": "机器设备"}, 4)),              # 审定表已录 AJE 7（不是后端写的）⇒ 不叠加
    ]})
    assert changed == {} and out is None
    assert [r["status"] for r in results] == ["skipped"]
    assert "已录AJE" in results[0]["reason"]


def test_duplicate_category_rows_are_not_guessed():
    cost = [_row("机器设备"), {**_row("机器设备"), "rowId": "row-c-机器设备-2"}]
    changed, _, results = _plan(_blocks(cost), None, {"1601": [_group("g1", 1, ({"category": "机器设备"}, 1))]})
    assert changed == {} and "有多行" in results[0]["reason"]


def test_rerun_is_unchanged_stale_overwrite_is_restored_and_revoke_drops_the_inserted_row():
    groups = {"1601": [_group("g1", 10, ({"category": "电子设备"}, 10))]}
    changed, ledger, _ = _plan(_blocks(), None, groups)
    rows = changed["H1-1-cost-rows"]
    again, ledger2, _ = _plan(_blocks(rows), ledger, groups)
    assert again == {} and ledger2 is None, "台账已有 ⇒ 不重复"

    stale = [dict(r, aje=0.0) if r["category"] == "办公设备" else r for r in rows]  # 旧页面保存冲回写前值
    restored, _, res = _plan(_blocks(stale), ledger, groups)
    assert _cost(restored)["办公设备"]["aje"] == 10 and res[0]["status"] == "restored"

    edited = [dict(r, aje=99.0) if r["category"] == "办公设备" else r for r in rows]  # 人改过 ⇒ 接受人改的
    accepted, ledger3, _ = _plan(_blocks(edited), ledger, groups)
    assert accepted == {} and "_cells" not in json.loads(ledger3)

    reverted, ledger4, res = _plan(_blocks(rows), ledger, {"1601": []})
    assert "办公设备" not in _cost(reverted) and res[0]["status"] == "reverted"
    assert json.loads(ledger4) == {}


def test_revoke_keeps_the_inserted_row_when_someone_typed_an_amount_into_it():
    groups = {"1601": [_group("g1", 10, ({"category": "电子设备"}, 10))]}
    changed, ledger, _ = _plan(_blocks(), None, groups)
    rows = [dict(r, unadjusted=50.0) if r["category"] == "办公设备" else r for r in changed["H1-1-cost-rows"]]
    reverted, _, _ = _plan(_blocks(rows), ledger, {"1601": []})
    kept = _cost(reverted)["办公设备"]
    assert kept["aje"] == 0 and kept["unadjusted"] == 50


def test_credit_block_flips_sign_and_rje_goes_to_rje_and_dims_change_reapplies():
    blocks = {**_blocks(), "H1-1-dep-rows": [_row("机器设备")]}
    changed, ledger, _ = _plan(blocks, None, {"1602": [_group("g1", -4, ({"category": "机器设备"}, -4), type_="rje")]})
    dep = changed["H1-1-dep-rows"][0]
    assert dep["rje"] == 4 and dep["aje"] == 0, "累计折旧贷方 4 ⇒ RJE +4"
    blocks2 = {**blocks, "H1-1-dep-rows": changed["H1-1-dep-rows"] + [_row("运输设备")]}
    moved, _, res = _plan(blocks2, ledger, {"1602": [_group("g1", -4, ({"category": "运输设备"}, -4), type_="rje")]})
    dep2 = {r["category"]: r for r in moved["H1-1-dep-rows"]}
    assert dep2["机器设备"]["rje"] == 0 and dep2["运输设备"]["rje"] == 4
    assert [r["status"] for r in res] == ["reverted", "applied"]


def test_broadcast_linked_notifies_open_pages_only_for_written_workpapers(monkeypatch):
    """关联 / 调整带入提交后发 formula.pushed（stages=linkage），只含写了条目的底稿；什么都没写不发。"""
    from app.services import event_bus as eb

    sent = []
    monkeypatch.setattr(eb.event_bus, "broadcast_raw", lambda name, payload: sent.append((name, payload)))
    results = [
        {"wp_code": "D2", "status": "linked", "written": ["D2-detail-rows", "D2-adj-central-applied"], "wp_id": "w2"},
        {"wp_code": "D1", "status": "unchanged", "written": [], "wp_id": "w1"},
        {"wp_code": "H1", "status": "skipped", "reason": "明细表还没有行"},
        None,
    ]
    payload = tl.broadcast_linked("p", 2025, results, source="adjustment_changed")
    assert sent == [("formula.pushed", payload)]
    assert payload["wp_ids"] == ["w2"] and payload["stages"] == ["linkage"] and payload["dry_run"] is False
    assert payload["changed_items"] == ["D2-adj-central-applied", "D2-detail-rows"] and payload["year"] == 2025
    sent.clear()
    assert tl.broadcast_linked("p", 2025, results[1:], source="x") is None and sent == []
    # 只补写了四表种子记录（页面不显示）⇒ 不提示；与页面条目同写时只列页面条目
    meta_only = [{"wp_code": "D4", "status": "unchanged", "written": ["D4-2-seed-meta"], "wp_id": "w4"}]
    assert tl.broadcast_linked("p", 2025, meta_only, source="workpaper_saved") is None and sent == []
    mixed = [{"wp_code": "D3", "status": "linked", "written": ["D3-det-rows", "D3-seed-meta"], "wp_id": "w3"}]
    assert tl.broadcast_linked("p", 2025, mixed, source="x")["changed_items"] == ["D3-det-rows"]
    sent.clear()
    # 通知失败不抛（写入已提交）
    monkeypatch.setattr(eb.event_bus, "broadcast_raw", lambda *_a: (_ for _ in ()).throw(RuntimeError("redis")))
    assert tl.broadcast_linked("p", 2025, results[:1], source="x")["wp_ids"] == ["w2"]


def test_ledger_entry_whose_target_row_is_gone_is_voided_and_reapplied():
    """审定表行重建（rowId 变了）⇒ 台账的目标行不在：作废并按当前行重新带入，不再一直当「已带入」。"""
    groups = {"1601": [_group("g2", 3, ({"category": "机器设备"}, 3))]}
    _changed, ledger, _r = _plan(_blocks(), None, groups)
    rebuilt = _blocks([{**_row("机器设备"), "rowId": "row-new-机器设备"}, _row("运输设备")])
    changed, _l, results = _plan(rebuilt, ledger, groups)
    assert _cost(changed)["机器设备"]["aje"] == 3 and _cost(changed)["机器设备"]["rowId"] == "row-new-机器设备"
    assert [r["status"] for r in results] == ["reverted", "applied"] and "不在明细里" in results[0]["reason"]
