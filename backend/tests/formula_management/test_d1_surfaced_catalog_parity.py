"""D1 公式元数据 ↔ 前端 D1 页面实际计算的一致性守卫。

spec: d1-formula-management-and-save-integrity-closure R1.4；
数据源改为生成物（spec d1-formula-center-instance-driven R5.1，任务 5）：公式文字只写在前端函数旁的
JSDoc 标签里，``backend/data/formula_meta/d1.json`` 由 ``scripts/gen/gen_d1_formula_meta.py`` 扫描生成
（生成物 ↔ 标签逐字节一致由 ``test_d1_formula_meta_gen.py`` 守），本文件经
``d1_formula_instance.load_meta`` 读生成物 —— 与公式中心实际读的是同一份。

目录是给审计师看的「这张表怎么算」，写错比不写更糟（2026-12-09 实测 6 条与代码不符，
其中业务模式判定显示的正是已修掉的反向逻辑）。四条判据：

1. 函数在用：说明（``source``）里的驼峰标识符、以及条目的 ``symbol``，必须在该表页面的 import 闭包里被引用
   （D1 共享计算模块里只有定义不算）；``symbol`` 还必须在 ``owner`` 所指模块的代码里出现 —— 声明文件
   ``d1FormulaDeclarations.ts`` 只有注释，条目靠 ``@symbol`` / ``@owner`` 指到真正执行的模块，按那里判。
2. 文字 = 代码：带算法常数 / 分支的条目在 ``FORMULA_PIN`` 里按元数据 id 登记；元数据里**同 id 的
   ``formula``** 必须含片段，函数定义块（JSDoc + 函数体，只看实现）必须含代码片段；定义块只在元数据
   ``file`` 指向的文件里找（或 PIN 显式写的文件），不在别的文件取第一个命中。
3. 表全覆盖：``D1_SHEET_LABEL_MAP`` 每张表都有元数据条目或登记「无计算」。
4. 「无计算」可证伪：其页面闭包不得引用 D1 共享计算模块的导出函数。

手写目录 ``D1_CATALOG`` 已退役（任务 9），过渡期「手写目录 ≡ 元数据」对账一并删除；公式中心对 D1 只读生成物。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d1 import D1_NO_COMPUTATION_SHEETS, D1_SHARED_SHEETS
from app.services.formula_hub import d1_formula_instance as fi

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "audit-platform/frontend/src"
WP = SRC / "components/workpaper"
COMPOSABLES = WP / "composables"
DECLARATIONS = COMPOSABLES / "d1FormulaDeclarations.ts"

#: D1 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD1FormulaEngine.ts",
    COMPOSABLES / "d1InspectionFormulas.ts",
    COMPOSABLES / "d1AdjudicationModel.ts",
    COMPOSABLES / "d1SharedFormulas.ts",
    COMPOSABLES / "templateChangeRate.ts",
}

#: sheet → 页面组件；宿主（全局勾稽告警）在每张表都挂着
SHEET_TAB = {
    "D1A": "d1/D1TabProcedure.vue",
    "D1-1": "d1/D1TabAdjudication.vue",
    "D1-2": "d1/D1TabDetailCategory.vue",
    "D1-3": "d1/D1TabDetailCustomer.vue",
    "D1-4": "d1/D1TabBadDebt.vue",
    "D1-5": "d1/D1TabAdjustment.vue",
    "D1-6": "d1/D1TabBusinessMode.vue",
    "D1-7": "d1/D1TabMemoReconciliation.vue",
    "D1-8": "d1/D1TabEndorsementDetail.vue",
    "D1-9": "d1/D1TabInterestCheck.vue",
    "D1-10": "d1/D1TabInventoryCount.vue",
    "D1-11": "d1/D1TabRelatedPartyCheck.vue",
    "D1-12": "d1/D1TabPledgeCheck.vue",
    "D1-13": "d1/D1TabVoucherCheck.vue",
    "D1-14": "d1/D1TabPolicyCheck.vue",
    "D1-15": "d1/D1TabEclCalc.vue",
    "D1-16": "d1/D1TabWriteoffCheck.vue",
    "附注上市": "d1/D1TabDisclosure.vue",
    "附注国企": "d1/D1TabDisclosure.vue",
}
HOST = "GtD1NotesReceivable.vue"

#: 元数据 id → [(元数据 formula 必含片段, 代码必含片段, 代码所在符号)]。第三项缺省 = 该条目的 symbol，
#: 在条目 ``file`` 里找；写符号名 = 条目 ``file`` 里的另一个符号；写 (符号, 仓库根相对文件) = 算式在别的文件里。
#: 全部写字面量：test_d1_formula_text_single_source 用 ``ast.literal_eval`` 读本表。
#: 第一项是「目录片段」：比对对象是元数据里**同 id 的 formula**（不再是手写目录）；只钉算法常数 / 分支这类
#: 短片段，不复写整句公式文字（整句只在前端标签里写一次，R4）。第二项「代码片段」取函数**实现**（不是注释），
#: 改了算式而标签没跟着改 ⇒ 红；规范化后比较（去空白、÷→/、−→-）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    "d1-9.discount-interest": [("÷365", "days)/365", None)],
    "d1-9.discount-days": [("贴现日晚于到期日→负数", "return(maturity-discount)/86400000", None)],
    "d1-7.opening-balance": [("YEAR(收到票据日期)<YEAR(截止日期)", "memoYear(receivedDate)<memoYear(cutoffDate)?amount:0", None)],
    "d1-6.business-mode": [
        ("Q1=是∧Q2=否→收取合同现金流量和出售", "if(q1==='Y'&&q2==='N')returnD1_MODE_COLLECT_AND_SELL", None),
        ("Q1=是∧Q2=是→其他业务模式", "if(q1==='Y'&&q2==='Y')returnD1_MODE_OTHER", None),
        ("Q3=是∧Q4≠是→收取合同现金流量和出售", "if(q3==='Y'&&q4!=='Y')returnD1_MODE_COLLECT_AND_SELL", None),
    ],
    "d1-7.credit-rating-suggestion": [("其余→A", "return'A'", None)],
    "d1-4.current-unadjusted": [("期初未审+本期计提+其他增加-本期转回-本期核销-其他减少（含收回）",
                                 "priorUnadjusted+provision-recovery-reversal-writeOff+other", None)],
    "d1-15.pull-from-d1-4": [
        ("期初未审+本期计提+其他增加-本期转回-本期核销-其他减少（含收回）",
         "priorUnadjusted+provision-recovery-reversal-writeOff+other",
         ("calcBadDebtEndBalance", "audit-platform/frontend/src/components/workpaper/composables/useD1FormulaEngine.ts")),
        ("+账项调整+重分类", "calcAuditedAmount(currentUnadjusted,parseNum(r.currentAje),parseNum(r.currentRje))",
         "parseD1_4Rows"),
    ],
    "note.movement-ending": [("收回或转回-核销-转销-其他变动", "prior+provision-reversal-writeOff-transfer-other", None)],
    "d1-2.current-unadjusted": [("期初未审+本期增加-本期减少", "priorUnadjusted+increase-decrease", None)],
    "d1-7.unexpired-endorsed-discounted": [
        ("IF(到期日<截止日期,0,", "if(maturity<cutoff)return0", None),
        ("IF(流转日期<到期日,本期背书+本期贴现,0)", "transfer<maturity?endorsed+discounted:0", None),
    ],
    "d1-1.change-rate": [
        ("期初=0且审定>0→1", "if(prior===0)returncurrent>0?1:'N/A'",
         ("calcTemplateChangeRate", "audit-platform/frontend/src/components/workpaper/composables/templateChangeRate.ts")),
        ("其他→变动额/期初审定数", "return(current-prior)/prior",
         ("calcTemplateChangeRate", "audit-platform/frontend/src/components/workpaper/composables/templateChangeRate.ts")),
    ],
    "d1-12.pledge-warning": [(">0.5", "pledgeRatio.value>0.5", None)],
    "d1-15.difference": [("应计提-期末坏账准备账面余额", "returnshouldProvision-actualProvision", None)],
    "d1-15.should-provision": [("余额×损失率", "returnbalance*lossRate", None)],
    "d1-4.ecl-difference": [("ECL应计提合计-本表小计期末审定数", "eclTestTotal.value-subtotalRow.value.currentAudited", None)],
    "d1-5.balance-check": [("<0.005", "Math.abs(balanceDiff.value)<BALANCE_TOLERANCE", None)],
    "d1-15.provision-vs-d1-4": [("④期末坏账准备账面余额合计-D1-4期末审定合计", "diff:d1_15-d1_4", None)],
    # 对比基准 = D1-4 本期计提合计（用户 2026-12-13 拍板，D1 修复方案 F2 选项 a；模板 D1-4 F22=F12+F17）
    "d1-16.writeoff-exceeds-provision": [
        ("本表核销合计>D1-4本期计提合计", "returnwriteoffTotal>provisionTotal", None),
        ("D1-4未填或本期计提合计≤0时未判定", "if(provisionTotal==null||provisionTotal<=0)returnfalse", None),
        ("D1-4本期计提合计", "d14ChangeTotals.value.present?d14ChangeTotals.value.provision:null",
         "d14ProvisionTotal"),
        ("（单项+组合）", "provision+=n(raw?.currentProvision)",
         ("readD1BadDebtChangeTotals",
          "audit-platform/frontend/src/components/workpaper/composables/d1AdjudicationModel.ts")),
    ],
    # ── 覆盖率扩展（spec d1-formula-center-value-and-binding-closure R2，任务 3.1）────────────────
    # D1-1 审定表
    "d1-1.audited": [("+账项调整(AJE)+重分类调整(RJE)", "returnn(unadj)+n(aje)+n(rje)", "d1Audited")],
    "d1-1.net-value": [("原值−坏账准备", "n(gross[k])-n(provision[k])", "d1NetAmounts")],
    "d1-1.section-subtotal": [("Σ区块内各票据种类行", "returnrows.reduce((sum,v)=>sum+v,0)", None)],
    "d1-1.change-amount": [("−期初审定数", "constchange=amounts.currentAudited-amounts.priorAudited", None)],
    "d1-1.gross-vs-d1-2": [("原值小计期末未审−D1-2合计期末未审",
                            "diff:t.grossTotal.currentUnadjusted-cat.currentUnadjusted", None)],
    "d1-1.bad-debt-vs-d1-4": [("坏账小计期末未审−D1-4合计期末未审",
                               "diff:t.provisionTotal.currentUnadjusted-bd.currentUnadjusted", None)],
    "d1-1.tb-check-current": [
        ("净值小计期末审定数−试算平衡表数（期末）", "netSubtotal.value?.currentAudited??0", None),
        ("净值小计期末审定数−试算平衡表数", "constrawDiff=auditedAmount-tbAmount", "buildTbDiff"),
    ],
    "d1-1.tb-check-prior": [("净值小计期初审定数−试算平衡表数（期初）", "netSubtotal.value?.priorAudited??0", None)],
    # D1-2 / D1-3 明细表
    "d1-2.prior-audited": [("+期初AJE+期初RJE", "returnunadjusted+aje+rje", None)],
    "d1-2.current-audited": [("+AJE+RJE", "returnunadjusted+aje+rje", None)],
    "d1-2.total": [("Σ各类别行", "returnrows.reduce((sum,v)=>sum+v,0)", None)],
    "d1-3.prior-audited": [("+期初AJE+期初RJE", "returnunadjusted+aje+rje", None)],
    "d1-3.closing-balance": [("+本期增加−本期减少",
                              "constcurrentBalance=row.priorUnadjusted+row.currentIncrease-row.currentDecrease", None)],
    "d1-3.current-unadjusted": [("+重分类", "constcurrentUnadjusted=currentBalance+row.reclassification", None)],
    "d1-3.current-audited": [("+AJE+RJE", "returnunadjusted+aje+rje", None)],
    "d1-3.subtotal": [("Σ各客户行", "returnrows.reduce((sum,v)=>sum+v,0)", None)],
    "d1-3.vs-d1-2": [
        ("期末审定", "checkRow('current','期末审定数',num(customer.currentAudited),cat.currentAudited)", None),
        ("D1-3全部行合计−D1-2合计", "constraw=detail-reference", "checkRow"),
        ("按分取整", "diff:Math.round(raw*100)/100", "checkRow"),
        ("差额≤0.005", "matched:Math.abs(raw)<=D1_ADJ_AMOUNT_TOLERANCE", "checkRow"),
        ("≤0.005", "constD1_ADJ_AMOUNT_TOLERANCE=0.005", "D1_ADJ_AMOUNT_TOLERANCE"),
    ],
    # D1-4 坏账准备
    "d1-4.prior-audited": [("+期初AJE+期初RJE", "returnunadjusted+aje+rje", None)],
    "d1-4.current-audited": [("+AJE+RJE", "returnunadjusted+aje+rje", None)],
    "d1-4.subtotal": [("Σ按单项计提行+按组合计提行", "returnrows.reduce((sum,v)=>sum+v,0)", None)],
    "d1-4.note-type-subtotal": [
        ("按票据种类逐列求和", "d1SumAmounts(bySlug.get(c.slug)??[])", None),
        ("明细行选择>行名写明", "constexplicit=String(raw?.noteType??'').trim()", "resolveD1BadDebtRowCategory"),
        (">D1-2只有一种有余额的票据", "if(withBalance.length===1)return{slug:withBalance[0].slug",
         "resolveD1BadDebtRowCategory"),
    ],
    "d1-4.note-type-check": [
        ("−本表小计期初/期末未审", "constpriorDiff=nt.priorUnadjusted-total.priorUnadjusted", None),
        ("差额≤0.01为一致", "Math.abs(priorDiff)<=0.01&&Math.abs(currentDiff)<=0.01", None),
    ],
    "d1-4.net-provision": [
        ("−|本期转回|", "returnparseNum(provision)-Math.abs(parseNum(reversal))",
         ("calcSourceEclProfitLoss", "audit-platform/frontend/src/components/workpaper/composables/gCycleSourceEcl.ts")),
    ],
    # D1-5 调整分录
    "d1-5.debit-credit-total": [
        ("Σ借方金额", "rows.value.reduce((s,r)=>s+parseNum(r.debitAmount),0)", None),
        ("Σ贷方金额", "rows.value.reduce((s,r)=>s+parseNum(r.creditAmount),0)", None),
    ],
    "d1-5.aje-rje-total": [
        ("按类别", ".filter(r=>mapCategory(r.category)==='账项调整')", None),
        ("按类别", ".filter(r=>mapCategory(r.category)==='报表调整')", None),
        ("Σmax(借方金额,贷方金额)", ".reduce((s,r)=>s+Math.max(r.debitAmount,r.creditAmount),0)", None),
    ],
    # D1-7 备查簿
    "d1-7.current-received": [("−年初余额", "returnamount-opening", None)],
    "d1-7.status-movements": [
        ("票据状态=背书", "endorsed:status==='背书'?amount:0", None),
        ("到期承兑", "matured:status==='到期承兑'?amount:0", None),
        ("贴现→票据金额，否则0", "discounted:status==='贴现'?amount:0", None),
    ],
    "d1-7.ending-balance": [("+本期收到−本期背书−本期到期承兑−本期贴现",
                             "returnbeginning+received-endorsed-matured-discounted", None)],
    "d1-7.memo-vs-ledger": [
        ("本期增加=Σ本期收到", "beginningBalance:gt.beginningBalance,currentIncrease:gt.currentReceived", None),
        ("本期减少=Σ（背书+到期承兑+贴现）",
         "constmemoDecrease=gt.currentEndorsed+gt.currentMatured+gt.currentDiscounted", None),
        ("差异=备查簿−明细账", "beginningBalance:memoTotal.beginningBalance-ledger.beginningBalance", None),
    ],
    "d1-7.unexpired-vs-derecognized": [
        ("−终止确认合计−未终止确认合计",
         "grandTotal.value.unexpiredEndorsedDiscounted-unexpiredSummaryTotal.value.derecognized"
         "-unexpiredSummaryTotal.value.notDerecognized", None),
    ],
    "d1-7.derecognition-suggestion": [
        ("状态为贴现/背书", "if(status!=='贴现'&&status!=='背书')return''", None),
        ("商业承兑→否", "if(noteType.includes('商业'))return'否'", None),
        ("→是；其余→否", "if(isHighCreditBank(acceptor))return'是'return'否'", None),
    ],
    # D1-8 背书贴现
    "d1-8.section-totals": [
        ("各数值列", "buildTotalRow(discountRows.value)", None),
        ("各数值列", "(totalasany)[f]=calcSubtotal(rows.map((r)=>(rasany)[f]asnumber))", "buildTotalRow"),
    ],
    "d1-8.discount-not-derecognized": [
        ("贴现区", "parseRows<{billAmount?:number;isDerecognized?:string;rowType?:string}>('D1-endorse-discount-rows')",
         None),
        ("「是否终止确认」≠是", ".filter(r=>r.rowType!=='summary'&&r.isDerecognized!=='是')", None),
    ],
    "d1-8.endorsed-transfer-total": [
        ("背书区", "parseRows<{billAmount?:number;rowType?:string}>('D1-endorse-transfer-rows')", None),
        ("汇票金额", ".reduce((s,r)=>s+parseNum(r.billAmount),0)", None),
    ],
    # D1-9 贴息
    "d1-9.interest-difference": [("−账面贴现利息", "returncalculated-booked", None)],
    "d1-9.totals": [
        ("Σ票面金额、应计利息、账面利息、差异", "calcSubtotal(rows.value.map((r)=>r.difference))", None),
        ("差异≠0的笔数", "rows.value.filter((r)=>r.difference!==0).length", None),
        ("最大单笔|差异|", "Math.max(max,Math.abs(r.difference))", None),
    ],
    # D1-10 监盘
    "d1-10.count-total": [
        ("Σ", "sumColumn(rows.value,'amount')", None),
        ("Σ", "rows.reduce((sum,row)=>sum+(Number(row[field])||0),0)",
         ("sumColumn", "audit-platform/frontend/src/components/workpaper/composables/d1InspectionFormulas.ts")),
    ],
    "d1-10.count-difference": [
        ("监盘金额合计−账面余额", "returnsumAmount.value-bookBalance.value", None),
        ("≠0提示", "returndifferenceAmount.value!==0", None),
    ],
    # D1-11 关联方
    "d1-11.closing-balance": [("+借方发生额−贷方发生额", "returnopeningBalance+debit-credit", None)],
    "d1-11.book-value": [("−坏账准备", "returnclosingBalance-badDebtProvision", None)],
    "d1-11.total": [
        ("Σ期初余额", "openingBalance:sumColumn(rows.value,'openingBalance')", None),
        ("期末余额", "closingBalance:sumColumn(rows.value,'closingBalance')", None),
        ("期后已兑现", "postHonored:sumColumn(rows.value,'postHonored')", None),
    ],
    "d1-11.vs-adjudication": [
        ("合计期末余额−D1-1", "returnsummaryRow.value.closingBalance-adjClosingBalance.value", None),
        ("D1-1原值期末审定合计", "adjTotals.value.grossTotal.currentAudited", "adjClosingBalance"),
    ],
    # D1-12 质押
    "d1-12.totals": [
        ("Σ票据金额", "sumColumn(rows.value,'noteAmount')", None),
        ("Σ质押金额", "sumColumn(rows.value,'pledgeAmount')", None),
    ],
    "d1-12.pledge-ratio": [
        ("质押金额合计÷D1-1净值期末审定合计", "returnpledgeTotal/adjBookValue", None),
        ("净值为0或无数据→N/A", "if(adjBookValue==null||adjBookValue===0)returnnull", None),
        ("D1-1净值期末审定合计", "adjTotals.value.hasData?adjTotals.value.netTotal.currentAudited:null",
         ("adjBookValue", "audit-platform/frontend/src/components/workpaper/composables/useD1PledgeCheck.ts")),
    ],
    "d1-12.vs-memo": [
        ("本表票据金额合计−D1-7", "checkRow('pledge','质押票据金额',num(pledgeNoteAmount),readD1MemoPledgedAmount(map))",
         None),
        ("「是否质押=是」的票据金额合计", "String(r.isPledged??'').trim()==='是')sum+=num(r.amount)",
         "readD1MemoPledgedAmount"),
        ("差额≤0.005", "constD1_ADJ_AMOUNT_TOLERANCE=0.005", "D1_ADJ_AMOUNT_TOLERANCE"),
    ],
    # D1-13 抽凭
    "d1-13.checked": [
        ("存在性、准确性、记录恰当性", "constchecks=[row.existenceCheck,row.accuracyCheck,row.appropriatenessCheck]", None),
        ("≠不适用", "checks.some((c)=>c!==''&&c!=='不适用')", None),
        ("Σ金额", "returnsumColumn(checkedRows,'amount')", None),
    ],
    "d1-13.exception-rate": [
        ("例外金额÷已核对金额", "returnexceptionAmount/totalCheckedAmount", None),
        ("已核对金额=0→0", "if(totalCheckedAmount===0)return0", None),
        ("存在性例外=未核实", "r.existenceCheck==='未核实'",
         ("exceptionSummary", "audit-platform/frontend/src/components/workpaper/composables/useD1SamplingVouching.ts")),
        ("准确性例外=金额不一致", "r.accuracyCheck==='金额不一致'",
         ("exceptionSummary", "audit-platform/frontend/src/components/workpaper/composables/useD1SamplingVouching.ts")),
        ("记录恰当性例外=不恰当", "r.appropriatenessCheck==='不恰当'",
         ("exceptionSummary", "audit-platform/frontend/src/components/workpaper/composables/useD1SamplingVouching.ts")),
    ],
    "d1-13.exceeds-tolerance": [(">可容忍误差率", "exceptionSummary.value.some((row)=>row.rate>tolerableErrorRate.value)",
                                 None)],
    "d1-13.inspection-ratios": [
        ("借方=本期增加", "['debit','本期借方',cat.increase,num(checked.debit)]", None),
        ("贷方=本期减少", "['credit','本期贷方',cat.decrease,num(checked.credit)]", None),
        ("期末=期末审定", "['ending','期末余额',cat.currentAudited,num(checked.ending)]", None),
        ("检查金额÷D1-2账面金额", "returnMath.round((checked/book)*10000)/10000", "ratio"),
        ("账面=0→空", "if(book===0)returnnull", "ratio"),
    ],
    # D1-15 ECL
    "d1-15.total": [
        ("逐列", "balance:rows.reduce((s,r)=>s+r.balance,0)", None),
        ("组合合计+单项合计", "balance:portfolioSum.balance+individualSum.balance", "calculateGrandTotal"),
    ],
    "d1-15.exceeds-materiality": [("∧|差异合计|>重要性", "returnmateriality>0&&Math.abs(totalDifference)>materiality",
                                   None)],
    "d1-15.ecl-vs-d1-4": [
        ("ECL应计提合计−D1-4小计期末审定", "eclShouldProvision.value-badDebtTotalAudited.value", None),
        ("|差异|>1", "if(should>0&&Math.abs(diff)>1)",
         ("globalAlerts", "audit-platform/frontend/src/components/workpaper/GtD1NotesReceivable.vue")),
    ],
    # D1-16 转回核销
    "d1-16.totals": [
        ("Σ转回金额", "sumArray(reversalRows.value.map((r)=>r.reversalAmount))", None),
        ("Σ原计提金额", "sumArray(reversalRows.value.map((r)=>r.priorProvisionAmount))", None),
        ("Σ核销金额", "sumArray(writeoffRows.value.map((r)=>r.writeoffAmount))", None),
    ],
    "d1-16.reversal-diff": [
        ("−D1-4本期转回与收回合计", "reversalTotalE.value-d14ReversalTotal.value", None),
        ("本期转回与收回合计", "reversal+=n(raw?.currentReversal)+n(raw?.currentRecovery)",
         ("readD1BadDebtChangeTotals",
          "audit-platform/frontend/src/components/workpaper/composables/d1AdjudicationModel.ts")),
    ],
    "d1-16.writeoff-diff": [("−D1-4本期核销合计", "writeoffTotalC.value-d14WriteoffTotal.value", None)],
    "d1-16.reversal-exceeds-provision": [("转回金额>0∧转回金额>原计提金额",
                                          "returnreversalAmount>0&&reversalAmount>priorProvision", None)],
    # 附注
    "note.class-derived-columns": [
        ("比例=行余额÷合计余额", "ratio:safeDivide(row.balance,totalBalance)", "deriveClassRow"),
        ("预期信用损失率=坏账准备÷账面余额", "lossRate:safeDivide(row.provision,row.balance)", "deriveClassRow"),
        ("账面价值=账面余额−坏账准备", "bookValue:calcNetValue(row.balance,row.provision)", "deriveClassRow"),
    ],
    "note.subtotals": [("各列Σ", "returnrows.reduce((sum,v)=>sum+v,0)", None)],
    "note.soe-portfolio-subtotals": [
        ("无明细时取分类表对应组合行", "hasDetail?detail.reduce((s,r)=>s+(r.balance||0),0):classRowBalance(kind,'balance')",
         None),
        ("小计与合计的预期信用损失率=坏账准备÷应收票据余额", "lossRate:ratioOf(c.provision,c.balance)", None),
    ],
    "note.soe-portfolio-aging": [("坏账准备÷应收票据余额", "lossRate:ratioOf(r.provision||0,r.balance||0)", None)],
    "note.internal-checks": [("F4-3明细和=合计", "sum(input.summaryRows,r=>num(r[field]asnumber))", None)],
}

#: PIN 候选（R2.1）：分类为「计算」或「logic_check」、且 formula 含运算符的元数据条目 —— 由元数据现算，不写死条数。
_OPERATOR = re.compile(r"[+\-−×÷*/<>≤≥≠Σ]|\bIF\(|\bMAX\(|\bMIN\(")

#: 覆盖率下限（R2.2）：候选中被 FORMULA_PIN 钉住的比例
PIN_COVERAGE_MIN = 0.9

#: 候选但不钉的元数据 id → 理由（R2.3）。只放确实没有可钉 TS 片段的（如算式只在页面模板表达式里）；
#: 已钉住或已不是候选的留在这里即过期（R2.4）。全部写字面量。
#: 任务 3.1 逐条读代码后 75 个候选都找到了实现片段，故为空。
PIN_EXEMPT: dict[str, str] = {}

#: 必须留在声明文件 ``d1FormulaDeclarations.ts`` 的元数据 id → 理由（spec d1-formula-center-value-and-binding-closure
#: R1.1 / R1.3，决策 D1）。其余标签一律写在执行代码的声明正上方；声明文件多出或少了条目，守卫点名该 id。
#: 全部写字面量（与 FORMULA_PIN 同样可被 ``ast.literal_eval`` 读）。
DECLARATION_REGISTRY: dict[str, str] = {
    "d1-4.net-provision": "执行函数 calcSourceEclProfitLoss 定义在 G 循环共用的 gCycleSourceEcl.ts，不在 D1 扫描范围"
                          " SCAN_GLOBS 内；不把共用文件加进扫描范围，以免扫到其他循环的标签（决策 D1）",
}

#: 页面编制提示 / 提示文字里的口径常数（spec d1-formula-center-value-and-binding-closure R8，任务 12.1）：
#: 元数据 id → [(相对 components/workpaper 的页面文件, 常数)]。只登记常数或阈值，不登记整句；常数须在剔除注释后的
#: 页面里出现（R8.2），且规范化后出现在同 id 元数据 formula 里（R8.3）—— 改了口径只改一边 ⇒ 红。
#: 初始登记 = grep ``d1/D1Tab*.vue`` 的 365 / 0.5 / 50% / 0.005 / 5% / 1 元等常数后，取同时出现在该 id formula 里的。
#: 全部写字面量（可被 ``ast.literal_eval`` 读）。
GUIDANCE_PIN: dict[str, list[tuple[str, str]]] = {
    # 编制提示「…/ 365」「分母采用 365 天」与审计过程「P×R×D/365」
    "d1-9.discount-interest": [("d1/D1TabInterestCheck.vue", "365")],
    # 编制提示「质押比例超过50%时…」与预警标签「质押比例超过50%」
    "d1-12.pledge-warning": [("d1/D1TabPledgeCheck.vue", "50%")],
    # 取数按钮旁提示的显示阈值只写在页面模板里（|diff| > 0.005 才出「差异 … 可点从D1-4取数」），FORMULA_PIN 钉不到
    "d1-15.provision-vs-d1-4": [("d1/D1TabEclCalc.vue", "0.005")],
}

_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")
_CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")


_IMPORT_STMT_RE = re.compile(r"""\bimport\s+(?:type\s+)?(?:\{[^}]*\}|[\w$]+|\*\s+as\s+\w+)(?:\s*,\s*\{[^}]*\})?"""
                             r"""\s*from\s*['"][^'"]+['"]""", re.S)


def _uses_only(text: str) -> str:
    """找「用处」时剔注释与 import 语句：只 import 不调用、或只在注释里提到，都不算在用
    （2026-12-13 E1 守卫变异实测：页面改成内联算式后 import 行还留着函数名，不剔就假绿；
    剔掉后 D5 / D6 / D7 抓出 5 条引用已删 adjustmentTotals / 错用 calcChangeRate 的条目）。"""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"(?<![:'\"])//[^\n]*", "", text)
    return _IMPORT_STMT_RE.sub("", text)


def _norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("＝", "="), ("（", "（")):
        text = text.replace(a, b)
    return text


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _resolve(base: Path, spec: str) -> Path | None:
    target = (base.parent / spec).resolve()
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def _closure(entry: str, depth: int = 2) -> frozenset[Path]:
    start = (WP / entry).resolve()
    seen = {start}
    frontier = [start]
    for _ in range(depth):
        nxt = []
        for f in frontier:
            for spec in _IMPORT_RE.findall(_read(f)):
                hit = _resolve(f, spec)
                if hit and hit not in seen and hit.suffix in (".ts", ".vue"):
                    seen.add(hit)
                    nxt.append(hit)
        frontier = nxt
    return frozenset(seen)


def _sheet_files(sheet: str) -> frozenset[Path]:
    return _closure(SHEET_TAB[sheet]) | _closure(HOST, 1)


def _used_in(sheet: str, symbol: str) -> bool:
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    return any(pat.search(_uses_only(_read(f))) for f in _sheet_files(sheet) if f not in {s.resolve() for s in SHARED})


@lru_cache(maxsize=None)
def _modules_named(stem: str) -> tuple[Path, ...]:
    """前端里文件名（不含扩展名）= ``stem`` 的模块（``@owner`` 指向的执行模块）。"""
    return tuple(sorted(p for ext in ("ts", "vue") for p in SRC.rglob(f"{stem}.{ext}")
                        if "__tests__" not in p.parts and ".spec." not in p.name))


def _definition_block(symbol: str, file: str) -> str:
    """函数 / computed 的定义块：前置 JSDoc + 定义起 80 行。

    只在 ``file``（仓库根相对路径，与元数据 ``file`` 字段同格式）里找声明；找不到即失败，不回退到别的文件
    的第一个命中 —— 通用名（``summaryRow``、``sumAmount``）因此不会取错文件（spec
    d1-formula-center-value-and-binding-closure R1.5）。"""
    path = REPO / file
    assert path.is_file(), f"{symbol} 的定义文件不存在：{file}"
    return _definition_block_in({file: _read(path)}, symbol, file)


def _definition_block_in(texts: dict[str, str], symbol: str, file: str) -> str:
    """:func:`_definition_block` 的纯函数部分：``texts`` = {仓库根相对路径: 文件文本}，只取 ``texts[file]``，
    其余文件里有同名声明也不看（变异检验与用例传内存文本，不读磁盘）。"""
    pat = re.compile(rf"(?:function\s*\*?\s*{re.escape(symbol)}\b|(?:const|let)\s+{re.escape(symbol)}\b)")
    text = texts[file]
    m = pat.search(text)
    assert m, f"{file} 里找不到 {symbol} 的定义"
    head = text.rfind("/**", 0, m.start())
    # 只认紧贴声明的 JSDoc（结束符与声明之间只有空白 / export）：否则会把上方别的声明的注释当头，
    # 80 行窗口落在无关代码上、够不到本声明的实现（.vue 宿主 globalAlerts 实测）
    attached = head != -1 and re.fullmatch(r"\s*(?:export\s+)?", text[text.find("*/", head) + 2:m.start()]) is not None
    start = head if attached and m.start() - head < 3000 else m.start()
    lines = text[start:].split("\n")
    return "\n".join(lines[:80])


def _pin_target(code_symbol: str | tuple[str, str] | None, entry: dict) -> tuple[str, str]:
    """FORMULA_PIN 第三项 → (符号, 文件)：缺省 = 条目的 symbol / file；写符号名 = 条目 file 里的另一个符号；
    写 (符号, 文件) = 算式在别的文件里（如共享计算模块）。"""
    if code_symbol is None:
        return entry["symbol"], entry["file"]
    if isinstance(code_symbol, tuple):
        return code_symbol
    return code_symbol, entry["file"]


def _code_only(block: str) -> str:
    """去掉注释（`/** */`、`//`），只留实现 —— 片段必须出现在代码里，写在注释里不算。"""
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _meta() -> list[dict]:
    """生成物条目（与公式中心同一读取入口；每次现读，变异检验替换文件内容即生效）。"""
    return fi.load_meta()


def _meta_by_id() -> dict[str, dict]:
    return {e["id"]: e for e in _meta()}


def _sheet_entries():
    """（表, 元数据条目）—— 每条在它登记的每张表上各出一次（附注两版各自判一次）。"""
    for e in _meta():
        for sheet in e["sheets"]:
            yield sheet, e


def _meta_ids() -> list[str]:
    return [e["id"] for e in _meta()]


# ── 判据 1：函数在用 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_cited_symbols_are_used_by_that_sheet(meta_id):
    e = _meta_by_id()[meta_id]
    symbols = list(dict.fromkeys([*_CAMEL_RE.findall(e["source"] or ""), e["symbol"]]))
    problems = [f"{sheet} 页面代码里没有 {s}" for sheet in e["sheets"] for s in symbols if not _used_in(sheet, s)]
    assert not problems, f"「{e['name']}」({meta_id})：" + "；".join(problems)


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_symbol_lives_in_owner_module(meta_id):
    """``@symbol`` 必须出现在 ``@owner`` 模块的代码里（剔注释与 import）。声明文件条目据此证明不是空壳。"""
    e = _meta_by_id()[meta_id]
    modules = _modules_named(e["owner"])
    assert modules, f"{meta_id}：@owner {e['owner']} 在前端找不到对应模块"
    assert DECLARATIONS not in modules, f"{meta_id}：@owner 不能指回声明文件本身"
    pat = re.compile(rf"\b{re.escape(e['symbol'])}\b")
    assert any(pat.search(_uses_only(_read(p))) for p in modules), (
        f"{meta_id}：@symbol {e['symbol']} 不在 @owner {e['owner']} 的代码里（"
        f"{', '.join(p.relative_to(SRC).as_posix() for p in modules)}）")


def test_declaration_entries_carry_explicit_owner():
    """声明文件里的条目，owner 缺省值会是 ``d1FormulaDeclarations`` —— 出现即说明忘了写 @owner。"""
    lazy = [e["id"] for e in _meta() if e["file"].endswith("d1FormulaDeclarations.ts")
            and e["owner"] == DECLARATIONS.stem]
    assert not lazy, lazy


# ── 声明文件登记表（R1.1 / R1.3）─────────────────────────────────────────────

_JSDOC_RE = re.compile(r"/\*\*(?!\*)(.*?)\*/", re.S)  # 与生成器 _BLOCK_RE 同口径
_ID_TAG_RE = re.compile(r"^\s*\*?\s*@id\s+(\S+)", re.M)


def declaration_ids_in_text(text: str) -> set[str]:
    """声明文件文本里 JSDoc 块中 ``@id`` 标签的值（文件头说明里提到 id 但不写 ``@id`` 的不算）。"""
    return {m.group(1) for block in _JSDOC_RE.findall(text) for m in _ID_TAG_RE.finditer(block)}


def declaration_ids_in_meta(meta: list[dict], declaration_file: str) -> set[str]:
    """元数据里 ``file`` 指向声明文件的条目 id。"""
    return {e["id"] for e in meta if e["file"] == declaration_file}


def declaration_registry_problems(text_ids: set[str], meta_ids: set[str], registry: dict[str, str]) -> list[str]:
    """两路 id 集合（解析声明文件文本 / 元数据 ``file`` 字段）各自与登记表键比较，并互相比较；
    返回问题清单（空 = 一致），每条点名 id。理由为空也算问题。"""
    problems = []
    keys = set(registry)
    for label, ids in (("声明文件文本", text_ids), ("元数据 file 指向声明文件的条目", meta_ids)):
        for i in sorted(ids - keys):
            problems.append(f"{label}里有 {i}，但未登记在 DECLARATION_REGISTRY（能挂到执行代码上就迁过去，不能迁就登记理由）")
        for i in sorted(keys - ids):
            problems.append(f"DECLARATION_REGISTRY 登记了 {i}，但{label}里没有（已迁走就删掉登记）")
    for i in sorted(text_ids ^ meta_ids):
        problems.append(f"{i}：声明文件文本与元数据不一致（生成物过期，重跑 gen_d1_formula_meta.py --write）")
    for i, reason in registry.items():
        if not reason.strip():
            problems.append(f"DECLARATION_REGISTRY 的 {i} 没写理由")
    return problems


def test_declaration_file_matches_registry():
    declaration_file = DECLARATIONS.relative_to(REPO).as_posix()
    problems = declaration_registry_problems(
        declaration_ids_in_text(_read(DECLARATIONS)), declaration_ids_in_meta(_meta(), declaration_file),
        DECLARATION_REGISTRY)
    assert not problems, "\n".join(problems)


def test_definition_block_reads_only_the_meta_file():
    """同名符号在两个文件里都有声明时，只取 ``file`` 指向的那一份（R1.5）。"""
    texts = {
        "a/first.ts": "/** 甲 */\nconst summaryRow = computed(() => sumA(rows))\n",
        "b/second.ts": "/** 乙 */\nconst summaryRow = computed(() => sumB(rows))\n",
    }
    assert "sumB" in _definition_block_in(texts, "summaryRow", "b/second.ts")
    assert "sumA" not in _definition_block_in(texts, "summaryRow", "b/second.ts")
    assert "sumA" in _definition_block_in(texts, "summaryRow", "a/first.ts")
    with pytest.raises(AssertionError):
        _definition_block_in({"a/first.ts": texts["a/first.ts"], "c/none.ts": "const other = 1\n"},
                             "summaryRow", "c/none.ts")


# ── 判据 2：文字 = 代码 ───────────────────────────────────────────────────────


def test_pinned_fragments_match_code_and_meta():
    meta = _meta_by_id()
    problems = []
    for meta_id, pins in FORMULA_PIN.items():
        e = meta.get(meta_id)
        if e is None:
            problems.append(f"FORMULA_PIN 的 {meta_id} 在元数据里不存在（标签删了或 id 改了，失效登记）")
            continue
        for formula_frag, code_frag, code_symbol in pins:
            owner, file = _pin_target(code_symbol, e)
            if _norm(code_frag) not in _norm(_code_only(_definition_block(owner, file))):
                problems.append(f"[{meta_id}] 代码 {owner}（{file}）的实现不含「{code_frag}」（算式变了，标签要跟着改）")
            if _norm(formula_frag) not in _norm(e["formula"]):
                problems.append(f"[{meta_id}] 元数据 formula「{e['formula']}」不含「{formula_frag}」")
    assert not problems, "\n".join(problems)


# ── 判据 2b：PIN 覆盖率（R2）──────────────────────────────────────────────────


def pin_candidates(meta: list[dict]) -> set[str]:
    """元数据里该钉算式的条目 id：分类为「计算」/「logic_check」且 formula 含运算符（R2.1）。"""
    return {e["id"] for e in meta
            if e.get("category") in ("计算", "logic_check") and _OPERATOR.search(e.get("formula") or "")}


def pin_coverage(candidates: set[str], pinned: set[str], exempt: dict[str, str]) -> tuple[float, list[str]]:
    """覆盖判定（纯函数）：返回（覆盖率, 问题清单），问题逐条点名 id。

    - 覆盖率 = 候选中已钉的数量 ÷ 候选总数（豁免不算覆盖；无候选记 1.0）；
    - 缺口 = 候选 − 已钉 − 豁免（R2.3）；
    - 过期豁免 = 豁免里已被钉住的、或已不是候选的（R2.4）；豁免理由为空也算问题。"""
    coverage = len(candidates & pinned) / len(candidates) if candidates else 1.0
    problems = [f"{i}：含运算的公式既没在 FORMULA_PIN 钉片段，也没在 PIN_EXEMPT 写理由"
                for i in sorted(candidates - pinned - set(exempt))]
    problems += [f"PIN_EXEMPT 的 {i} 已在 FORMULA_PIN 钉住（过期豁免，删掉豁免）" for i in sorted(set(exempt) & pinned)]
    problems += [f"PIN_EXEMPT 的 {i} 已不是 PIN 候选（分类或 formula 变了 / id 已删，过期豁免）"
                 for i in sorted(set(exempt) - candidates)]
    problems += [f"PIN_EXEMPT 的 {i} 没写理由" for i, reason in sorted(exempt.items()) if not reason.strip()]
    return coverage, problems


def test_formula_pin_covers_candidates():
    candidates = pin_candidates(_meta())
    assert candidates, "元数据里没有 PIN 候选（读取路径或分类口径变了）"
    coverage, problems = pin_coverage(candidates, set(FORMULA_PIN), PIN_EXEMPT)
    uncovered = sorted(candidates - set(FORMULA_PIN))
    assert coverage >= PIN_COVERAGE_MIN, (
        f"FORMULA_PIN 覆盖率 {coverage:.3f} < {PIN_COVERAGE_MIN}（候选 {len(candidates)}，未钉：{uncovered}）")
    assert not problems, "\n".join(problems)


def test_pin_coverage_names_gaps_and_stale_exemptions():
    """判定函数点名缺口与两类过期豁免；豁免不计入覆盖。"""
    coverage, problems = pin_coverage({"a", "b", "c", "d"}, {"a", "b", "x"}, {"c": "理由", "b": "理由", "y": "理由"})
    assert coverage == 0.5
    text = "\n".join(problems)
    assert "d：" in text and "c：" not in text
    assert "PIN_EXEMPT 的 b 已在 FORMULA_PIN" in text
    assert "PIN_EXEMPT 的 y 已不是 PIN 候选" in text
    assert pin_coverage(set(), set(), {}) == (1.0, [])
    assert pin_candidates([
        {"id": "p", "category": "计算", "formula": "甲 ÷ 乙"},
        {"id": "q", "category": "logic_check", "formula": "MAX(甲, 乙)"},
        {"id": "r", "category": "取数", "formula": "甲 + 乙"},
        {"id": "s", "category": "计算", "formula": "取自 D1-2 合计"},
        {"id": "t", "category": "计算", "formula": "按票据种类汇总"},
    ]) == {"p", "q", "s"}


# ── 判据 2c：页面编制提示常数（R8）────────────────────────────────────────────


def guidance_constant_in(text: str, const: str) -> bool:
    """``const`` 以数字边界出现在 ``text`` 里：前面不是数字或「数字.」，后面不是数字或「.数字」——
    「365」不被「1365」「365.25」命中，「0.5」不被「0.05」「0.55」「10.5」命中；句末的「365。」照常命中。"""
    return re.search(rf"(?<!\d)(?<!\d\.){re.escape(const)}(?!\.?\d)", text) is not None


def guidance_page_problems(pin: dict[str, list[tuple[str, str]]], texts: dict[str, str]) -> list[str]:
    """R8.2（纯函数）：``texts`` = {相对 components/workpaper 的文件: 文件文本}。常数在剔除注释（``//``、
    ``/* */``、``<!-- -->``）后的页面文本里查找；问题逐条点名 id、文件与常数。"""
    problems = []
    for meta_id, pins in pin.items():
        for file, const in pins:
            text = texts.get(file)
            if text is None:
                problems.append(f"[{meta_id}] GUIDANCE_PIN 登记的页面 {file} 不存在")
            elif not guidance_constant_in(_uses_only(text), _norm(const)):
                problems.append(f"[{meta_id}] 页面 {file} 剔除注释后找不到常数「{const}」（页面口径改了，元数据与登记要跟着改）")
    return problems


def guidance_meta_problems(pin: dict[str, list[tuple[str, str]]], meta_by_id: dict[str, dict]) -> list[str]:
    """R8.3（纯函数）：登记常数（规范化后）必须出现在同 id 元数据 formula（规范化后）里；问题点名 id、文件与常数。"""
    problems = []
    for meta_id, pins in pin.items():
        e = meta_by_id.get(meta_id)
        if e is None:
            problems.append(f"GUIDANCE_PIN 的 {meta_id} 在元数据里不存在（标签删了或 id 改了，失效登记）")
            continue
        for file, const in pins:
            if not guidance_constant_in(_norm(e.get("formula") or ""), _norm(const)):
                problems.append(f"[{meta_id}] 元数据 formula「{e.get('formula')}」不含页面 {file} 的常数「{const}」"
                                "（页面与公式文字口径不一致）")
    return problems


def _guidance_texts() -> dict[str, str]:
    files = {f for pins in GUIDANCE_PIN.values() for f, _ in pins}
    return {f: _read(WP / f) for f in files if (WP / f).is_file()}


def test_guidance_constants_present_in_page():
    assert GUIDANCE_PIN, "GUIDANCE_PIN 为空"
    problems = guidance_page_problems(GUIDANCE_PIN, _guidance_texts())
    assert not problems, "\n".join(problems)


def test_guidance_constants_in_meta_formula():
    problems = guidance_meta_problems(GUIDANCE_PIN, _meta_by_id())
    assert not problems, "\n".join(problems)


# ── 判据 3：表全覆盖 ─────────────────────────────────────────────────────────


def _label_map_sheets() -> set[str]:
    label_map = _read(COMPOSABLES / "d1SheetLabels.ts")
    block = label_map[label_map.index("D1_SHEET_LABEL_MAP"):label_map.index("D1_INDEX_ROWS")]
    return set(re.findall(r"^\s*'?([^':\s]+)'?\s*:", block, re.M)) - {"D1_SHEET_LABEL_MAP"}


def test_every_sheet_has_entries_or_is_declared_without_computation():
    sheets = _label_map_sheets()
    assert len(sheets) == 19, sheets
    covered = {s for e in _meta() for s in e["sheets"]}
    assert all(target in covered for target in D1_SHARED_SHEETS.values())
    uncovered = sheets - covered - set(D1_NO_COMPUTATION_SHEETS) - set(D1_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not covered & set(D1_NO_COMPUTATION_SHEETS), "登记「无计算」的表却有元数据条目"
    assert set(SHEET_TAB) == sheets


# ── 判据 4：「无计算」可证伪 ─────────────────────────────────────────────────


@pytest.mark.parametrize("sheet", sorted(D1_NO_COMPUTATION_SHEETS))
def test_no_computation_claim_is_falsifiable(sheet):
    exported = set()
    for f in SHARED:
        exported |= set(re.findall(r"export\s+(?:function|const)\s+(\w+)", _read(f)))
    shared = {s.resolve() for s in SHARED}
    hits = sorted({
        sym for f in _closure(SHEET_TAB[sheet]) if f not in shared
        for sym in exported if re.search(rf"\b{sym}\b", _read(f))
    })
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"
