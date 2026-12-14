"""D2 应收账款附注主表（国企 八、5 / 上市 五、5「按账龄披露」）推送取数：读审定表模型，模型不完整时取试算表。

推送只写这张表的结构行：小计 = 账面余额合计、减：坏账准备、合计 = 小计 − 坏账准备（账龄段由底稿披露表同步）。
来源（公式管理「数据链路」逐格可追溯）：

* 审定表模型完整（``d2_adjudication.gap_reason`` 为 None）⇒ 小计 ← D2-1 各分类期初 / 期末审定，坏账准备 ← D2-3 各区
  小计行审定，合计取两者；值键见 :mod:`d2_value_sources`；
* 不完整（明细没填信用风险组合方式、D2-3 没有小计行）⇒ 取试算表 1122 / 1231-02，来源写明原因（与报表同数，
  不按不完整的审定表写 0 —— D1 复盘 §8.7 #2 同款教训）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import d2_adjudication as model_mod

#: 附注模板里的结构行写法（国企「小 计」、上市「小  计」/「小计」）；来源标记按格对上，三种都标
SUBTOTAL_LABELS = ("小 计", "小  计", "小计")
CONTRA_LABELS = ("减：坏账准备",)
TOTAL_LABELS = ("合 计", "合  计", "合计")
AREA_LABELS = {"individual": "单项计提", "aging": "账龄组合", "customerType": "客户类型组合"}
PERIODS = (("end", "current", "期末"), ("prior", "prior", "期初"))


def adj_ref(row_key: str, prefix: str) -> str:
    """审定表分类行审定数的底稿值引用（推送时换成 ``wp:{wp_id}:…``，与 d2_value_sources 记录同键）。"""
    return f"wp-item:D2-adj:{row_key}:{prefix}-aud"


def bd_ref(area: str, prefix: str) -> str:
    return f"wp-item:D2-bd:{area}:{prefix}-aud"


def _emit_tagged(kind: str, key: str, value: float, ref: str, labels: tuple[str, ...], side: str) -> None:
    from app.services.formula_inputs import emit

    for label in labels:
        emit(kind, key, round(value, 2), f"{ref}#note:{label}.{side}")


def _model_rows(tb_rows: list[dict], model: Mapping[str, Any]) -> list[dict]:
    rows = [dict(r) for r in tb_rows]
    for side, prefix, name in PERIODS:
        col = "ending" if side == "end" else "opening"
        gross, provision = model["total"][prefix]["audited"], model["provision"]["total"][prefix]
        for row in rows:
            row[col] = round(provision if row.get("contra") else gross, 2)
            row[f"{col}_resolved"] = True
            row.pop(f"{col}_reason", None)
        for c in model["classes"]:
            value = c[prefix]["audited"]
            _emit_tagged("WP_ROW", f"D2-1 审定表 · {c['label']} · {name}审定", value, adj_ref(c["rowKey"], prefix),
                         SUBTOTAL_LABELS + TOTAL_LABELS, side)
        for area, label in AREA_LABELS.items():
            value = model["provision"][area][prefix]
            _emit_tagged("WP_ROW", f"D2-3 坏账准备 · {label}小计 · {name}审定", value, bd_ref(area, prefix),
                         CONTRA_LABELS + TOTAL_LABELS, side)
    return rows


def _tb_rows(tb_rows: list[dict], gap: str) -> list[dict]:
    from app.services.formula_inputs import emit

    emit("HINT", f"附注取试算表：{gap}"[:500], None, None)
    for row in tb_rows:
        if row.get("is_total"):
            continue
        code = str(row.get("key") or "").rsplit("-note-", 1)[-1]
        labels = CONTRA_LABELS + TOTAL_LABELS if row.get("contra") else SUBTOTAL_LABELS + TOTAL_LABELS
        for side, _prefix, _name in PERIODS:
            col = "ending" if side == "end" else "opening"
            if row.get(f"{col}_resolved"):
                column = "期末余额" if side == "end" else "年初余额"
                _emit_tagged("TB", f"{code}|{column}", float(row[col]), f"trial_balance:{code}", labels, side)
    return tb_rows


def tb_gap(tb_rows: list[dict], model: Mapping[str, Any]) -> str | None:
    """审定表模型与试算表审定数对不上的原因（如已审批调整没分配到 D2-2 客户行）；对得上或试算表没取到数返回 None。

    附注是报表的附注：审定表与试算表不一致时附注主表跟试算表（与报表同数），差额写进来源与推送告警，等审定表编完再改回。
    """
    for row in tb_rows:
        if row.get("is_total"):
            continue
        for side, prefix, name in PERIODS:
            col = "ending" if side == "end" else "opening"
            if not row.get(f"{col}_resolved"):
                continue
            mine = model["provision"]["total"][prefix] if row.get("contra") else model["total"][prefix]["audited"]
            what = "D2-3 坏账准备合计" if row.get("contra") else "D2-1 原值审定合计"
            diff = round(mine - float(row.get(col) or 0), 2)
            if abs(diff) >= 0.01:
                return (f"{what}（{name}）{mine:,.2f} 与试算表 {float(row.get(col) or 0):,.2f} 差 {diff:,.2f}"
                        "（已审批调整没分配到 D2-2 客户行、试算表还没按调整重算，或明细与试算表不一致）")
    return None


def note_rows(entries: Mapping[str, Any], tb_rows: list[dict]) -> list[dict]:
    """``tb_rows`` = ``note_direct.code_note_rows`` 的试算表行（1122、1231-02 备抵、账面余额合计）；没有则不推。"""
    if not tb_rows:
        return []
    model = model_mod.totals_from_remarks(entries)
    gap = model_mod.gap_reason(model) or tb_gap(tb_rows, model)
    return _tb_rows(tb_rows, gap) if gap else _model_rows(tb_rows, model)


def warnings(entries: Mapping[str, Any], tb_rows: list[dict] | None = None) -> list[str]:
    model = model_mod.totals_from_remarks(entries)
    gap = model_mod.gap_reason(model) or (tb_gap(tb_rows, model) if tb_rows else None)
    return [f"D2：{gap}，附注主表按试算表列示"] if gap and "还没有行" not in gap else []


#: 勾稽标识（``d2_value_bindings.CHECK_BINDINGS`` 绑到元数据 ``d2-1.tb-check``）
CHECK_TB_GAP = "d2.tb_gap"


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None) -> list[dict[str, Any]]:
    """D2 的 Check_Producer（``formula_subjects.SUBJECTS["D2"].check_producer``）：``d2.tb_gap`` 一项。

    diff = D2-1 原值审定合计 − 试算表 1122（元数据 ``d2-1.tb-check``「审定合计 − 试算平衡表数(1122)」同向），
    先期末后期初：哪期对不上报哪期，都对上报期末。取数与判定同 :func:`tb_gap` 的原值那一支（两位小数差 ≥ 0.01 为
    不一致），坏账准备 ↔ 1231-02 不在本项（只在告警里）。``warn=False``：告警仍由 :func:`warnings` 出，文字不变。
    ``tb_rows`` 为空、没有 1122 行或两期都没取到数、D2-2 明细表还没有行（与告警同样不报）⇒ 不产出。
    """
    if not tb_rows:
        return []
    model = model_mod.totals_from_remarks(entries)
    gross = next((r for r in tb_rows if not r.get("is_total") and not r.get("contra")), None)
    if gross is None or not model["hasDetail"]:
        return []
    found = []
    for side, prefix, name in PERIODS:
        col = "ending" if side == "end" else "opening"
        if gross.get(f"{col}_resolved"):
            mine, tb = model["total"][prefix]["audited"], float(gross.get(col) or 0)
            found.append((round(mine - tb, 2), mine, tb, name))
    if not found:
        return []
    diff, mine, tb, name = next((f for f in found if abs(f[0]) >= 0.01), found[0])
    ok = abs(diff) < 0.01
    verdict = "一致" if ok else f"差 {diff:,.2f}"
    return [{"check_id": CHECK_TB_GAP, "ok": ok, "diff": diff, "warn": False,
             "message": f"D2-1 原值审定合计（{name}）{mine:,.2f} 与试算表 1122 {tb:,.2f} {verdict}"}]
