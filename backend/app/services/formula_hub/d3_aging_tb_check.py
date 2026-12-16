"""D3 勾稽（spec d3-value-coverage-and-crosscheck R2 / design C3，方向 a 已核实同源）。

页面 ``d3-1.tb-diff`` = 账龄合计期末审定 − 试算平衡表数(2203)（``useD3Adjudication.trialBalanceDiff``），
期初同型（``trialBalanceDiffPrior``，锚点未写入时页面为 null 不显示）。后端推送核对（:func:`d3_note_main.tb_gap`）
按「性质合计」口径、只出告警文字；两侧同用一个审定模型（:mod:`d3_adjudication`，nature / aging 两键）与同一
试算表科目（2203）⇒ 这里按页面口径并列新增结构化勾稽（告警文字不动，R3）。

* 容差照页面既有 PIN：``|diff| < 0.005`` 为一致（页面 ``Math.abs(diff) < 0.005``）；
* 三态：试算表该期没取到数 / 审定表还没有明细行 / 模型不完整（手工录入未配账龄段）⇒ 该期不产出（宁缺勿造，
  照 :func:`d3_note_main.tb_gap` 的 ``_resolved`` 与 :func:`d3_adjudication.gap_reason` 同款判定）；
* :func:`subject_checks` 是 ``formula_subjects.SUBJECTS["D3"].check_producer`` 的产出入口（经
  ``formula_push/bindings/tier_a.entry_checks`` 调用，结果进运行记录 ``detail.checks``），一律 ``warn=False``：
  告警仍由 :func:`d3_note_main.warnings` 出，文字不变。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.formula_hub import d3_adjudication as m

#: 勾稽标识（``d3_value_bindings.CHECK_BINDINGS`` 绑到元数据 id；守卫断言两边相等）
CHECK_AGING_TB_DIFF = "d3.aging_tb_diff"
CHECK_AGING_TB_DIFF_PRIOR = "d3.aging_tb_diff_prior"

#: 容差：与页面 trialBalanceDiff 判定同口径（PIN 钉 ``Math.abs(diff) < 0.005``）
TOLERANCE = 0.005

#: (试算表列, 模型期间前缀, check_id, 期名)
_SIDES = (("ending", "current", CHECK_AGING_TB_DIFF, "期末"),
          ("opening", "prior", CHECK_AGING_TB_DIFF_PRIOR, "期初"))


def _result(check_id: str, ok: bool, diff: float, mine: float, tb: float, side: str) -> dict[str, Any]:
    verdict = "一致" if ok else f"差 {diff:,.2f}"
    return {"check_id": check_id, "ok": ok, "diff": diff, "warn": False,
            "message": f"D3-1 按账龄合计{side}审定 {mine:,.2f} 与试算表 2203 {tb:,.2f} {verdict}"}


def _one(model: Mapping[str, Any], tb_rows: list[dict], col: str, prefix: str,
         check_id: str, side: str) -> dict[str, Any] | None:
    """一期勾稽；该期缺数返回 None（三态）。``col`` / ``prefix`` / ``check_id`` / ``side`` 见 :data:`_SIDES`。"""
    if not model["hasDetail"] or m.gap_reason(model) is not None:
        return None  # 明细没有行 / 手工录入审定表未配账龄段 ⇒ 不产出
    row = next((r for r in tb_rows if not r.get("is_total")), None)
    if row is None or not row.get(f"{col}_resolved"):
        return None  # 试算表该期没取到数
    mine = round(model["aging"]["total"][prefix]["audited"], 2)
    tb = float(row.get(col) or 0)
    diff = round(mine - tb, 2)
    return _result(check_id, abs(diff) < TOLERANCE, diff, mine, tb, side)


def subject_checks(entries: Mapping[str, Any], tb_rows: list[dict] | None,
                   segments: Sequence[Sequence[Any]] | None = None) -> list[dict[str, Any]]:
    """D3 的 Check_Producer：``d3.aging_tb_diff``（期末）+ ``d3.aging_tb_diff_prior``（期初），先期末后期初。

    ``segments`` = 项目账龄生效段（``(key, label, dayFrom)``）；不传按 D3 默认段（THREE_YEAR）兜底——账龄段
    决定「手工录入审定表」时账龄行读哪些已录格，只影响无明细行的手工口径，明细在时账龄合计只按明细算。
    """
    if tb_rows is None:
        return []
    if not segments:
        segments = default_segments()  # 明细在时账龄合计只按明细行算，段配置不影响结果（见模块 docstring）
    model = m.totals_from_remarks(entries, segments)
    return [c for c in (_one(model, tb_rows, *spec) for spec in _SIDES) if c is not None]


def default_segments() -> list[tuple]:
    """账龄段读不到时的兜底（与 ``linkage_d3._segments`` 同一回退）；正常路径调用方传入项目生效段。"""
    from app.services import aging_config_service as acs

    return [(s.key, s.label, s.dayFrom)
            for s in acs.PRESET_SEGMENTS[acs.DEFAULT_SUBJECT_PRESETS["D3"]]]