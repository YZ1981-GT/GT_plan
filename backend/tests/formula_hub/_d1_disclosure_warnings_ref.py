"""D1 披露告警文字的「改动前实现」参考副本 —— 只用于对照，不是生产代码。

来源：提交 ``8b13ac341``（spec 分支 ``spec/d1-formula-center-instance-driven`` 批 2 已推送版本，
任务 8.1「结构化勾稽」之前）的 ``backend/app/services/formula_hub/d1_disclosure_extract.py`` 中
``provision_gap`` 与 ``disclosure_warnings`` 两个函数，函数体逐字照抄（只把模块级名字改为经 ``dx.`` 取）。

用途：spec ``d1-formula-center-value-and-binding-closure`` 任务 8.3 / Property 6 —— 8.1 把
``disclosure_warnings`` 改为由 ``disclosure_checks`` 派生后，告警文字必须与改动前逐字一致。

依赖（``adjudication_totals`` / ``bad_debt_totals`` / ``_bad_debt_rows`` / ``_rows`` / ``linkage_d1``）
用生产模块：8b13ac341 → 8.1 的差异只在勾稽这一段，这些函数未变。测试运行时不调用 git。
"""
from __future__ import annotations

from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import linkage_d1 as m


def provision_gap(responses: m.Responses) -> str | None:
    """审定表坏账区（D1-4 明细行按票据种类求和）与 D1-4 合计对不上时的说明；对得上或没有 D1-4 返回 None。"""
    d14 = dx.bad_debt_totals(responses)
    if d14 is None:
        return None
    adj = dx.adjudication_totals(responses)["provisionTotal"]
    for col, label in (("currentAudited", "期末"), ("priorAudited", "期初")):
        if abs(adj[col] - d14[col]) > 0.005:
            unknown = m.derive_note_type_rows(responses)["unclassified"]
            why = (f"D1-4 有 {unknown['count']} 行明细没有票据种类（{'、'.join(unknown['labels'])}），未计入按票据种类小计"
                   if unknown["count"] else "审定表坏账准备被人工改过")
            return f"审定表坏账准备{label} {adj[col]:,.2f} 与 D1-4 坏账准备合计 {d14[col]:,.2f} 不一致（{why}）"
    return None


def disclosure_warnings(responses: m.Responses) -> list[str]:
    """披露子表取数时口径上需要人核对的地方（不阻断推送）。"""
    out = [gap] if (gap := provision_gap(responses)) else []
    individual, portfolio = dx._bad_debt_rows(responses)
    rows = individual + portfolio
    prior_adj = sum(m._n(r.get("priorAje")) + m._n(r.get("priorRje")) for r in rows)
    if abs(prior_adj) > 0.005:
        out.append(f"D1-4 期初调整合计 {prior_adj:,.2f} 不滚入期末，坏账准备变动表把它并入「其他」，请核对")
    d16 = dx._rows(responses, dx.WRITEOFF_KEY)
    if rows and d16:
        d14_wo, d16_wo = (sum(m._n(r.get("currentWriteOff")) for r in rows),
                          sum(m._n(r.get("writeoffAmount")) for r in d16))
        if abs(d14_wo - d16_wo) > 0.005:
            out.append(f"D1-4 本期核销 {d14_wo:,.2f} 与 D1-16 核销区合计 {d16_wo:,.2f} 不一致（披露核销金额取 D1-4）")
    return out
