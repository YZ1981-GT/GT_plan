"""E1 货币资金公式管理中心只读条目（原在 ``wp_formula.py``，2026-12-15 因该文件行数顶格搬出，内容不变）。

* :data:`E1_SHEET_FORMULAS`：E1-1 之外各 sheet 的取数 / 计算 / 逻辑审核目录（守卫 ``test_e1_surfaced_catalog_parity``）；
* :func:`e1_surfaced_rows`：``_build_surfaced_formulas`` 的 E1 分支（TB 核对 + E1-1 表间公式 + 目录 + 四表库叶子取数）。
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

# ─── E1 货币资金 各 sheet 取数/计算/逻辑审核公式目录（只读 surfacing）──────────────
# 与 useE1FormulaEngine（共享纯函数公式引擎）+ 各 sheet composable 同源，不臆造。
# 让公式管理中心底稿节点对 E1-1 之外的每张 sheet 也能体现其取数逻辑（对齐 E1-1 标准）。
# 格式：sheet_code -> [(项目名称, 公式, 分类, 说明, 来源), ...]
# 分类：取数 / 计算 / logic_check(逻辑审核) / 只读溯源
E1_SHEET_FORMULAS: dict[str, list[tuple[str, str, str, str, str]]] = {
    # E1-2 现金明细表（按币种）
    "E1-2": [
        ("期末余额（原币）", "期初余额 + 本期增加 - 本期减少", "计算",
         "各币种期末原币余额链式计算（calcCashBalance）", "E1-2 现金明细表"),
        ("期末折算人民币", "期末余额（原币） × 期末汇率", "计算",
         "外币现金按期末汇率折算人民币（calcFxConvert）", "E1-2 现金明细表"),
        ("期末审定数（人民币）", "期末折算人民币 + 审计调整（原币） × 期末汇率", "计算",
         "期末审定数 = 期末折算人民币 + 审计调整折算", "E1-2 现金明细表"),
        ("现金合计（期末未审·人民币）", "Σ 各币种期末折算人民币", "计算",
         "现金明细合计写入 E1-cash-detail-total-unaudited，供 E1-1 审定表取数", "E1-2 现金明细表"),
    ],
    # E1-3 银行存款明细表（本金/应计利息 × 银行机构/财务公司/其他货币资金）
    "E1-3": [
        ("期末余额", "期初余额 + 本期增加 - 本期减少", "计算",
         "银行存款期末余额链式计算（本币口径）", "E1-3 银行存款明细表"),
        ("审定数", "期末余额 + 审计调整", "计算",
         "审定数 = 期末余额 + 审计调整（单列合并）", "E1-3 银行存款明细表"),
        ("外币各列（人民币）", "外币原币各列 × 期末汇率", "计算",
         "多币种版：期初/增加/减少/期末原币按汇率折算人民币（calcFxConvert）", "E1-3 银行存款明细表"),
        ("账户-对账单差异", "审定数 − 对账单余额", "logic_check",
         "账面审定数与银行对账单余额核对，差异≠0 须查明", "E1-3 银行存款明细表"),
        ("函证差异", "审定数 − 函证回函金额", "logic_check",
         "账面审定数与银行函证回函金额核对（函证回函自动回写）", "E1-3 银行存款明细表 / D0 函证"),
        ("存款本金合计（期末未审）", "Σ（银行机构 + 财务公司）期末余额", "计算",
         "写入 E1-bank-detail-principal-total-unaudited，供 E1-1 银行存款取数", "E1-3 银行存款明细表"),
        ("其他货币资金合计（期末未审）", "Σ 其他货币资金组期末余额", "计算",
         "写入 E1-bank-detail-other-total-unaudited，供 E1-1 其他货币资金取数", "E1-3 银行存款明细表"),
    ],
    # E1-4 数字货币明细表
    "E1-4": [
        ("期末余额（数量）", "期初数量 + 本期增加 - 本期减少", "计算",
         "数字货币期末数量链式计算（calcCashBalance）", "E1-4 数字货币明细表"),
        ("本位币折算", "数字货币数量 × 单位价格（汇率）", "计算",
         "数字货币按期末单价折算本位币（calcFxConvert）", "E1-4 数字货币明细表"),
        ("数字货币合计（期末未审）", "Σ 各数字货币本位币折算", "计算",
         "写入 E1-digital-total-unaudited，供 E1-1 其他货币资金/审定表取数", "E1-4 数字货币明细表"),
    ],
    # E1-5 调整分录汇总表
    "E1-5": [
        ("借贷平衡校验", "Σ 借方金额 = Σ 贷方金额", "logic_check",
         "调整分录汇总底部借贷平衡校验（isBalanced，容差 0.001）", "E1-5 调整分录"),
        ("按项目归集账项调整", "按项目汇总各调整分录借贷净额", "取数",
         "调整分录按货币资金项目归集，回写 E1-1 审定表各项账项调整列", "E1-5 调整分录"),
    ],
    # E1-6 银行存款余额调节表
    "E1-6": [
        ("调节后企业余额", "账面余额 + 银行已收企业未收 − 银行已付企业未付", "计算",
         "企业账面侧调节；未达项按明细逐笔求和（useE1Reconciliation.recalcRow）", "E1-6 余额调节表"),
        ("调节后银行余额", "对账单余额 + 企业已收银行未收 − 企业已付银行未付", "计算",
         "银行对账单侧调节；未达项按明细逐笔求和（useE1Reconciliation.recalcRow）", "E1-6 余额调节表"),
        ("调节差异", "调节后企业余额 − 调节后银行余额", "logic_check",
         "两侧调节后余额应相等，差异≠0（容差 0.005）须查明", "E1-6 余额调节表"),
        ("对账单余额核对", "E1-6 对账单余额 ↔ E1-3 同账号对账单余额", "logic_check",
         "余额调节表对账单余额与 E1-3 银行明细同账号交叉校验", "E1-3 银行存款明细表"),
    ],
    # E1-7 库存现金（人民币）盘点表
    "E1-7": [
        ("盘点差异", "实盘数 − 应存数；应存数 = 报表日账面余额 + 累计收入 − 累计支出 + 收款凭证未入账 − 付款凭证未入账"
         " + 未填凭证收入 − 未填凭证支出", "计算",
         "倒轧到盘点日的应存数与实盘数比较（calcCountDiff）；差异≠0 盘盈/盘亏须说明原因", "E1-7 库存现金盘点表"),
    ],
    # E1-8 库存现金（外币）盘点表
    "E1-8": [
        ("盘点差异（原币）", "实盘数 − 应存数（倒轧口径同 E1-7）", "计算",
         "外币现金盘点差异（calcCountDiff）", "E1-8 外币现金盘点表"),
        ("折人民币", "盘点金额（原币） × 汇率", "计算",
         "外币盘点金额折算人民币（calcFxConvert）", "E1-8 外币现金盘点表"),
    ],
    # E1-9 银行存单盘点表
    "E1-9": [
        ("存单金额合计", "Σ 各存单金额", "计算",
         "银行存单盘点金额合计", "E1-9 银行存单盘点表"),
    ],
    # E1-10 银行账户核对表（清单完整性）
    "E1-10": [
        ("账户清单完整性核对", "E1-10 账户清单 ↔ E1-3 银行明细账号双向核对", "logic_check",
         "账户清单与银行明细双向差集核对，识别遗漏/多余账户", "E1-3 银行存款明细表"),
        ("疑似账外账户", "清单标记「账面无记录」的账户", "logic_check",
         "清单有而账面无（hasBookRecord=否）→ 完整性认定风险提示", "E1-10 银行账户核对表"),
    ],
    # E1-14 货币资金分析表
    "E1-14": [
        ("期末审定数（取数）", "取自 E1-1 各项审定合计（E1-adj-total-1001/1002/1012）", "取数",
         "分析表期末数跨 sheet 取自 E1-1 审定表科目合计", "E1-1 审定表"),
        ("变动额", "期末审定数 − 期初审定数", "计算",
         "本期货币资金较期初变动额（calcChange）", "E1-14 分析表"),
        ("变动率", "变动额 ÷ 期初审定数", "计算",
         "变动率（calcChangeRate 模板口径）；|变动率|>30% 须填写波动原因", "E1-14 分析表"),
        ("银行存款÷资产总额", "银行存款 ÷ 资产总额", "计算",
         "资产结构比率", "E1-14 分析表"),
        ("定期存款÷银行存款", "定期存款 ÷ 银行存款", "计算",
         "存款期限结构比率", "E1-14 分析表"),
        ("（定期存款+大额存单）÷银行存款", "（定期存款 + 大额存单）÷ 银行存款", "计算",
         "定期+大额存单占比", "E1-14 分析表"),
        ("受限货币资金÷货币资金", "受限货币资金 ÷ 货币资金", "计算",
         "受限资金占比", "E1-14 分析表"),
        ("存放财务公司款项÷货币资金", "存放财务公司款项 ÷ 货币资金", "计算",
         "关联财务公司资金占比", "E1-14 分析表"),
        ("货币资金÷贷款总额", "货币资金 ÷ 贷款总额", "计算",
         "「存贷双高」识别比率", "E1-14 分析表"),
        ("银行存款÷货币资金（集中度）", "银行存款 ÷ 货币资金", "计算",
         "银行存款集中度比率", "E1-14 分析表"),
    ],
    # E1-15 利息收入月度分析表
    "E1-15": [
        ("计算利息（按月）", "月均余额 × 年利率 ÷ 12", "计算",
         "各账户逐月测算利息", "E1-15 利息收入月度分析"),
        ("利息差异", "计算利息合计 − 账面利息合计", "logic_check",
         "测算利息与账面已记利息核对，差异须查明", "E1-15 利息收入月度分析"),
        ("利息结构变动额", "本期利息 − 上期利息", "计算",
         "按存款类型的利息结构同比变动", "E1-15 利息收入月度分析"),
    ],
    # E1-20 应计利息测算表
    "E1-20": [
        ("计息天数", "截止日 − 起息日", "计算",
         "应计利息计息天数（日期差）", "E1-20 应计利息测算"),
        ("应计利息（原币）", "原币金额 × 计息天数 × 日利率", "计算",
         "应计利息原币测算（calcAccruedInterest）", "E1-20 应计利息测算"),
        ("应计利息（人民币）", "应计利息（原币） × 汇率", "计算",
         "应计利息折算人民币（calcFxConvert）", "E1-20 应计利息测算"),
        ("应计利息分项汇总", "按财务公司/银行/其他/数字货币四类汇总应计利息", "取数",
         "分项汇总供 E1-1 审定表应计利息取数", "E1-20 应计利息测算"),
    ],
    # E1-21 银行存款截止测试
    "E1-21": [
        ("跨期判定", "凭证日期 > 资产负债表日 → 跨期", "logic_check",
         "银行存款收支截止测试跨期判定（determineCutoff），跨期行高亮", "E1-21 银行存款截止测试"),
    ],
    # E1-22 其他货币资金截止测试
    "E1-22": [
        ("跨期判定", "凭证日期 > 资产负债表日 → 跨期", "logic_check",
         "其他货币资金收支截止测试跨期判定（determineCutoff），跨期行高亮", "E1-22 其他货币资金截止测试"),
    ],
    # E1-23 收支检查情况表
    # 🔴 2026-12-13 守卫抓出：原三条（借 / 贷方检查比例、账证核对 suggestAbnormal）描述的是 useE1LargeCheck，
    #   但 E1-23 页面实际用通用表 useE1IpoSpecial（凭证级逐笔录入，「是否异常」手工勾选），页面上没有这些计算。
    "E1-23": [
        ("本页无独立数值计算", "凭证级收支明细逐笔录入（方向 / 所属科目 / 金额 / 单据核对 / 是否异常手工勾选）", "无计算",
         "样本由凭证抽样引擎抽取并回填；检查比例、异常判定都不在本页计算", "E1-23 收支检查表"),
    ],
}


#: E1-1 审定表跨 sheet 取数 + 表间计算公式（与 useE1Adjudication 跨 sheet 取数 / calcAudited / calcChange /
#: calcChangeRate 同源）。2026-12-16 从 ``e1_surfaced_rows`` 函数体提到模块级（内容不变），供公式元数据迁移对账读取。
E1_1_FORMULAS: list[tuple[str, str, str, str, str]] = [
    # 项目名称, 公式, 分类, 说明, 来源
    ("库存现金 · 期末未审数", "WP('E1-2','现金明细·期末未审合计')", "取数",
     "库存现金期末未审数跨 sheet 取自 E1-2 现金明细表合计", "E1-2 现金明细表"),
    ("银行存款（本金）· 期末未审数", "WP('E1-3','银行存款本金·期末未审合计')", "取数",
     "银行存款本金期末未审数跨 sheet 取自 E1-3 银行存款明细表", "E1-3 银行存款明细表"),
    ("其他货币资金（本金）· 期末未审数", "WP('E1-3','其他货币资金·期末未审合计')", "取数",
     "其他货币资金期末未审数跨 sheet 取自 E1-3 银行存款明细表其他组", "E1-3 银行存款明细表"),
    ("数字货币（本金）· 期末未审数", "WP('E1-4','数字货币·期末未审合计')", "取数",
     "数字货币期末未审数跨 sheet 取自 E1-4 数字货币明细表", "E1-4 数字货币明细表"),
    ("应计利息 · 期末未审数", "WP('E1-20','应计利息分项汇总(财务公司/银行/其他/数字货币)')", "取数",
     "应计利息按四类分项跨 sheet 取自 E1-20 应计利息测算", "E1-20 应计利息测算"),
    ("各项 · 期初/期末账项调整", "WP('E1-5','调整分录按项目归集')", "取数",
     "期初/期末账项调整跨 sheet 取自 E1-5 调整分录，按项目归集", "E1-5 调整分录"),
    ("期初审定数", "期初未审数 + 期初账项调整", "计算",
     "审定数 = 未审数 + 账项调整（自动计算，灰底列不可手工录入）", "表间计算"),
    ("期末审定数", "期末未审数 + 期末账项调整", "计算",
     "审定数 = 未审数 + 账项调整（自动计算，灰底列不可手工录入）", "表间计算"),
    ("变动额", "期末审定数 − 期初审定数", "计算",
     "本期审定数较期初变动额", "表间计算"),
    ("变动率", "变动额 ÷ 期初审定数", "计算",
     "变动率 = 变动额 / 期初审定数；超过 30% 须在原因分析列说明", "表间计算"),
    ("合计", "Σ（库存现金 + 银行存款本金 + 其他货币资金 + 数字货币 + 应计利息）", "计算",
     "货币资金审定合计（各项目审定数纵向汇总）", "表间计算"),
    ("差异数", "合计审定数 − 试算平衡表数", "logic_check",
     "审定合计与试算平衡表核对差异；差异≠0 须查明原因", "试算平衡表核对"),
]


async def e1_surfaced_rows(db: Any, wp: Any, year_of: Callable[[Any, UUID], Awaitable[int | None]]) -> list[dict]:
    """E1 底稿的只读公式条目；``year_of(db, project_id)`` 取项目审计年度（叶子取数用）。"""
    out: list[dict] = []
    # 1) TB 核对合计（科目集来自报表规则映射 BS-002，项目级可覆盖）→ 归属审定表 E1-1
    try:
        from app.services.report_account_mapping import (
            resolve_report_line_account_codes,
        )
        codes = await resolve_report_line_account_codes(
            db, wp.project_id, "BS-002", fallback=["1001", "1002", "1012"]
        )
    except Exception:  # noqa: BLE001
        codes = ["1001", "1002", "1012"]
    check = " + ".join(f"TB('{c}','期末余额')" for c in codes)
    out.append({
        "id": "E1-surfaced-tb-check", "readonly": True,
        "sheet_codes": ["E1-1"],
        "row_code": "E1-1", "row_name": "货币资金 审定合计 ↔ 试算平衡表核对",
        "formula": check, "formula_category": "logic_check",
        "formula_description": "审定合计与试算平衡表（货币资金）核对；科目集来自报表规则映射 BS-002（项目级可覆盖）",
        "formula_source": "报表规则映射(report_config BS-002)",
    })
    # 1b) E1-1 审定表跨 sheet 取数 + 表间计算公式（只读，文档化审定表编制逻辑，归属 E1-1）
    for i, (name, formula, cat, desc, src) in enumerate(E1_1_FORMULAS):
        out.append({
            "id": f"E1-surfaced-adj-{i}", "readonly": True,
            "sheet_codes": ["E1-1"],
            "row_code": "E1-1", "row_name": name,
            "formula": formula, "formula_category": cat,
            "formula_description": desc, "formula_source": src,
        })
    # 1c) E1-1 之外各 sheet 的取数/计算/逻辑审核公式（对齐 E1-1 标准，逐 sheet 归属 sheet_codes）
    for sheet_code, entries in E1_SHEET_FORMULAS.items():
        for i, (name, formula, cat, desc, src) in enumerate(entries):
            out.append({
                "id": f"E1-surfaced-{sheet_code}-{i}", "readonly": True,
                "sheet_codes": [sheet_code],
                "row_code": sheet_code, "row_name": name,
                "formula": formula, "formula_category": cat,
                "formula_description": desc, "formula_source": src,
            })
    # 2) 按项目实际情况动态带入四表库**叶子**取数公式（1001/1002/1012 各叶子科目，
    #    与 E1 明细/审定表 render 同源 _build_four_table_extraction，过滤全零空账户）。
    #    **按 sheet 归属**（与底稿四表来源面板 ftSources 同口径）：
    #      cash(1001) → E1-2 现金明细；bank(1002) → E1-3 明细 + E1-10 账户核对；
    #      other(1012) → E1-3 明细 → 前端按选中 sheet 过滤，避免每个 sheet 显示同一份全量。
    _GROUP_SHEETS = {
        "cash": ["E1-2"],
        "bank": ["E1-3", "E1-10"],
        "other": ["E1-3"],
    }
    try:
        import types as _types
        # 🔴 原先 import 的 `_build_four_table_prefill` 早已改名为 `_build_four_table_extraction`（返回值改成
        #   `{four_table_prefill, …}` 包一层），这里一直 ImportError 被下面的 except 吞掉 ⇒ 叶子取数条目从未出现
        #   （test_lazy_import_resolvability 的已知未解析基线里登记着这一条）。改调现名并取 four_table_prefill。
        from app.routers.wp_render_strategies._e1_monetary_fund import _build_four_table_extraction
        year = await year_of(db, wp.project_id)
        if year:
            # 同 e1_detail_seed._Ctx：取数只用 db / project_id / wp_id / year 四个属性
            _ctx = _types.SimpleNamespace(db=db, project_id=wp.project_id, wp_id=wp.id, year=int(year))
            async with db.begin_nested():  # 取数查询失败只回滚保存点，不让本次 GET 的会话进入 aborted
                extraction = await _build_four_table_extraction(_ctx, int(year))
            prefill = extraction.get("four_table_prefill") or {}
            for gkey, glabel in (("cash", "库存现金"), ("bank", "银行存款"), ("other", "其他货币资金")):
                for r in prefill.get(gkey, []) or []:
                    code = r.get("code") or ""
                    out.append({
                        "id": f"E1-surfaced-leaf-{code}", "readonly": True,
                        "sheet_codes": _GROUP_SHEETS.get(gkey, []),
                        "row_code": code, "row_name": f"{glabel} · {r.get('name', '')}".strip(" ·"),
                        "formula": r.get("formula") or f"TB('{code}','期末余额')",
                        "formula_category": "取数",
                        "formula_description": f"四表库叶子取数（{r.get('source', code)}），供货币资金明细/审定表取数",
                        "formula_source": "四表库(tb_balance 叶子)",
                    })
    except Exception as e:  # noqa: BLE001 — 叶子提取失败仍返回 TB 核对（不阻断）
        logger.warning("E1 surfaced 叶子提取失败 wp=%s: %s", wp.id, e)
    return out
