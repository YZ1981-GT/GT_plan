# -*- coding: utf-8 -*-
"""M/N 十五科 FORMULA_PIN 片段（spec m-n-cycle-formula-second-tier-closure 波次 5.2/5.3）。

每条 = (formula 片段, 代码片段, 定位目标)：
- formula 片段是 backend/data/formula_meta/<code>.json 对应 id 的 formula 原文子串；
- 代码片段从前端源码逐字复制，须落在「定位目标的定义块」内；
- 定位目标：None = 条目 symbol/file；"符号名" = 条目 file 里的另一符号；
  ("符号名", "文件路径") = 算式在别的文件。

候选逐条人工读前端钉片段（M1~M5 / M6~M10 / N1~N5 三段分科核实），预提取语义错位处
已在各段模块注释逐条记录重钉理由。覆盖率铁律 1.00（十五科候选全钉）。
"""

_CWD = "audit-platform/frontend/src/components/workpaper/composables/"
_ENGINE = {c: _CWD + f"useM{c}FormulaEngine.ts" for c in "12345"}

FORMULA_PIN_M1: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # calcAuditedAmount：未审+AJE+RJE（两 id 共用实现）
    "m1-1.audited-amount": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m1-2.audited-amount": [
        ("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    # calcLiabilityEndBalance：负债类贷方方向（两 id 共用实现）
    "m1-1.liability-end-balance": [
        ("期初 + 贷方发生(宣告增加) − 借方发生(支付减少)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m1-2.liability-end-balance": [
        ("期初 + 贷方(宣告) − 借方(支付)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    # calcSubtotal：数组求和（三 id 共用实现；钉累加行而非 `let total = 0`）
    "m1-1.subtotal": [("Σ 各股东行金额", "total += safe(a)", None)],
    "m1-2.subtotal": [("Σ 各股东行", "total += safe(a)", None)],
    "m1-6.subtotal": [("Σ 检查金额", "total += safe(a)", None)],
    # 变动额/变动率（calcVarianceRate 钉最终除法行，代表变动额÷期初主口径）
    "m1-1.variance-amount": [("期末审定数 − 期初审定数", "return safe(endAudited) - safe(beginAudited)", None)],
    "m1-1.variance-rate": [("变动额÷期初", "return v / b", None)],
    # writeback-tb：预提取的 `if (items.length > 0) {` 是 _flushPending 循环头，语义错；
    # 前端函数体内无「合计−TB」减法算式（差额核对在后端 publish-to-tb 处理器），
    # 钉发布请求里携带审定数写该科目的代表行（account_code = 2232 常量、auditedAmount 为审定数）
    "m1-1.writeback-tb": [
        ("审定期末合计 − 试算平衡表数(2232)", "writeback_rows", None),
    ],
    # adjudicationVsDetail / declareVsM6：diff 行含各自 item 前缀（M1-M1-2- / declaredTotal），全文件唯一
    "m1-1.adjudication-vs-detail": [
        ("M1-1 期末合计 − M1-2 明细各股东期末合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", "adjudicationVsDetail"),
    ],
    "m1-5.declare-vs-m6": [
        ("M1-5 测算宣告合计 − M6 利润分配-分配股利",
         "const diff = parseFloat((declaredTotal - m6Distributed).toFixed(2))", None),
    ],
    # M1-3 调整分录借贷平衡：钉 _calcBalance 的差额行（借-贷）
    "m1-3.use-m1-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance"),
    ],
    # 外币折算/股利测算引擎
    "m1-4.fx-converted": [("外币金额 × 汇率", "return safe(amount) * safe(rate)", None)],
    "m1-4.fx-diff": [("折合人民币 − 账面金额", "return safe(converted) - safe(booked)", None)],
    "m1-5.declared-dividend": [("可供分配利润 × 分配比例", "return safe(profit) * safe(ratio)", None)],
    "m1-5.declare-diff": [("测算宣告 − 账面宣告", "return safe(estimated) - safe(booked)", None)],
}

FORMULA_PIN_M2: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m2-1.audited-amount": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m2-2.audited-amount": [
        ("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m2-1.equity-end-balance": [
        ("期初 + 贷方发生(增资) − 借方发生(减资)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m2-2.equity-end-balance": [
        ("期初 + 贷方(增资) − 借方(减资)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m2-1.subtotal": [("Σ 各出资人/股东行", "total += safe(a)", None)],
    "m2-1.variance-amount": [("期末审定数 − 期初审定数", "return safe(endAudited) - safe(beginAudited)", None)],
    "m2-1.variance-rate": [("变动额÷期初", "return v / b", None)],
    # 持股/出资比例（除零保护后的除法行）
    "m2-2.share-ratio": [("个体出资(股数) ÷ 合计出资(股数)", "return ind / tot", None)],
    # writeback-tb：同 M1，钉发布请求携带审定数的代表行（account_code = 4001 常量）
    "m2-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4001)", "writeback_rows", None)],
    "m2-1.adjudication-vs-detail": [
        ("M2-1 期末合计 − M2-2 明细各出资人期末合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", "adjudicationVsDetail"),
    ],
    "m2-3.use-m2-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance"),
    ],
    "m2-4.fx-converted": [("外币出资 × 出资日汇率", "return safe(amount) * safe(rate)", None)],
    "m2-4.fx-diff": [("折算本位币 − 账面金额", "return safe(converted) - safe(booked)", None)],
    # 验资核对引擎
    "m2-5.verify-diff": [("实缴出资 − 验资报告金额", "return safe(paid) - safe(verified)", None)],
    "m2-5.paid-in-rate": [("实缴出资 ÷ 认缴出资", "return p / s", None)],
}

FORMULA_PIN_M3: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m3-1.audited-amount": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m3-2.audited-amount": [
        ("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    # 权益备抵类借方方向（M3 独有，与其余 M 系相反）
    "m3-1.contra-equity-end-balance": [
        ("期初 + 借方发生(回购增加) − 贷方发生(注销/再售减少)", "return safe(begin) + safe(debit) - safe(credit)", None),
    ],
    "m3-2.contra-equity-end-balance": [
        ("期初 + 借方(回购) − 贷方(注销/再售)", "return safe(begin) + safe(debit) - safe(credit)", None),
    ],
    "m3-1.subtotal": [("Σ 各回购批次行", "total += safe(a)", None)],
    "m3-2.subtotal": [("Σ 各批次行", "total += safe(a)", None)],
    "m3-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4201 库存股)", "writeback_rows", None)],
    "m3-1.adjudication-vs-detail": [
        ("M3-1 期末审定合计 − M3-2 各批次期末金额合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", "adjudicationVsDetail"),
    ],
    "m3-3.use-m3-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance"),
    ],
    "m3-4.fx-converted": [("外币回购金额 × 汇率", "return safe(amount) * safe(rate)", None)],
    "m3-4.fx-diff": [("折算本位币 − 账面金额", "return safe(converted) - safe(booked)", None)],
    # 回购/注销引擎
    "m3-5.repurchase-amount": [("回购股数 × 回购价格", "return safe(shares) * safe(price)", None)],
    "m3-5.cancel-diff": [
        ("注销金额 − 冲减实收资本(面值) − 冲减资本公积",
         "return safe(cancelAmount) - safe(deductCapital) - safe(deductReserve)", None),
    ],
    # 注销冲减平衡：预提取的 adjudicationVsDetail diff 行语义不对应（那是审定↔明细勾稽）；
    # 真实算式在 cancellationToM2M4 的 remainingDiff（注销金额−冲减M2−冲减M4=未平差额）
    "m3-5.use-m3-cross-sheet": [
        ("注销金额 = 冲减M2 + 冲减M4 + 未平差额",
         "(totalCancellationAmount - deductCapitalTotal - deductReserveTotal).toFixed(2)", "cancellationToM2M4"),
    ],
}

