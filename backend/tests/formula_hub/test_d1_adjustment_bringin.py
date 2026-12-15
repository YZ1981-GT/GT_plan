"""D1：已审批 1121 调整带入 D1-1 审定表（spec consol-note-d1-refresh-integrity 任务 3「重复刷新不重复带入」）。

判据：①首次带入写入差额并记台账 ②同一已审批分录组再跑（重试 / 重复统一刷新）差额为空、台账不变、不重复累加
③撤回后冲回 ④金额变化按差额补足。纯函数，不连库。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d1_adjustment_bringin as b
from app.services.formula_hub import linkage_d1 as m


def _responses(adj_rows=None, ledger=None) -> dict:
    cat = [{"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 1000,
            "currentIncrease": 0, "currentDecrease": 0, "currentAje": 0, "currentRje": 0}]
    out = {
        m.CAT_ROWS_KEY: {"remark": json.dumps(cat, ensure_ascii=False)},
        m.ADJ_ROWS_KEY: {"remark": json.dumps(adj_rows if adj_rows is not None else [
            {"rowId": "gross-bank", "label": "银行承兑汇票", "source": "detail"}], ensure_ascii=False)},
    }
    if ledger is not None:
        out[b.LEDGER_KEY] = {"remark": json.dumps(ledger, ensure_ascii=False)}
    return out


def _group(net: float, gid: str = "g1", typ: str = "aje") -> dict:
    return {"group_id": gid, "type": typ, "net": net, "names": ["应收票据-银行承兑汇票"], "descriptions": [], "no": "AJE-1"}


def _apply(responses: dict, deltas: dict, ledger: dict) -> dict:
    """把一次 plan 的结果落回 responses，模拟统一刷新写库后的下一轮读取。"""
    nxt = dict(responses)
    rows = b.apply_deltas(responses, deltas)
    if rows is not None:
        nxt[m.ADJ_ROWS_KEY] = {"remark": rows}
    nxt[b.LEDGER_KEY] = {"remark": json.dumps(ledger, ensure_ascii=False)}
    return nxt


def _aje(responses: dict) -> float:
    row = next(r for r in m.read_adj_rows(responses) if r["rowId"] == "gross-bank")
    return m.read_field_with_fallback(row, responses, "current-aje")


def test_repeat_run_with_same_approved_group_is_noop() -> None:
    first = _responses()
    deltas, ledger, results = b.plan(first, [_group(300)])
    assert deltas == {"gross-bank": {"current-aje": 300.0}}
    assert [r["status"] for r in results] == ["applied"]
    second = _apply(first, deltas, ledger)
    assert _aje(second) == 300

    for _ in range(2):  # 重试与第二次统一刷新：同一组不再带入
        again, ledger_again, results_again = b.plan(second, [_group(300)])
        assert again == {}, again
        assert {k: v for k, v in ledger_again.items() if not k.startswith("_")} == \
            {k: v for k, v in ledger.items() if not k.startswith("_")}
        assert not any(r["status"] == "applied" for r in results_again)
        second = _apply(second, again, ledger_again)
        assert _aje(second) == 300


def test_revoke_reverts_and_amount_change_tops_up_once() -> None:
    first = _responses()
    deltas, ledger, _r = b.plan(first, [_group(300)])
    state = _apply(first, deltas, ledger)

    changed, ledger2, _r = b.plan(state, [_group(450)])
    assert changed == {"gross-bank": {"current-aje": 150.0}}  # 冲回 300 再带 450 ⇒ 净 +150
    state = _apply(state, changed, ledger2)
    assert _aje(state) == 450
    idle, _l, _r = b.plan(state, [_group(450)])
    assert idle == {}

    revoked, ledger3, results = b.plan(state, [])
    assert revoked == {"gross-bank": {"current-aje": -450.0}}
    assert [r["status"] for r in results] == ["reverted"]
    state = _apply(state, revoked, ledger3)
    assert _aje(state) == 0