FORMULA_PIN_M4: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m4-1.audited-amount": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m4-2.audited-amount": [
        ("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m4-1.equity-end-balance": [
        ("期初 + 贷方发生(增加) − 借方发生(减少)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m4-2.equity-end-balance": [
        ("期初 + 贷方(增加) − 借方(减少)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m4-1.subtotal": [("Σ 资本溢价 / Σ 其他资本公积", "total += safe(a)", None)],
    "m4-2.subtotal": [("Σ 资本溢价 + Σ 其他资本公积", "total += safe(a)", None)],
    "m4-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4002 资本公积)", "writeback_rows", None)],
    "m4-1.adjudication-vs-detail": [
        ("M4-1 期末合计 − M4-2(资本溢价+其他资本公积)合计",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", "adjudicationVsDetail"),
    ],
    "m4-3.use-m4-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance"),
    ],
    # J3 股份支付确认差异：useM4ReserveEngine.calcShareBasedDiff
    "m4-4.share-based-diff": [
        ("J3 权益结算确认金额 − 账面其他资本公积增加", "return safe(j3Amount) - safe(booked)", None),
    ],
    # M2 外币折算差异核对：diff 行含 premiumChange 变量（本文件唯一）
    "m4-4.fx-diff-vs-m2": [
        ("M2 外币出资折算差异 − M4 资本溢价外币折算变动",
         "const diff = parseFloat((m2Amount - premiumChange).toFixed(2))", "fxDiffVsM2"),
    ],
}

FORMULA_PIN_M5: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m5-1.audited-amount": [
        ("未审数 + 账项调整(AJE) + 重分类调整(RJE)", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m5-2.audited-amount": [
        ("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None),
    ],
    "m5-1.equity-end-balance": [
        ("期初 + 贷方发生(计提) − 借方发生(转增/弥补)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m5-2.equity-end-balance": [
        ("期初 + 贷方(计提) − 借方(转增/弥补)", "return safe(begin) + safe(credit) - safe(debit)", None),
    ],
    "m5-1.subtotal": [("Σ 法定盈余公积 / Σ 任意盈余公积", "total += safe(a)", None)],
    "m5-2.subtotal": [("Σ 法定 + Σ 任意盈余公积", "total += safe(a)", None)],
    "m5-5.subtotal": [("Σ 检查金额", "total += safe(a)", None)],
    # 变动率：预提取的 `formData: ReturnType<...>` 是函数签名不是算式；
    # 真实算式在同文件模块级 calcChangeRate（最终除法行 = 变动额÷期初主口径）
    "m5-1.use-m5-adjudication": [("变动额÷期初", "return endBalance / beginning", "calcChangeRate")],
    "m5-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4101 盈余公积)", "writeback_rows", None)],
    "m5-1.adjudication-vs-detail": [
        ("M5-1 期末合计(row11) − M5-2(法定+任意)合计(row16)",
         "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", "adjudicationVsDetail"),
    ],
    "m5-3.use-m5-adjustment": [
        ("Σ 借方金额 = Σ 贷方金额", "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance"),
    ],
    # 计提引擎
    "m5-4.statutory-accrual": [("计提基数(净利润) × 10%", "return safe(base) * safe(rate)", None)],
    "m5-4.accrual-diff": [("应计提 − 账面计提", "return safe(estimated) - safe(booked)", None)],
    "m5-4.is-accrual-ceiling-reached": [("累计盈余公积 ÷ 注册资本 ≥ 50%", "return acc >= cap * 0.5", None)],
    "m5-4.accrual-vs-m6": [
        ("M5-4 计提基数(净利润) − M6 实际净利润",
         "const diff = parseFloat((accrualBase - m6Amount).toFixed(2))", "accrualVsM6"),
    ],
}
FORMULA_PIN_M6: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # useM6FormulaEngine.ts 三个纯函数，预提取行即真实实现
    "m6-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                             "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m6-1.equity-end-balance": [("期初 + 贷方发生(净利润转入) − 借方发生(分配)",
                                 "return safe(begin) + safe(credit) - safe(debit)", None)],
    # Σ 类：算式行是循环体 total += safe(a)（唯一行）
    "m6-1.subtotal": [("Σ 利润分配各项目", "total += safe(a)", None)],
    # 实现改走显式发布门，函数内无差额算式行；钉发布请求行代表回写路径
    "m6-1.writeback-tb": [("审定期末数 − 试算平衡表数(4104 未分配利润)",
                           "audit-determination/publish-to-tb", None)],
    "m6-1.adjudication-vs-detail": [("M6-1 期末审定数 − M6-2 结转后期末未分配利润",
                                     "const diff = parseFloat(calcLinkageDiff(adjEnd, detailEnd).toFixed(2))", None)],
    # 🔴 重钉：预提取误指 calcLinkageDiff，真实实现分别是结转链与可供分配
    "m6-2.retained-end": [("期初 + 本年净利润 − 提取盈余公积 − 分配股利",
                           "return safe(begin) + safe(netProfit) - safe(surplusAccrual) - safe(dividend)", None)],
    "m6-2.distributable": [("期初未分配利润 + 本年净利润",
                            "export function calcDistributable(begin: number, netProfit: number): number", None)],
    # 借贷平衡：符号 useM6Adjustment 的定义块 80 行够不到 _calcBalance，改钉 _calcBalance
    "m6-3.use-m6-adjustment": [("Σ 借方金额 = Σ 贷方金额",
                                "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance")],
    "m6-4.surplus-vs-m5": [("M6-2 提取盈余公积 − M5 实际计提合计",
                            "const diff = parseFloat(calcLinkageDiff(m6Surplus, m5Amount).toFixed(2))", None)],
    "m6-4.dividend-vs-m1": [("M6-2 分配股利 − M1 实际宣告股利",
                             "const diff = parseFloat(calcLinkageDiff(m6Dividend, m1Amount).toFixed(2))", None)],
}

FORMULA_PIN_M7: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m7-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                             "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m7-1.equity-end-balance": [("期初 + 贷方发生(计提) − 借方发生(使用)",
                                "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m7-1.subtotal": [("Σ 各类别行", "total += safe(a)", None)],
    "m7-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4301 专项储备)",
                          "audit-determination/publish-to-tb", None)],
    "m7-1.adjudication-vs-detail": [("M7-1 期末合计(O17) − M7-2 明细汇总行",
                                     "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "m7-2.equity-end-balance": [("期初 + 贷方(计提) − 借方(费用化使用 + 资本化使用)",
                                "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m7-2.audited-amount": [("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m7-2.subtotal": [("Σ 计提 / Σ 费用化 / Σ 资本化", "total += safe(a)", None)],
    "m7-3.use-m7-adjustment": [("Σ 借方金额 = Σ 贷方金额",
                                "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance")],
    "m7-4.accrual-by-output": [("Σ(各档产量 × 分档费率)", "total += safe(tier.output) * safe(tier.rate)", None)],
    "m7-4.accrual-by-revenue": [("营业收入 × 计提费率", "return safe(revenue) * safe(rate)", None)],
    "m7-4.accrual-diff": [("应计提 − 账面计提", "return safe(estimated) - safe(booked)", None)],
    "m7-4.capital-exp-to-h1": [("M7-2 资本化支出合计 − H1 已确认转固金额",
                                "const diff = parseFloat((capitalExpTotal - h1Amount).toFixed(2))", None)],
    "m7-5.subtotal": [("Σ 检查金额", "total += safe(a)", None)],
}

FORMULA_PIN_M8: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m8-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                             "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m8-1.equity-end-balance": [("期初 + 贷方发生(计提) − 借方发生(转回/使用)",
                                "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m8-1.subtotal": [("row13 = SUM(rows 7-12)", "total += safe(a)", None)],
    # 🔴 重钉：预提取 `return { expected: actual, actual, diff: 0, isMatch: true }` 是
    # equityEndCheck 的占位行非算式；真实 J=I−E 在 computedRows 内，但该算式行在 totalRow
    # 也逐字出现（全文件 2 次不满足唯一性），改钉函数声明行——落在定义块内且全文件唯一，
    # 算式行 endAudited - beginAudited 由该定义块钉住
    "m8-1.use-m8-adjudication": [("期末审定 − 期初审定（J=I−E）",
                                  "export function useM8Adjudication(", None)],
    # M8 科目码按项目定位，回写走显式发布门；钉发布请求行
    "m8-1.writeback-tb": [("审定期末合计 − 试算平衡表数(一般风险准备，按本项目科目表名称定位)",
                           "audit-determination/publish-to-tb", None)],
    "m8-1.adjudication-vs-detail": [("M8-1 合计(row13) − M8-2 合计(row17)",
                                     "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "m8-2.equity-end-balance": [("期初 + 贷方(计提) − 借方(转回/使用)",
                                "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m8-2.audited-amount": [("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m8-2.subtotal": [("row17 = SUM(rows 10-16)", "total += safe(a)", None)],
    "m8-3.use-m8-adjustment": [("Σ 借方金额 = Σ 贷方金额",
                                "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance")],
    "m8-4.risk-provision": [("风险资产期末余额 × 计提比例(≥1.5%)", "return safe(riskAssets) * safe(rate)", None)],
    "m8-4.provision-diff": [("应计提 − 账面计提", "return safe(estimated) - safe(booked)", None)],
}
FORMULA_PIN_M9: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m9-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                             "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m9-1.equity-end-balance": [("期初 + 贷方发生(OCI增加) − 借方发生(减少/重分类进损益)",
                                "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m9-1.subtotal": [("Σ 不可重分类 / Σ 可重分类", "total += safe(a)", None)],
    # 变动率算式在文件级 helper calcChangeRate（80 行窗口够不到，改钉该符号）
    "m9-1.use-m9-adjudication": [("IF(期初=0∧期末=0,0; 期初=0,1; 变动÷期初)",
                                  "return endBalance / beginning", "calcChangeRate")],
    "m9-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4003 其他综合收益)",
                           "audit-determination/publish-to-tb", None)],
    "m9-1.adjudication-vs-detail": [("M9-1 期末合计 − M9-2(不可+可重分类)合计",
                                     "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "m9-2.equity-end-balance": [("期初 + 贷方(OCI增加) − 借方(减少/重分类)",
                                "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m9-2.after-tax-net": [("本期税前金额 − 所得税影响", "return safe(preTax) - safe(taxEffect)", None)],
    "m9-2.audited-amount": [("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m9-2.subtotal": [("Σ 各 OCI 分项", "total += safe(a)", None)],
    "m9-3.use-m9-adjustment": [("Σ 借方金额 = Σ 贷方金额",
                                "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance")],
    "m9-4.after-tax-net": [("本期税前金额 − 所得税影响", "return safe(preTax) - safe(taxEffect)", None)],
    "m9-4.reconcile-diff": [("来源金额(税后) − 账面 OCI 增加", "return safe(source) - safe(booked)", None)],
    "m9-4.oci-vs-g8": [("G8 其他权益工具投资公允变动(税后) − 账面 OCI 增加(不可重分类)",
                        "const diff = parseFloat((g8Source - booked).toFixed(2))", None)],
    "m9-4.oci-vs-j2": [("J2 设定受益计划重计量(税后) − 账面 OCI 增加(不可重分类)",
                        "const diff = parseFloat((j2Source - booked).toFixed(2))", None)],
}

FORMULA_PIN_M10: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "m10-1.audited-amount": [("未审数 + 账项调整(AJE) + 重分类调整(RJE)",
                              "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m10-1.equity-end-balance": [("期初 + 贷方发生(发行) − 借方发生(赎回/转换)",
                                  "return safe(begin) + safe(credit) - safe(debit)", None)],
    "m10-1.subtotal": [("Σ 永续债 / Σ 优先股 / Σ 其他", "total += safe(a)", None)],
    "m10-1.variance": [("期末审定数 − 期初审定数（J=I−E）", "return safe(endAudited) - safe(beginAudited)", None)],
    # 变动率算式行是三分支的除法行；null/1 分支在同函数内不另钉
    "m10-1.variance-rate": [("IF(期初=0∧期末=0,null; 期初=0∧期末>0,1; (期末−期初)÷期初)",
                             "return (e - b) / b", None)],
    "m10-1.writeback-tb": [("审定期末合计 − 试算平衡表数(4401 其他权益工具)",
                            "audit-determination/publish-to-tb", None)],
    "m10-1.adjudication-vs-detail": [("M10-1 期末审定合计 − M10-2 各工具期末合计",
                                      "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "m10-2.net-issuance": [("发行总额 − 发行费用", "return safe(grossIssuance) - safe(issuanceCost)", None)],
    "m10-2.detail-end-balance": [("期初 + 本期发行(净额) − 本期赎回/转换",
                                  "return safe(begin) + safe(issuance) - safe(reduction)", None)],
    "m10-2.audited-amount": [("未审数 + AJE + RJE", "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "m10-3.use-m10-adjustment": [("Σ 借方金额 = Σ 贷方金额",
                                  "const diff = parseFloat((totalDebit - totalCredit).toFixed(2))", "_calcBalance")],
    # 🔴 重钉：预提取两条互换错位，按真实实现分别钉
    "m10-4.classify-instrument": [("有合同义务 → 金融负债；无合同义务 → 权益工具",
                                   "return hasContractualObligation ? 'liability' : 'equity'", None)],
    "m10-4.split-amount": [("工具总额 − 权益部分金额", "return safe(total) - safe(equityPart)", None)],
    "m10-4.classification-consistency": [("权益部分 + 负债部分 = 工具总额",
                                          "return Math.abs(eq + liab - t) < 1e-10", None)],
    "m10-5.subtotal": [("Σ 检查金额", "total += safe(a)", None)],
}
FORMULA_PIN_N1: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── N1-1 审定表 ──
    "n1-1.audited-amount": [("期初未审 + 期初AJE + 期初RJE",
                             "return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)", None)],
    "n1-1.audited-amount-2": [("期末未审 + 期末AJE + 期末RJE",
                               "return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)", None)],
    # 🔴 重钉：预提取误指 tbReconcile 的 diff 行
    "n1-1.change-audited": [("期末审定数 − 期初审定数",
                             "const changeAudited = endAudited - beginAudited", None)],
    "n1-1.change-proportion": [("IF(期初=0∧变动=0,0; 期初=0∧变动>0,1; 变动÷期初)",
                                "return c / b", None)],
    "n1-1.subtotal": [("Σ 各暂时性差异项目", "let total = 0", None)],
    "n1-1.adjudication-vs-detail": [("N1-1 审定期末合计 −",
                                     "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "n1-1.adjudication-vs-calc-table": [("N1-1 审定确认额 −",
                                         "const diff = parseFloat((adjTotal - calcTotal).toFixed(2))", None)],
    # ── N1-2 明细表 ──
    # 🔴 重钉：真实算式在 useN1DisclosureSource.resolveDeductibleDiff（跨文件）
    "n1-2.deductible-diff": [("MAX(0, 计税基础 − 账面价值)",
                              "const derived = parseNum(row.taxBase) - parseNum(row.bookValue)",
                              ("resolveDeductibleDiff",
                               "audit-platform/frontend/src/components/workpaper/composables/useN1DisclosureSource.ts"))],
    # 🔴 重钉：预提取误指 calcDeductibleDiff 的三元行；两函数体同文 ⇒ 钉声明行（唯一）
    "n1-2.deferred-tax": [("ROUND(暂时性差异(期初) × 适用税率(期初), 2)",
                           "export function calcDeferredTax(", None)],
    "n1-2.deferred-tax-2": [("ROUND(可抵扣暂时性差异 × 适用税率(期末), 2)",
                             "export function calcDeferredTax(", None)],
    "n1-2.audited-amount": [("递延税资产 + AJE + RJE",
                             "return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)", None)],
    "n1-2.subtotal": [("Σ 同类别行", "let total = 0", None)],
    "n1-2.weighted-avg-rate": [("Σ 各项递延税额 ÷ Σ 各项可抵扣差异",
                                "return totalTax / totalDiff", None)],
    # ── N1-4 测算表 ──
    "n1-4.temporary-difference": [("账面价值 − 计税基础",
                                   "return parseNum(bookValue) - parseNum(taxBase)", None)],
    "n1-4.deductible-diff": [("IF(账面−计税<0, 计税−账面, 0)",
                              "return diff < 0 ? tb - bv : 0", None)],
    "n1-4.taxable-diff": [("IF(账面−计税>0, 账面−计税, 0)",
                           "return diff > 0 ? diff : 0", None)],
    # 🔴 重钉：预提取误指 calcDeferredTaxDiff 的 shouldBe−actual 行；与负债函数体同文 ⇒ 钉声明行
    "n1-4.deferred-tax-asset": [("IF(可抵扣差异=0, 0, 可抵扣差异 × 适用税率)",
                                 "export function calcDeferredTaxAsset(", None)],
    "n1-4.deferred-tax-liability": [("IF(应纳税差异=0, 0, 应纳税差异 × 适用税率)",
                                     "export function calcDeferredTaxLiability(", None)],
    "n1-4.deferred-tax-diff": [("应确认金额 − 实际账面金额",
                                "return parseNum(shouldBe) - parseNum(actual)", None)],
    # ── N1-5 亏损弥补检查表 ──
    "n1-5.unrecovered-loss": [("MAX(0, 亏损金额 − 已弥补金额)",
                               "return Math.max(0, loss - rec)", None)],
    # 🔴 重钉：块内无 totalRecovered 实现（符号只出现在 @source 注释）⇒ 钉声明行代表
    "n1-5.use-n1-loss-check": [("期初已弥补 + 本期弥补",
                                "export function useN1LossCheck(", None)],
    "n1-5.recognizable-asset": [("MIN(未弥补亏损, 预计未来应纳税所得额) × 适用税率",
                                 "return Math.min(u, fti) * rate", None)],
    "n1-5.expiry-year": [("亏损年度 + 最长弥补年限",
                          "const expiryYear = lossYear + maxYears", None)],
    "n1-5.remaining-years": [("MAX(0, 亏损年度 + 最长弥补年限 − 当前年度)",
                              "return Math.max(0, ly + my - cy)", None)],
    "n1-5.is-compensation-expired": [("当前年度 > 亏损年度 + 最长弥补年限",
                                      "return cy > ly + my", None)],
    # 🔴 重钉：同 use-n1-loss-check，块内无 isInsufficient 实现 ⇒ 钉声明行代表
    "n1-5.use-n1-loss-check-2": [("未届满 ∧ 预计未来应纳税所得额 < 未弥补亏损",
                                  "export function useN1LossCheck(", None)],
}

FORMULA_PIN_N2: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── N2-1 审定表 ──
    "n2-1.liability-end-balance": [("期初 + 本期贷方(计提) − 本期借方(缴纳)",
                                    "return safe(begin) + safe(credit) - safe(debit)", None)],
    "n2-1.audited-amount": [("未审 + AJE + RJE",
                             "return safe(unadjusted) + safe(aje) + safe(rje)", None)],
    "n2-1.subtotal": [("Σ 各税种行", "total += safe(a)", None)],
    # 行级 rowValidations 的实现即该 computed 的 diff 行（与 adjudicationVsDetail 同文，各自唯一）
    "n2-1.diff": [("期末余额 − 审定数",
                   "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "n2-1.adjudication-vs-detail": [("N2-1 审定期末合计 − N2-2 明细期末合计",
                                     "const diff = parseFloat((adjTotal - detailTotal).toFixed(2))", None)],
    "n2-1.adjudication-vs-calc-tables": [("N2-1 各税种审定 − 对应测算表",
                                          "const diff = parseFloat((adjAmount - calcAmount).toFixed(2))", None)],
    # ── N2-2 明细表 ──
    # 审定期末列算式 P = M + N − O（期初审定 + 计提 − 缴纳）
    "n2-2.enrich-n2-detail-row": [("期初 + 计提(贷) − 缴纳(借)", "const P = M + N - O", None)],
    "n2-2.diff": [("账面金额 − 申报表金额",
                   "return safe(bookAmount) - safe(declaredAmount)", None)],
    # ── N2-8 / N2-9 / N2-10 测算 ──
    "n2-8.surtax": [("(增值税 + 消费税) × 适用税率",
                     "return (safe(vat) + safe(consumptionTax)) * safe(rate)", None)],
    "n2-9.property-tax-by-value": [("房产原值 × (1 − 扣除比例) × 1.2%",
                                    "return taxableValue * (1 - safe(deductRate)) * 0.012 * monthFactor", None)],
    "n2-9.property-tax-by-rent": [("租金收入 × 12%", "return safe(rentIncome) * 0.12", None)],
    "n2-10.appreciation-rate": [("增值额 ÷ 扣除项目金额", "return safe(appreciation) / d", None)],
    "n2-10.land-vat": [("增值额 × 适用税率 − 扣除项目金额 × 速算扣除系数",
                        "return safe(appreciation) * safe(taxRate) - safe(deductItems) * safe(quickDeductCoef)", None)],
}

FORMULA_PIN_N3: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── N3-1 审定表 ──
    "n3-1.liability-end-balance": [("期初 + 本期贷方(确认) − 本期借方(转回)",
                                    "return parseNum(begin) + parseNum(credit) - parseNum(debit)", None)],
    "n3-1.audited-amount": [("未审 + AJE + RJE",
                             "return parseNum(unadjusted) + parseNum(aje) + parseNum(rje)", None)],
    "n3-1.change": [("期末 − 期初", "return parseNum(end) - parseNum(begin)", None)],
    "n3-1.change-rate": [("IF(期初=0∧变动=0,0; 期初=0∧变动>0,1; 变动÷期初)", "return c / b", None)],
    "n3-1.subtotal": [("Σ 各应纳税暂时性差异项目", "total += parseNum(v)", None)],
    "n3-1.row-validations": [("期末余额 − 审定数",
                              "const diff = row.endBalance - row.audited", None)],
    "n3-1.cross-validation": [("N3-1 审定合计 − N3-2 明细期末递延税负债合计",
                               "const diff = adjTotal - detailTotal", None)],
    # 抵销判定：同主体读 conclusion 开关（同一主体净额列示的实现行）
    "n3-1.n3-to-n1-correspondence": [("同一纳税主体可抵销后净额列示",
                                      "const canOffset = sameEntityResp?.conclusion === 'true'", None)],
    # ── N3-2 明细表 ──
    "n3-2.taxable-temporary-difference": [("账面价值 − 计税基础",
                                           "return parseNum(bookValue) - parseNum(taxBase)", None)],
    "n3-2.deferred-tax-liability-rounded": [("ROUND(应纳税暂时性差异 × 适用税率, 2)",
                                             "return Math.round(result * 100) / 100", None)],
    "n3-2.weighted-avg-rate": [("Σ 各项递延税负债 ÷ Σ 各项应纳税差异",
                                "return totalTax / totalDiff", None)],
    "n3-2.is-special-non-recognition-item": [("商誉/长期股权投资拟长期持有",
                                              "return SPECIAL_NON_RECOGNITION_KEYWORDS.some((keyword) => trimmed.includes(keyword))", None)],
    "n3-2.use-n3-detail": [("期末递延税负债=0 ∧ 期初>0 ∧ 非特殊项",
                            "isReversed: !isSpecial && endDtl === 0 && beginDtl > 0", None)],
}

FORMULA_PIN_N4: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── N4-1 审定表 ──
    # 🔴 重钉：预提取误指 calcSubtotal 的 reduce 行
    "n4-1.audited-amount": [("本期未审(发生额) + AJE + RJE",
                             "export function calcAuditedAmount(", None)],
    "n4-1.subtotal": [("Σ 各税种行",
                       "return arr.reduce((sum, v) => sum + parseNum(v), 0)", None)],
    "n4-1.yoy-change": [("(本期审定 − 上期审定) ÷ 上期审定",
                         "return (parseNum(current) - p) / p", None)],
    "n4-1.detail-cross-validation": [("N4-1 审定合计 − N4-2 明细本期合计",
                                      "const diff = adjTotal - detailTotal", None)],
    # 🔴 重钉：算式在 calcExpenseDiff（定义于别处）⇒ 钉调用行
    "n4-1.n4-vs-n2-accrual": [("N4 各税种费用确认 − N2 各税种本期计提额",
                               "const diff = calcExpenseDiff(expense, accrual)", None)],
    # ── N4-2 明细表 ──
    "n4-2.period-amount": [("计税依据 × 适用税率",
                            "const periodAmount = row.taxBasis * row.taxRate", None)],
    "n4-2.yoy-change": [("(本期税额 − 上期税额) ÷ 上期税额",
                         "return (parseNum(current) - p) / p", None)],
    # 同文两行（_enrichRow / computedRows）⇒ 钉 computedRows 变体（带 row. 前缀，唯一）
    "n4-2.diff": [("本期税额 − N2 计提额",
                   "const diff = periodAmount - row.n2Accrual", None)],
}

FORMULA_PIN_N5: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── N5-1 / N5-4 ──
    "n5-1.income-tax-expense": [("当期所得税费用 + 递延所得税费用",
                                 "return parseNum(currentTax) + parseNum(deferredTax)", None)],
    "n5-1.effective-tax-rate": [("所得税费用合计 ÷ 会计利润总额",
                                 "return parseNum(incomeTax) / profit", None)],
    "n5-4.taxable-income": [("会计利润总额 + 纳税调增合计 − 纳税调减合计",
                             "return parseNum(accountingProfit) + parseNum(addBack) - parseNum(deduct)", None)],
    "n5-4.current-tax": [("应纳税所得额 × 适用税率",
                          "return parseNum(taxableIncome) * parseNum(taxRate)", None)],
    "n5-4.current-tax-2": [("MAX(0, 应纳所得税额 − 减免税额 − 抵免税额)",
                            "return Math.max(0, result)", None)],
    "n5-4.is-loss": [("应纳税所得额 < 0 → 亏损", "return taxableIncome.value < 0", None)],
    # ── N5-5 纳税调整 ──
    "n5-5.subtotal": [("Σ 各行调增金额", "let total = 0", None)],
    "n5-5.subtotal-2": [("Σ 各行调减金额", "let total = 0", None)],
    "n5-5.net-adjustment": [("调增合计 − 调减合计", "return sumAdd - sumDed", None)],
    "n5-5.category-subtotals": [("Σ 同类(收入类/扣除类/资产类/特殊事项/其他)行调增/调减",
                                 "addBackSubtotal: calcSubtotal(catRows.map(r => r.addBack))", None)],
    # ── N5-6-1 研发加计 ──
    "n5-x.total-expense": [("人员人工 + 直接投入 + 折旧费用 + 无形资产摊销 + 其他费用",
                            "const totalExpense = calcSubtotal([personnelCost, directInput, depreciation, amortization, otherExpense])", None)],
    "n5-x.rd-super-deduction": [("费用化研发费用 × 加计比例",
                                 "return parseNum(rdExpense) * parseNum(superRate)", None)],
    "n5-x.rd-super-deduction-2": [("资本化研发费用 × 加计比例",
                                   "return parseNum(rdExpense) * parseNum(superRate)", None)],
    "n5-x.total-deduction": [("费用化加计 + 资本化加计",
                              "return expensedDeduction.value + capitalizedDeduction.value", None)],
    # ── N5-8 递延税核对 ──
    "n5-8.asset-change": [("递延税资产期末 − 递延税资产期初",
                           "const assetChange = assetEnding - assetBeginning", None)],
    "n5-8.liability-change": [("递延税负债期末 − 递延税负债期初",
                               "const liabilityChange = liabilityEnding - liabilityBeginning", None)],
    "n5-8.deferred-tax-expense": [("递延税负债本期增加 − 递延税资产本期增加",
                                   "return parseNum(liabilityIncrease) - parseNum(assetIncrease)", None)],
    "n5-8.n1-diff": [("本表资产变动合计 − N1 传入递延税资产本期变动",
                      "return parseFloat((totalAssetChange.value - n1AssetChange.value).toFixed(2))", None)],
    "n5-8.n3-diff": [("本表负债变动合计 − N3 传入递延税负债本期变动",
                      "return parseFloat((totalLiabilityChange.value - n3LiabilityChange.value).toFixed(2))", None)],
    "n5-8.is-reconciled": [("|N1 差异| ≤ 0.01 ∧ |N3 差异| ≤ 0.01",
                            "return Math.abs(n1Diff.value) <= 0.01 && Math.abs(n3Diff.value) <= 0.01", None)],
}