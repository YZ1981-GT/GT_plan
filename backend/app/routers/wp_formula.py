"""自定义底稿公式绑定 API（custom-workpaper-formula-binding 组①任务 2）。

- GET    /api/workpapers/{wp_id}/formulas
- PUT    /api/workpapers/{wp_id}/formulas
- DELETE /api/workpapers/{wp_id}/formulas/{formula_id}
"""

from __future__ import annotations

import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
import sqlalchemy as sa

from app.core.config import settings
from app.core.database import get_db
from app.deps import assert_project_permission, get_current_user
from app.models.core import Project, User
from app.models.workpaper_models import WorkingPaper, WpFormula, WpIndex
from app.services.d_cycle_extraction.anchor_registry import is_known_anchor
from app.services.d_cycle_extraction.presets import (
    SOURCE_DISABLED,
    resolve_effective as resolve_effective_extraction,
    tier_a_semantic,
    tier_b_provenance,
)
from app.services.formula_push.tier_a_ownership import apply_push_ownership, push_owned_rule_id
from app.services.formula_settings import wp_changes
from app.services.formula_management import wp_surfaced_presets as surfaced_presets
from app.services.formula_management.sheet_identity_filter import (
    filter_items_by_sheet_uid,
)
from app.services.formula_management.function_support_matrix import (
    FUNCTIONS as _MATRIX_FUNCTIONS,
    Executor,
    is_supported as _is_function_supported,
    support_issues,
)
from app.services.wp_formula_eval_service import (
    evaluate_wp_formula_expression,
    find_unsupported_formula_functions,
    unsupported_formula_function_issues,
)
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS as _CYCLE_SHEET_FORMULAS
from app.routers.wp_surfaced_d import D0_CONFIRMATION_EXEMPTION
from app.routers.wp_surfaced_d0 import d0_confirmation_surfaced_rows as _d0_confirmation_surfaced_rows
from app.services.wp_formula_service import (
    FormulaVersionConflict,
    FormulaVersionRequired,
    wp_formula_service,
)
from app.services.wp_parsed_data_service import (
    format_cell_display_value,
    write_cell_to_parsed_data,
)

logger = logging.getLogger(__name__)


# ─── E1 货币资金 各 sheet 取数/计算/逻辑审核公式目录（只读 surfacing）──────────────
# 与 useE1FormulaEngine（共享纯函数公式引擎）+ 各 sheet composable 同源，不臆造。
# 让公式管理中心底稿节点对 E1-1 之外的每张 sheet 也能体现其取数逻辑（对齐 E1-1 标准）。
# 格式：sheet_code -> [(项目名称, 公式, 分类, 说明, 来源), ...]
# 分类：取数 / 计算 / logic_check(逻辑审核) / 只读溯源
_E1_SHEET_FORMULAS: dict[str, list[tuple[str, str, str, str, str]]] = {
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


router = APIRouter(
    prefix="/api/workpapers/{wp_id}",
    tags=["wp-formula"],
)

# ── 批量保存行数限额（Task 5.4 / design §8 错误处理）────────────────────────
# 单次批量请求体最多承接的公式行数。超限 → 422 拒绝（避免无界请求撑爆单事务 /
# 产生超大审计批次）。取一个对真实底稿公式编辑足够宽松、又能挡住异常巨量请求的上限。
_BATCH_MAX_ROWS = 200


from app.routers.wp_formula_audit import write_wp_formula_audit as _write_wp_formula_audit


def _unsupported_function_detail(expression: str | None) -> tuple[list[str], list[dict]]:
    """保存前的函数门：``(不支持的函数名, 逐项原因)``；矩阵外的函数（序时账 / TB_AUX）一并给原因。"""
    matrix_issues = support_issues(expression, Executor.WP_EVALUATOR)
    names = list(dict.fromkeys(
        [issue["function"] for issue in matrix_issues]
        + find_unsupported_formula_functions(expression)
    ))
    reasons = {issue["function"]: issue["reason"] for issue in unsupported_formula_function_issues(expression)}
    seen = {issue["function"] for issue in matrix_issues}
    issues = matrix_issues + [
        {"function": name, "executor": Executor.WP_EVALUATOR.value,
         "reason": reasons.get(name, "此执行器不支持该函数")}
        for name in names if name not in seen
    ]
    return names, issues


def _wp_supported_functions_text() -> str:
    return "/".join(fn for fn in _MATRIX_FUNCTIONS if _is_function_supported(fn, Executor.WP_EVALUATOR))


class FormulaSaveRequest(BaseModel):
    sheet_name: str = Field(..., description="Sheet 名称")
    target_cell: str = Field(..., description="写入目标单元格，如 B5")
    expression: str = Field(..., description="公式表达式")
    year: int = Field(..., description="校验悬空引用所需年度")
    template_type: str | None = Field(
        None, description="引用校验口径 soe / listed；不传按底稿所属项目的口径（projects.template_type）"
    )
    category: str | None = None
    description: str | None = None
    # ── formula-management-library 三类型（Req 14.5）──
    formula_type: str = Field(
        "auto_calc",
        description="公式类型 auto_calc / logic_check / reasonability",
    )
    refs: list | None = Field(
        None, description="规范化引用列表（addr_id / formula_ref）"
    )
    issue_description: str | None = Field(
        None, description="logic_check 不通过时的问题描述"
    )
    hint_text: str | None = Field(
        None, description="reasonability 触发时的提示文案"
    )
    formula_source: str = Field(
        "custom", description="公式来源 preset / custom / reference"
    )
    reference_formula_id: UUID | None = Field(
        None, description="reference 来源对应的源公式 ID"
    )
    source_scope: dict | None = Field(
        None,
        description=(
            "结构化来源范围：project_id/year/node_key/include_descendants/domains"
        ),
    )
    binding: dict | None = Field(
        None,
        description="可审阅的公式来源绑定模板与参数",
    )
    # Task 1.4 / ADR-FMC-02 纵深防御：行 kind。前端按 kind 分派后，wp 行保存会带 kind='wp'
    # （或省略 = 按 wp 处理）。surfaced/extraction 只读投影**不应**走本端点，若误带非 wp
    # kind 由 save_formula 拒收（见该端点）。
    kind: str | None = Field(
        None,
        description="行 kind（wp/surfaced/extraction/report）；本端点仅接受 wp 或省略",
    )
    # 数据库原子 CAS：更新既有行时必填；新建行可省略。缺失 → 428，不一致 → 409。
    expected_version: int | None = Field(
        None,
        description="更新既有公式时必填的 definition_version；缺失返 428，不一致返 409",
    )


class FormulaItemResponse(BaseModel):
    id: str
    project_id: str
    wp_id: str
    sheet_name: str
    target_cell: str
    # 结构化稳定键（V163 列，可空）：右栏结构化精确等值归属（Task 1.2 / ADR-FMC-01）。
    stable_sheet_key: str | None = None
    row_key: str | None = None
    field_key: str | None = None
    expression: str
    category: str | None = None
    description: str | None = None
    created_by: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    formula_type: str = "auto_calc"
    lifecycle_state: str = "saved"
    definition_version: int = 1
    formula_source: str = "custom"
    reference_formula_id: str | None = None
    refs: list | dict = Field(default_factory=list)
    issue_description: str | None = None
    hint_text: str | None = None
    source_scope: dict | None = None
    binding: dict | None = None


def _formula_to_dict(f: WpFormula) -> dict:
    return {
        "id": str(f.id),
        "project_id": str(f.project_id),
        "wp_id": str(f.wp_id),
        "sheet_name": f.sheet_name,
        "target_cell": f.target_cell,
        # 结构化稳定键（V163 列）：供前端右栏按结构化精确等值归属当前 sheet
        # （Task 1.2 / ADR-FMC-01，禁 includes 子串串页）。可空（历史未回填行由 Task 1.3 回填）。
        "stable_sheet_key": f.stable_sheet_key,
        "row_key": f.row_key,
        "field_key": f.field_key,
        "expression": f.expression,
        "category": f.category,
        "description": f.description,
        "formula_type": f.formula_type,
        # spec: formula-management-runtime-closure Task 11（Requirements 2.2, 6.6 /
        # Property 16）—— `lifecycle_state` 与 `definition_version` 实测**零消费**
        # （前端命中均为 0），根因是它们压根不在响应体里。补进下发键集后，
        # 前端 `GtFormulaEditDialog` 才可能展示「草稿 / 生效 / 已归档」。
        "lifecycle_state": f.lifecycle_state,
        "definition_version": f.definition_version,
        "formula_source": f.formula_source,
        "reference_formula_id": (
            str(f.reference_formula_id) if f.reference_formula_id else None
        ),
        "refs": f.refs,
        "issue_description": f.issue_description,
        "hint_text": f.hint_text,
        "source_scope": getattr(f, "source_scope", None),
        "binding": getattr(f, "binding", None),
        "last_computed_at": (
            f.last_computed_at.isoformat() if f.last_computed_at else None
        ),
        "created_by": str(f.created_by) if f.created_by else None,
        "created_at": f.created_at.isoformat() if f.created_at else None,
        "updated_at": f.updated_at.isoformat() if f.updated_at else None,
    }


def _formula_issue_error_code(issues: list[dict]) -> str:
    """把 service 校验 issue 映射为稳定的 API 错误码。

    ``FORMULA_REF_NOT_FOUND`` 只表示 ACNR/引用解析确实找不到目标；其余
    source_scope、binding、公式状态和 ownership 错误不能伪装成悬空引用，
    否则前端无法给出正确的修复提示。
    """
    statuses = {
        str(issue.get("status") or issue.get("reason") or "").strip()
        for issue in issues
        if isinstance(issue, dict)
    }
    if statuses and statuses <= {"not_found", "missing", "ref_not_found"}:
        return "FORMULA_REF_NOT_FOUND"
    if any(status.startswith("source_scope_") for status in statuses) or "invalid_source_scope" in statuses:
        return "FORMULA_SOURCE_SCOPE_INVALID"
    if "invalid_binding" in statuses:
        return "FORMULA_BINDING_INVALID"
    if "invalid_formula_type" in statuses:
        return "FORMULA_TYPE_INVALID"
    if "invalid_formula_source" in statuses:
        return "FORMULA_SOURCE_INVALID"
    if "reference_dangling" in statuses:
        return "FORMULA_REFERENCE_DANGLING"
    if "formula_damaged" in statuses:
        return "FORMULA_DAMAGED"
    if "formula_blocked" in statuses:
        return "FORMULA_BLOCKED"
    if any(status in {"ownership_denied", "project_id_required"} for status in statuses):
        return "FORMULA_OWNERSHIP_DENIED"
    return "FORMULA_SAVE_REJECTED"


async def _load_wp(db: AsyncSession, wp_id: UUID) -> WorkingPaper:
    wp = (
        await db.execute(
            sa.select(WorkingPaper).where(
                WorkingPaper.id == wp_id,
                WorkingPaper.is_deleted == False,  # noqa: E712
            )
        )
    ).scalar_one_or_none()
    if wp is None:
        raise HTTPException(status_code=404, detail="底稿不存在")
    return wp


async def _resolve_ref_template_type(
    db: AsyncSession, project_id: UUID, requested: str | None
) -> str:
    """公式引用校验的附注 / 报表口径（soe / listed）。

    请求显式给了就用（归一）；没给取底稿所属项目的 ``projects.template_type`` —— 与附注渲染、底稿用户公式
    （``wp_user_formulas``）同一权威。🔴 原先缺省恒为 ``soe``、自定义底稿编辑器又写死 ``soe`` ⇒ 上市项目
    按国企附注校验引用（spec formula-fetch-and-wp-generation-defect-closure R6）。
    """
    from app.services.note_section_catalog import normalize_template_type

    if requested and requested.strip():
        return normalize_template_type(requested)
    project_type = (
        await db.execute(sa.select(Project.template_type).where(Project.id == project_id))
    ).scalar_one_or_none()
    return normalize_template_type(project_type)


async def _authorize_wp_project(
    db: AsyncSession,
    wp: WorkingPaper,
    current_user: User,
    *,
    min_permission: str,
    body_project_id: UUID | None = None,
) -> None:
    """对象型端点项目鉴权（Task 5.2 / ADR-FMC-06）。

    路径只有 ``{wp_id}``、无项目维度。先经 ``wp.project_id`` **最小反查**出对象所属项目，
    再对**反查出的 project_id** 做 ``assert_project_permission``（直调版，教训㉕①：禁
    直接 override ``require_project_access`` 工厂——它从路径/查询取 project_id，对本类
    对象型端点取不到，且每次返回新函数对象使 override 静默失效）。

    body/query 的 ``project_id`` 若给定且与反查出的 project 不一致 → 403（防「拿 B 的
    wp_id 配 A 的 project_id 蒙混」或反之）。一致性校验先于权限判定，避免泄露「该 wp
    属于哪个项目」给无权者；但两者都 403，攻击者不能据状态码区分。
    """
    if body_project_id is not None and body_project_id != wp.project_id:
        raise HTTPException(status_code=403, detail="权限不足")
    await assert_project_permission(
        db, current_user, wp.project_id, min_permission
    )


# D-cycle 底稿编码识别（D1–D7）；捕获基础码用于预设/锚点/溯源查询。
# wp_code 可能是整册码 "D6" 或 sheet 级 "D6-1" → 统一归到基础码 "D6"。
_D_CYCLE_RE = re.compile(r"^(D[1-7])(?:-|$)")


async def _resolve_wp_code(db: AsyncSession, wp: WorkingPaper) -> str | None:
    """经 wp.wp_index_id 解析底稿编码（与 save 路径同款）。"""
    if not wp.wp_index_id:
        return None
    return (
        await db.execute(
            sa.select(WpIndex.wp_code).where(WpIndex.id == wp.wp_index_id)
        )
    ).scalar_one_or_none()


async def _resolve_project_year(
    db: AsyncSession, project_id: UUID
) -> int | None:
    """解析项目审计年度（`projects.audit_year` 物化列，与 render 策略同源，不臆造）。

    d-cycle-tier-a-writeback-detail-seed Task 3.1：GET Tier A 求值需 year，而
    `_build_extraction_block(db, wp)` 无 year 参。从 `projects.audit_year`（render 策略
    `_d6_contract_assets` 等唯一年度来源）解析；拿不到（列空/查询失败）→ None → 该底稿
    全部 Tier A value=None（fail-open，不阻断 GET / R2.3）。
    """
    try:
        year = (
            await db.execute(
                sa.select(Project.audit_year).where(Project.id == project_id)
            )
        ).scalar_one_or_none()
    except Exception as e:  # noqa: BLE001 — 年度拿不到即 fail-open，不阻断 GET
        logger.warning(
            "resolve project audit_year failed project_id=%s: %s", project_id, e
        )
        return None
    return int(year) if year is not None else None


async def _evaluate_tier_a_value(
    db: AsyncSession,
    project_id: UUID,
    year: int | None,
    binding: dict,
) -> object | None:
    """求值单条 Tier A binding 的 `value`（fail-open，单条失败返回 None）.

    d-cycle-tier-a-writeback-detail-seed Task 3.1（Requirements 2.1/2.3 / Property 4/5）：
      - year 缺失 / disabled 绑定（用户禁用，表达式空）/ 表达式空 → None（不求值，避免误导 0）。
      - 求值经 `evaluate_wp_formula_expression`（内部走 `get_active_filter`，与 Tier B 预填/
        保存同数据集版本口径 / Property 4）。
      - 求值抛异常 或 有 eval_errors（如悬空引用）→ None（不静默落错误/0，对齐 R1.4 语义）；
        单条 fail-open 不阻断其它条目或整个 GET（R2.3）。
    """
    if year is None:
        return None
    if binding.get("source") == SOURCE_DISABLED:
        return None
    expression = (binding.get("expression") or "").strip()
    if not expression:
        return None
    try:
        result, errs = await evaluate_wp_formula_expression(
            db,
            project_id=project_id,
            year=year,
            expression=expression,
        )
    except Exception as e:  # noqa: BLE001 — 单条 fail-open，不阻断其它条目/整个 GET
        logger.warning(
            "Tier A GET 求值失败 anchor=%s: %s", binding.get("anchor"), e
        )
        return None
    if errs:
        # 有 eval_errors（悬空引用等）→ 该条 value=None（不返回错误/0，R2.3 对齐 R1.4）。
        return None
    return format_cell_display_value(result)


async def _build_extraction_block(
    db: AsyncSession, wp: WorkingPaper
) -> dict | None:
    """构建 D-cycle 四表库提取分层块（Tier A 可编 + Tier B 只读溯源）.

    spec: d-cycle-four-table-extraction-formulas Task 3.3
      (Requirements 5.2, 5.3, 3.1, 3.2 / Property 5, 8, 11)

    - 灰度开关关闭（默认）→ 返回 None（GET 表现同当前，无 extraction 字段 / R7.1）。
    - 非 D 循环底稿（wp_code 非 D1–D7）→ 返回 None（GET 表现同当前）。
    - D 循环 + 开关开 → 返回 `{wp_code, enabled, note, tierA, tierB}`：
        * tierA = `resolve_effective`（预设 ∪ 用户 wp_formula，读时收敛 source=
          preset/custom/disabled，未知锚点丢弃 / Property 5, 8）；每条**求值填 `value`**
          （d-cycle-tier-a-writeback-detail-seed Task 3.1 / R2）。
        * tierB = `tier_b_provenance`（只读溯源，描述四表库 prefill 填什么，只登记确实
          接入 Tier B 的循环，当前仅 D6 / R7.4）；`value` 仍为 None（不重求值，seed 由
          render 的 adjudication_prefill 提供，行为不变 / R2.5）。
    - **Tier A 逐条求值填 value**（d-cycle-tier-a-writeback-detail-seed Task 3.1 / R2）：
      经 `evaluate_wp_formula_expression`（get_active_filter 同 Tier B/保存口径）；条目有界
      （≤2/循环）逐条求值，单条失败/有 eval_errors → 该条 value=None（fail-open，不阻断其它
      条目或整个 GET / R2.3）；year 从 `projects.audit_year` 解析，拿不到 → 全部 value=None。
    """
    if not settings.D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED:
        return None
    wp_code = await _resolve_wp_code(db, wp)
    if not wp_code:
        return None
    m = _D_CYCLE_RE.match(wp_code)
    if not m:
        return None
    base = m.group(1)

    tier_a = await apply_push_ownership(
        db, wp.project_id, base, await resolve_effective_extraction(db, wp.id, base, wp.project_id))
    # d-cycle-tier-a-writeback-detail-seed Task 3.1（R2 / Property 4/5）：GET 对每条 Tier A
    # binding 求值填 value（get_active_filter 同口径，单条 fail-open）。year 从 projects.audit_year
    # 解析（拿不到 → 全部 value=None）。P1-4：附取数语义标注（Tier A = trial_balance 审定核对
    # 标量，与 Tier B tb_balance 未审 seed 口径消歧）。
    year = await _resolve_project_year(db, wp.project_id)
    for b in tier_a:
        b["semantic"] = tier_a_semantic(b.get("expression"))
        b["value"] = await _evaluate_tier_a_value(db, wp.project_id, year, b)
    tier_b = tier_b_provenance(base)

    return {
        "wp_code": base,
        "enabled": True,
        "note": (
            "Tier A 试算平衡表数核对公式（由公式推送规则写入，只读，在「公式推送」页改写；"
            "已逐条求值填当前值）+ Tier B 四表库未审/明细预填只读溯源"
            "（tb_balance/tb_aux_balance/序时账，value 由 render adjudication_prefill 提供）。"
        ),
        "tierA": tier_a,
        "tierB": tier_b,
    }


async def _build_surfaced_formulas(db: AsyncSession, wp: WorkingPaper) -> list[dict]:
    """专属组件（数据存 checklist_responses、无 wp_formula 网格记录）的取数公式 surfacing。

    这些底稿的取数公式内嵌在 render 策略 / 底稿内四表面板，不落 wp_formula → 公式管理中心
    对底稿节点为空。此处按 wp_code 组装**只读**取数公式条目，让公式管理中心体现该底稿取数逻辑。

    E1 试点（货币资金）：
    - 审定合计 ↔ 试算平衡表核对公式（科目来自报表规则映射 report_config BS-002，项目级可覆盖）；
    - 各源科目期末余额取数 `TB('code','期末余额')`（四表库，供明细/审定表取数）。

    返回 [] 表示该底稿无 surfacing（GET 表现同当前，零回归）。
    """
    wp_code = await _resolve_wp_code(db, wp)
    if not wp_code:
        return []
    base = re.sub(r"-\d+[A-Z]?$", "", wp_code)  # E1-1 / E1A → E1
    out: list[dict] = []
    if base in surfaced_presets.I_CYCLE_BASES:  # I 类当前页预设（只读）；静态公式目录照常在下面给出
        out.extend(surfaced_presets.i_cycle_preset_rows(base, _unsupported_function_detail))
    if wp_code in D0_CONFIRMATION_EXEMPTION:
        # D0 函证域：数据存 html_data，不进 checklist 链路（见 D0_CONFIRMATION_EXEMPTION）；
        # 自有计算在函证组件内，surface 只读条目让公式管理中心可见
        return out + _d0_confirmation_surfaced_rows(wp_code)
    from app.services.formula_hub.formula_instance import META_SUBJECTS, surfaced_for_wp
    if base in META_SUBJECTS:  # 读元数据生成物的科目：开关开 = 底稿实例清单，关 = 元数据原样
        return out + await surfaced_for_wp(db, wp, base)
    if base == "E1":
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
        #     与 useE1Adjudication 跨sheet取数/calcAudited/calcChange/calcChangeRate 同源。
        _E1_1_FORMULAS = [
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
        for i, (name, formula, cat, desc, src) in enumerate(_E1_1_FORMULAS):
            out.append({
                "id": f"E1-surfaced-adj-{i}", "readonly": True,
                "sheet_codes": ["E1-1"],
                "row_code": "E1-1", "row_name": name,
                "formula": formula, "formula_category": cat,
                "formula_description": desc, "formula_source": src,
            })
        # 1c) E1-1 之外各 sheet 的取数/计算/逻辑审核公式（对齐 E1-1 标准，逐 sheet 归属 sheet_codes）
        for sheet_code, entries in _E1_SHEET_FORMULAS.items():
            for i, (name, formula, cat, desc, src) in enumerate(entries):
                out.append({
                    "id": f"E1-surfaced-{sheet_code}-{i}", "readonly": True,
                    "sheet_codes": [sheet_code],
                    "row_code": sheet_code, "row_name": name,
                    "formula": formula, "formula_category": cat,
                    "formula_description": desc, "formula_source": src,
                })
        # 2) 按项目实际情况动态带入四表库**叶子**取数公式（1001/1002/1012 各叶子科目，
        #    与 E1 明细/审定表 render 同源 _build_four_table_prefill，过滤全零空账户）。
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
            from app.routers.wp_render_strategies._e1_monetary_fund import (
                _build_four_table_prefill,
            )
            year = await _resolve_project_year(db, wp.project_id)
            if year:
                _ctx = _types.SimpleNamespace(db=db, project_id=wp.project_id)
                prefill = await _build_four_table_prefill(_ctx, int(year))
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
    else:
        # 其他循环（D/F/G/H…）：静态公式目录，与各循环 FormulaEngine/Adjudication/CrossSheet 同源（不臆造）。
        # F2 灰度开时：F2-1 显式取数条目由 surface.py 动态产出（预设 ∪ 用户覆盖），替换静态目录 F2-1 条目（其余 sheet 仍静态）。
        if base == "F2" and settings.F2_FOUR_TABLE_EXTRACTION_ENABLED:
            from app.services.f2_extraction.surface import build_f2_surfaced_formulas
            out.extend(await build_f2_surfaced_formulas(db, wp))
            # 静态目录中排除 F2-1（已由动态条目替代），其余 sheet 保持原静态
            catalog = {sc: entries for sc, entries in (_CYCLE_SHEET_FORMULAS.get(base) or {}).items() if sc != "F2-1"}
        else:
            catalog = _CYCLE_SHEET_FORMULAS.get(base)
        if catalog:
            for sheet_code, entries in catalog.items():
                # 非编码 sheet_code（如「附注上市」/「附注国企」，ACNR catalog 无独立可点节点，
                # note sheet 在 ACNR 里是编码节点如 D2-6~D2-13）→ 归到审定表 X-1（真实节点）。
                # 语义合理：附注披露金额取自审定表审定数，放审定表节点作下游取数溯源，
                # 避免挂不存在的节点导致前端按 sheet_codes 过滤后永不显示。
                is_coded = bool(re.match(r"^[A-Za-z]+\d+(-\d+)?$", sheet_code))
                target_sheet = sheet_code if is_coded else f"{base}-1"
                # 目录编码可能只是 ACNR 别名（I1 审定表 ACNR 编码 I1、别名 I1-1）⇒ 补 ACNR 编码，否则选中该页看不到
                sheet_codes = surfaced_presets.with_acnr_sheet_code(base, target_sheet)
                for i, (name, formula, cat, desc, src) in enumerate(entries):
                    out.append({
                        "id": f"{base}-surfaced-{sheet_code}-{i}", "readonly": True,
                        "sheet_codes": list(sheet_codes),
                        "row_code": target_sheet, "row_name": name,
                        "formula": formula, "formula_category": cat,
                        "formula_description": desc, "formula_source": src,
                    })
    return out


@router.get("/formulas")
async def list_formulas(
    wp_id: UUID,
    project_id: UUID | None = Query(
        None,
        description=(
            "当前页 location identity · 项目维度（可选）。Task 3.1 / §5 步骤 3：右栏"
            "每行带同一 location identity（projectId/wpId/sheetUid）。"
        ),
    ),
    sheet_uid: str | None = Query(
        None,
        description=(
            "当前页 location identity · sheet 维度（可选）。给定时服务端按 stable_sheet_key"
            "维度**精确等值 + fail-closed** 过滤 items，只返精确当前 sheet 的行"
            "（Task 3.1 / ADR-FMC-01，门禁断言⑤a）；省略 = 整册视图（向后兼容）。"
        ),
    ),
    sheet_name: str | None = Query(None, description="调用页页签名（可选）：解析到独立节点时回 own_node_current"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """列出该底稿的全部自定义公式（含 D-cycle 四表库提取分层，灰度开关 + 仅 D1–D7）。

    d-cycle-four-table-extraction-formulas Task 3.3：
    - 原始 `items`（用户已落库 wp_formula 行）保持向后兼容，不改形状。
    - 额外 `extraction`（仅 D 循环 + 灰度开关开启时出现）= `{tierA, tierB}`，供公式管理
      面板（Task 4.x）分层展示；OFF / 非 D 循环时无此字段，GET 表现同当前（零回归）。

    Task 3.1（§5 步骤 3 · ADR-FMC-01）服务端精确过滤
    ================================================
    右栏当前页视图按 `project_id & wp_id & sheet_uid` 三键**服务端精确过滤**，与 Task 1.2
    的前端结构化等值配套（服务端口径）：
      - `wp_id`（路径）：权威 wp 归属维度，由 `list_by_wp(project_id=wp.project_id)` 过滤。
      - `sheet_uid`（可选 query）：给定时按 `stable_sheet_key` 维度精确等值 + fail-closed
        过滤 `items`（复用 `stable_key` 单一真源归一，禁 includes 子串串页），只返精确当前
        sheet 的行；省略时不过滤（整册视图，向后兼容）。
      - `project_id`（可选 query）：location identity 项目维度，随响应回显使左右栏每行带同一
        identity。**本任务不做鉴权加固**（跨项目 403 是 Phase 5 Task 5.2 的事）；此处仅在
        与 wp 实际项目**不一致**时记一条审计日志（不改变过滤结果，不 403）。
    """
    wp = await _load_wp(db, wp_id)
    # ── Task 5.2 / ADR-FMC-06：对象型端点项目鉴权 ──
    # 经 wp.project_id 反查项目后做 readonly 项目级校验；query project_id 若与反查出的
    # 项目不一致则 403（location identity 一致性，兼作「拿 B 的 wp_id 配 A 的 project_id」
    # 的防绕过）。此前此处仅记日志不拦截（Task 3.1 遗留），现由 Phase 5 正式加固。
    await _authorize_wp_project(
        db, wp, user, min_permission="readonly", body_project_id=project_id
    )
    # 传 project_id 使 ownership 校验通过并真正列出该底稿公式（此前缺 project_id 恒空）。
    formulas = await wp_formula_service.list_by_wp(db, wp_id, project_id=wp.project_id)
    # ── 任务 26：预览值改调 typed_eval.evaluate_single（需求 1.5 四方一致）──
    wp_code = await _resolve_wp_code(db, wp)
    year = await _resolve_project_year(db, wp.project_id)
    preview_map: dict[str, dict] = {}
    if formulas:
        from app.services.formula_runtime.typed_eval import evaluate_single
        for f in formulas:
            f._wp_code = wp_code or ""  # type: ignore[attr-defined]  # evaluate_single 读 _wp_code
            try:
                outcome = await evaluate_single(db, f, project_id=wp.project_id, year=year)
                preview_map[str(f.id)] = {"preview_value": str(outcome.value) if outcome.value is not None else None,
                                          "preview_state": outcome.state}
            except Exception as preview_err:  # noqa: BLE001 — 单条预览失败不阻断列表
                logger.debug("formula preview failed id=%s: %s", f.id, preview_err)
                preview_map[str(f.id)] = {"preview_value": None, "preview_state": "error"}
    items = [_formula_to_dict(f) for f in formulas]
    for item in items:
        pv = preview_map.get(item["id"])
        if pv:
            item.update(pv)
    # ── Task 3.1：服务端按 sheet_uid 精确过滤（stable_sheet_key 维度，fail-closed）──
    #    省略 sheet_uid = 整册视图（返回全部，向后兼容）；给定则只返精确当前 sheet 的行。
    items = filter_items_by_sheet_uid(items, sheet_uid)
    resp: dict = {
        "wp_id": str(wp_id),
        # location identity（右栏每行同一 identity 的来源，§5 步骤 3）：回显请求三键。
        "project_id": str(wp.project_id),
        "sheet_uid": sheet_uid,
        "count": len(items),
        "items": items,
    }
    extraction = await _build_extraction_block(db, wp)
    if extraction is not None:
        resp["extraction"] = extraction
    # 专属组件取数公式 surfacing（E1 试点）：让公式管理中心底稿节点能体现取数逻辑（只读）。
    surfaced = await _build_surfaced_formulas(db, wp)
    if surfaced:
        resp["surfaced"] = surfaced
    resp.update(surfaced_presets.own_nodes_block(wp_code, sheet_name, surfaced))  # 左树独立节点声明
    return resp


# surfaced 伪 id（E1-surfaced-* / {base}-surfaced-*）与 Tier B 溯源 id（tierB-*）的标记正则，
# 用于 save_formula 纵深防御：这些只读投影永不应写入 wp_formula（Task 1.4 / ADR-FMC-02）。
_READONLY_PROJECTION_MARKER_RE = re.compile(r"-surfaced-|^tierB-|^tierB$")


def _reject_non_wp_kind(body: FormulaSaveRequest) -> None:
    """纵深防御：本端点仅承接 wp kind，拒收 surfaced/extraction/report 与只读投影伪标记。

    - `kind` 省略或 == 'wp' → 放行（前端按 kind 分派后，wp 行会带 'wp' 或省略）。
    - `kind` ∈ {surfaced, extraction, report} 或其它非 wp 值 → 403。
    - target_cell / sheet_name 带只读投影伪标记（`-surfaced-` / `tierB-`）→ 403
      （即便没带 kind，也兜住「把 surfaced 伪 id 当 target_cell 发过来」的绕过）。
    """
    kind = (body.kind or "").strip().lower()
    if kind and kind != "wp":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "FORMULA_NON_WP_KIND_REJECTED",
                "kind": body.kind,
                "message": (
                    "底稿公式端点仅接受工作底稿正式公式（wp）；"
                    "surfaced/extraction 为只读投影，report 请走报表配置端点。"
                ),
            },
        )
    for field in (body.target_cell, body.sheet_name):
        if field and _READONLY_PROJECTION_MARKER_RE.search(str(field)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "FORMULA_READONLY_PROJECTION_REJECTED",
                    "message": (
                        "surfaced/Tier B 为只读投影，不可写入底稿公式。"
                    ),
                },
            )


@router.put("/formulas")
async def save_formula(
    wp_id: UUID,
    body: FormulaSaveRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """保存（upsert）一条底稿公式；悬空引用返回 422。

    可编辑公式支持函数支持矩阵 ``wp_evaluator`` 列的全部函数（TB/SUM_TB/ROW/SUM_ROW/REPORT/NOTE/WP/
    PREV/AUX/ADJ，spec formula-governance-coverage-closure R6；此前 d-cycle 决策3 只开放 TB/SUM_TB/WP）。
    含序时账（LEDGER/COUNT_LEDGER/LEDGER_DETAIL）、TB_AUX 时返 422（PREV 三参自 spec
    formula-fetch-and-wp-generation-defect-closure R2 起按上年数据求值，不再拒收）
    （FORMULA_UNSUPPORTED_FUNCTION），不静默落库、不静默求值为 0——序时账归集由 Tier B prefill 承担。

    Task 1.4 / ADR-FMC-02 纵深防御：本端点仅承接**工作底稿正式公式（wp kind）**。
    若请求误带非 wp 的 kind（surfaced/extraction/report），或 target_cell/sheet_name 带
    只读投影伪标记（`-surfaced-` / `tierB-`），直接 403 拒收——前端已按 kind 分派，这是
    「即便前端分派被绕过也不把只读投影 / 报表行误写进 wp_formula」的后端兜底。
    """
    wp = await _load_wp(db, wp_id)

    # ── Task 5.2 / ADR-FMC-06：对象型写端点项目鉴权（edit 级，经 wp.project_id 反查）──
    await _authorize_wp_project(db, wp, user, min_permission="edit")

    # ── 纵深防御：拒收非 wp kind 与只读投影伪标记（Task 1.4 / ADR-FMC-02） ──
    _reject_non_wp_kind(body)
    # 推送独占锚点只在「公式推送」页改写（spec d1-formula-management-and-save-integrity-closure R2.2）
    _m = push_owned_rule_id(None, body.target_cell) and _D_CYCLE_RE.match(await _resolve_wp_code(db, wp) or "")
    if _m and (_rid := push_owned_rule_id(_m.group(1), body.target_cell)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "error_code": "FORMULA_ANCHOR_OWNED_BY_PUSH", "push_rule_id": _rid,
            "message": f"该格由公式推送规则 {_rid} 写入，请在「公式推送」页改写公式。"})

    # 不受支持函数硬阻断（写库前，仅作用于本编辑公式保存路径 = Tier A 入口）。
    unsupported, unsupported_issues = _unsupported_function_detail(body.expression)
    if unsupported:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "FORMULA_UNSUPPORTED_FUNCTION",
                "executor": Executor.WP_EVALUATOR.value,
                "unsupported_functions": unsupported,
                "issues": unsupported_issues,
                "message": (
                    "公式含当前工作底稿执行器不支持的函数 "
                    + "/".join(unsupported)
                    + "（" + "；".join(f"{i['function']}：{i['reason']}" for i in unsupported_issues) + "）"
                    + f"；可编辑公式支持 {_wp_supported_functions_text()}。"
                ),
            },
        )

    # ── 保存前取既有行版本/表达式（供 CAS 冲突回报 + 审计 old_formula）──
    _existing_before = (
        await db.execute(
            sa.select(WpFormula).where(
                WpFormula.wp_id == wp_id,
                WpFormula.sheet_name == body.sheet_name,
                WpFormula.target_cell == body.target_cell,
            )
        )
    ).scalar_one_or_none()
    _old_formula = _existing_before.expression if _existing_before else ""
    _old_def = wp_changes.exec_def(_existing_before)  # 普通值快照：save 会 refresh 同一 ORM 对象
    _audit_action = "update" if _existing_before else "create"

    try:
        saved, issues = await wp_formula_service.save(
            db,
            project_id=wp.project_id,
            wp_id=wp_id,
            sheet_name=body.sheet_name,
            target_cell=body.target_cell,
            expression=body.expression,
            year=body.year,
            template_type=await _resolve_ref_template_type(db, wp.project_id, body.template_type),
            category=body.category,
            description=body.description,
            created_by=user.id,
            formula_type=body.formula_type,
            refs=body.refs,
            issue_description=body.issue_description,
            hint_text=body.hint_text,
            formula_source=body.formula_source,
            reference_formula_id=body.reference_formula_id,
            source_scope=body.source_scope,
            binding=body.binding,
            expected_version=body.expected_version,
        )
    except FormulaVersionRequired as required:
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail={
                "error_code": "FORMULA_VERSION_REQUIRED",
                "actual_version": required.actual,
                "target_cell": required.target_cell,
                "message": "公式已存在，更新前必须刷新并携带 definition_version。",
            },
        ) from required
    except FormulaVersionConflict as conflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error_code": "FORMULA_VERSION_CONFLICT",
                "expected_version": conflict.expected,
                "actual_version": conflict.actual,
                "target_cell": conflict.target_cell,
                "message": "公式已被他人修改（版本不一致），请刷新后重试。",
            },
        ) from conflict
    if issues:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": _formula_issue_error_code(issues),
                "issues": issues,
            },
        )

    wp_code: str | None = None
    if wp.wp_index_id:
        idx = (
            await db.execute(
                sa.select(WpIndex.wp_code).where(WpIndex.id == wp.wp_index_id)
            )
        ).scalar_one_or_none()
        wp_code = idx

    # d-cycle-tier-a-writeback-detail-seed 决策1 / Task 2.1（Property 1/2/13）：
    # 按 is_known_anchor 路由 auto_calc 保存的目标单元——
    #   * D-cycle 锚点（base_wp_code 为 D1–D7 + target_cell ∈ known_anchors）+ 主灰度开关开
    #     → **跳过 write_cell_to_parsed_data**（专属组件读 checklist_responses 网格而非 parsed_data
    #       网格，写网格无意义且误导后续读 parsed_data 者）；仍求值以返回 evaluated_value 供前端
    #       即时本地显示；**不新增任何 checklist_responses/DB 写回**（render transient seed 才是
    #       "编辑即生效"的权威，见 Requirement 3）。
    #   * 普通网格 cell / 非 D-cycle / 主开关关 → 沿用现有 write_cell_to_parsed_data（逐字节零回归）。
    # base_wp_code：剥离 sheet 后缀（D6-1 → D6），与 anchor_registry / is_known_anchor 口径一致。
    base_wp_code: str | None = None
    if wp_code:
        _base_m = _D_CYCLE_RE.match(wp_code)
        if _base_m:
            base_wp_code = _base_m.group(1)
    is_dcycle_anchor = False
    if (
        settings.D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED
        and base_wp_code
        and is_known_anchor(base_wp_code, body.target_cell)
    ):
        is_dcycle_anchor = True

    # --- F2 Tier A 取数公式分支（f2-four-table-extraction-refresh） ---
    is_f2_anchor = False
    if (
        settings.F2_FOUR_TABLE_EXTRACTION_ENABLED
        and base_wp_code == "F2"
    ):
        from app.services.f2_extraction.anchor_registry import is_known_anchor as f2_is_known_anchor
        if f2_is_known_anchor(body.target_cell):
            is_f2_anchor = True

            # F2 列名校验：表达式列名必须 ∈ F2_COLUMN_MAP
            from app.services.f2_extraction.validation import validate_f2_formula
            error = validate_f2_formula(body.expression)
            if error:
                raise HTTPException(
                    status_code=422,
                    detail=error,
                )

    # I1～I6 专属页读 checklist_responses、没有可写锚点 ⇒ 只保存定义与预览，不写 parsed_data（wp_surfaced_presets）
    writes_grid = not (is_dcycle_anchor or is_f2_anchor or surfaced_presets.is_i_cycle_wp(wp_code))

    # 仅 auto_calc 求值回填目标单元（Req 14.3）；logic_check / reasonability
    # 绝不改值（Req 6.3 / 7.3），不写回单元。跨 sheet 引用经 CrossSheetResolver
    # 追溯（Req 14.2），传 parsed_data + parent_wp_code 启用。
    evaluated_value: object | None = None
    eval_errors: list[str] = []
    if saved.formula_type == "auto_calc":
        if is_f2_anchor:
            # F2 Tier A 取数公式不走 generic evaluator（走 f2_extraction 取数路径）
            # 保存时不即时求值，值由 render/刷新提供
            evaluated_value = None
            eval_errors = []
        else:
            evaluated_value, eval_errors = await evaluate_wp_formula_expression(
                db,
                project_id=wp.project_id,
                year=body.year,
                expression=body.expression,
                parsed_data=wp.parsed_data,
                parent_wp_code=wp_code,
            )
        if eval_errors:
            # spec formula-governance-coverage-closure R6.3：求值有错（取不到数 / 写法无法识别 …）时
            # 求值器回的 0 只是占位 ⇒ 格子留空、不回 0，原因在 eval_warnings 里给用户看。
            # 原先网格 cell 照写 0（R5 真库走查：REPORT 期初缺数、PREV 无上年试算表、附注无章节都写成 0），
            # 与 D-cycle 锚点「不静默落空」口径不一致。
            evaluated_value = None
        if writes_grid:
            # 普通网格 cell（∉ known_anchors）/ 非专属结构化组件 → parsed_data 网格写回
            _display = format_cell_display_value(evaluated_value)

            # ─── custom 底稿：求值结果必须**双写 xlsx 与投影** ───
            # 🔴 自定义底稿口径 = xlsx 权威、`html_data` 只是它的投影。只写投影会让
            #    OnlyOffice 侧（直编 xlsx 本体）看不到公式值，且下次 render 重投影时
            #    该值静默消失 —— 属于「界面上有、文件里没有」的数据错误。
            # 🔴 顺序：先写 xlsx（权威）再写投影；xlsx 写失败 raise 让整个保存失败，
            #    绝不能只有投影有值（那正是要消除的分叉态）。
            # 🔴 加法式门控：非 custom 底稿完全走原路径（只写投影），逐字节不变。
            _is_custom_wp = False
            try:
                from app.services.custom_workpaper_context import resolve_is_custom

                _is_custom_wp = await resolve_is_custom(db, wp, wp_code)
            except Exception as _ctx_err:  # noqa: BLE001 — 判定失败按非 custom 处理
                logger.warning(
                    "save_formula: custom 判定失败 wp_id=%s: %s", wp_id, _ctx_err
                )
                _is_custom_wp = False

            if _is_custom_wp:
                from app.services.custom_workpaper_projection import (
                    refresh_custom_projection,
                    write_cells_to_xlsx,
                )

                if not wp.file_path:
                    raise HTTPException(
                        status_code=404, detail="底稿文件路径为空，请重新生成底稿"
                    )
                try:
                    write_cells_to_xlsx(
                        wp.file_path, body.sheet_name, {body.target_cell: _display}
                    )
                except HTTPException:
                    raise
                except Exception as _xlsx_err:  # noqa: BLE001
                    # 权威写失败 → 整个保存失败（不留「只有投影有值」的分叉态）
                    logger.error(
                        "save_formula: custom 公式值写 xlsx 失败 wp_id=%s cell=%s: %s",
                        wp_id,
                        body.target_cell,
                        _xlsx_err,
                    )
                    raise HTTPException(
                        status_code=500,
                        detail=f"公式值写入底稿文件失败: {_xlsx_err}",
                    ) from _xlsx_err
                # 从 xlsx 重投影（而非就地改投影）—— 保证投影恒等于权威
                refresh_custom_projection(wp, body.sheet_name)
            else:
                write_cell_to_parsed_data(
                    wp,
                    sheet_name=body.sheet_name,
                    cell_ref=body.target_cell,
                    value=_display,
                )

    linkage: dict | None = None
    # D-cycle 锚点未写 parsed_data 网格 → 无网格 cell 变更可传播，跳过 linkage（避免误导）。
    if wp_code and saved.formula_type == "auto_calc" and writes_grid:
        try:
            from app.services.wp_formula_linkage_service import (
                propagate_custom_wp_cell_change,
            )

            linkage = await propagate_custom_wp_cell_change(
                db,
                project_id=wp.project_id,
                year=body.year,
                wp_code=wp_code,
                sheet_name=body.sheet_name,
                cell_ref=body.target_cell,
            )
        except Exception as linkage_err:
            logger.warning(
                "propagate_custom_wp_cell_change after wp_formula save: %s",
                linkage_err,
            )

    # ── Task 5.4 / 需求 13.4：wp CRUD 写审计哈希链（真实 user_id，commit 前只 flush）──
    await _write_wp_formula_audit(
        db,
        user=user,
        project_id=wp.project_id,
        wp_code=wp_code,
        target_cell=body.target_cell,
        action=_audit_action,
        old_formula=_old_formula,
        new_formula=body.expression,
        result_value=(
            str(evaluated_value) if evaluated_value is not None else ""
        ),
    )

    # spec formula-management-repair-closure R2：有效定义变了 ⇒ 同事务登记到公式设置同步内核（标过期 + 入队）
    changed_slots: list[str] = []
    if wp_changes.changed(_old_def, wp_changes.exec_def(saved)):
        changed_slots = await wp_changes.record_cells(db, project_id=wp.project_id, wp_code=wp_code,
                                                      cells=[(saved.sheet_name, saved.target_cell)])
    await db.commit()
    await wp_changes.publish(db)
    # NOTE: touch_wp_registry 已由 ACNR events.on_workpaper_saved 统一处理（R23.1/R23.2）

    payload: dict = {"saved": _formula_to_dict(saved), **surfaced_presets.i_cycle_save_receipt(wp_code)}
    if changed_slots:  # R4：公式管理据此问「应用范围」（公式位与 /effective 同口径；没变就不带、不打扰）
        payload["changed_slot_keys"] = changed_slots
    if saved.formula_type == "auto_calc":
        if eval_errors:
            # R1.4 / Property 3 + R6.3：求值有错（锚点与网格 cell 同口径）→ 只返回 eval_warnings，
            # 不返回错误 / 0 的 evaluated_value（不静默落空；网格 cell 上面已留空）。
            payload["eval_warnings"] = eval_errors
        elif evaluated_value is not None:
            # 求值成功：返回 evaluated_value 供前端即时显示（D-cycle 锚点不落库；F2 锚点保存时不求值 ⇒ 不返回）
            payload["evaluated_value"] = str(evaluated_value)
    if linkage is not None:
        payload["linkage"] = linkage
    return payload


# ── Task 5.4：批量保存（单事务 + CAS + 行数限额 + 审计哈希链）────────────────


class FormulaBatchItem(BaseModel):
    """批量保存的单行公式定义（与 FormulaSaveRequest 同契约字段，含可选 CAS 版本）。"""

    sheet_name: str = Field(..., description="Sheet 名称")
    target_cell: str = Field(..., description="写入目标单元格，如 B5")
    expression: str = Field(..., description="公式表达式")
    template_type: str | None = Field(None, description="引用校验口径；不传按项目口径（同单条保存）")
    category: str | None = None
    description: str | None = None
    formula_type: str = Field("auto_calc", description="auto_calc / logic_check / reasonability")
    refs: list | None = None
    issue_description: str | None = None
    hint_text: str | None = None
    formula_source: str = Field("custom", description="preset / custom / reference")
    reference_formula_id: UUID | None = None
    source_scope: dict | None = None
    binding: dict | None = None
    kind: str | None = Field(None, description="行 kind；本端点仅接受 wp 或省略")
    # CAS 乐观锁版本（既有行的 definition_version）；不一致 → 整批 409。
    expected_version: int | None = None


class FormulaBatchRequest(BaseModel):
    year: int = Field(..., description="校验悬空引用所需年度（批内共用）")
    items: list[FormulaBatchItem] = Field(..., description="批量公式行")


@router.put("/formulas/batch")
async def save_formulas_batch(
    wp_id: UUID,
    body: FormulaBatchRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """批量 upsert 底稿公式——**单事务 + CAS + 行数限额**（Task 5.4 / design §5 步骤 5 · §8）。

    语义（memory 操作铁律：service 只 flush、router 统一 commit 保原子）：

    1. **行数限额**（§8 错误处理）：`len(items) > _BATCH_MAX_ROWS` → 422 拒绝（不写库），
       空批 → 422。挡住无界请求撑爆单事务 / 产生超大审计批次。
    2. **单事务**：逐行调 `wp_formula_service.save`（内部只 `flush`）。任一行校验失败
       （悬空引用 / 非法类型 / ownership 等）→ **整批 rollback**、422 回报失败行索引，
       绝不「部分落库」。router 仅在全部成功后统一 `commit`。
    3. **CAS 乐观锁**：行带 `expected_version` 且与库中既有行 `definition_version` 不一致
       → `FormulaVersionConflict` → **整批 rollback**、409 回报冲突行（compare-and-swap
       并发冲突检测，不覆盖他人改动）。
    4. **审计哈希链**（需求 13.4）：每行成功 upsert 后写 `append_audit_log`
       （真实 `user.id`，event_type='formula_changed'），与单条 CRUD 同源留痕。

    纵深防御：每行同样经 `_reject_non_wp_kind`（surfaced/extraction/report 伪标记拒收）。
    """
    wp = await _load_wp(db, wp_id)
    # ── Task 5.2 / ADR-FMC-06：对象型写端点项目鉴权（edit 级，经 wp.project_id 反查）──
    await _authorize_wp_project(db, wp, user, min_permission="edit")

    # 1) 行数限额（§8）：空批 / 超限 → 422（不写库）
    n = len(body.items)
    if n == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "FORMULA_BATCH_EMPTY", "message": "批量保存请求体为空"},
        )
    if n > _BATCH_MAX_ROWS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "FORMULA_BATCH_TOO_MANY_ROWS",
                "max_rows": _BATCH_MAX_ROWS,
                "received": n,
                "message": f"批量保存行数 {n} 超过上限 {_BATCH_MAX_ROWS}",
            },
        )

    wp_code = await _resolve_wp_code(db, wp)
    project_template_type = await _resolve_ref_template_type(db, wp.project_id, None)

    saved_rows: list[dict] = []
    changed_cells: list[tuple[str, str]] = []
    try:
        for idx, item in enumerate(body.items):
            # 纵深防御：拒收非 wp kind / 只读投影伪标记（与单条端点同口径）。
            _reject_non_wp_kind(
                FormulaSaveRequest(
                    sheet_name=item.sheet_name,
                    target_cell=item.target_cell,
                    expression=item.expression,
                    year=body.year,
                    kind=item.kind,
                )
            )
            unsupported, unsupported_issues = _unsupported_function_detail(item.expression)
            if unsupported:
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "error_code": "FORMULA_UNSUPPORTED_FUNCTION",
                        "executor": Executor.WP_EVALUATOR.value,
                        "failed_index": idx,
                        "target_cell": item.target_cell,
                        "unsupported_functions": unsupported,
                        "issues": unsupported_issues,
                        "message": "批量公式含当前工作底稿执行器不支持的函数，整批已回滚",
                    },
                )

            # 批前取既有行表达式/动作（供审计 old_formula）。
            _existing = (
                await db.execute(
                    sa.select(WpFormula).where(
                        WpFormula.wp_id == wp_id,
                        WpFormula.sheet_name == item.sheet_name,
                        WpFormula.target_cell == item.target_cell,
                    )
                )
            ).scalar_one_or_none()
            _old = _existing.expression if _existing else ""
            _old_exec = wp_changes.exec_def(_existing)
            _act = "update" if _existing else "create"

            saved, issues = await wp_formula_service.save(
                db,
                project_id=wp.project_id,
                wp_id=wp_id,
                sheet_name=item.sheet_name,
                target_cell=item.target_cell,
                expression=item.expression,
                year=body.year,
                template_type=(
                    await _resolve_ref_template_type(db, wp.project_id, item.template_type)
                    if item.template_type else project_template_type
                ),
                category=item.category,
                description=item.description,
                created_by=user.id,
                formula_type=item.formula_type,
                refs=item.refs,
                issue_description=item.issue_description,
                hint_text=item.hint_text,
                formula_source=item.formula_source,
                reference_formula_id=item.reference_formula_id,
                source_scope=item.source_scope,
                binding=item.binding,
                expected_version=item.expected_version,
            )
            if issues:
                # 2) 单事务：任一行失败 → 整批 rollback、422（不部分落库）
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={
                        "error_code": _formula_issue_error_code(issues),
                        "failed_index": idx,
                        "target_cell": item.target_cell,
                        "issues": issues,
                        "message": "批量保存校验失败，整批已回滚（未部分落库）",
                    },
                )

            # 4) 审计哈希链（真实 user.id，commit 前只 flush）
            await _write_wp_formula_audit(
                db,
                user=user,
                project_id=wp.project_id,
                wp_code=wp_code,
                target_cell=item.target_cell,
                action=_act,
                old_formula=_old,
                new_formula=item.expression,
            )
            if wp_changes.changed(_old_exec, wp_changes.exec_def(saved)):
                changed_cells.append((saved.sheet_name, saved.target_cell))
            saved_rows.append(_formula_to_dict(saved))
    except FormulaVersionRequired as required:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail={
                "error_code": "FORMULA_VERSION_REQUIRED",
                "failed_index": idx,
                "actual_version": required.actual,
                "target_cell": required.target_cell,
                "message": "批内已有公式缺少 expected_version，整批已回滚。",
            },
        ) from required
    except FormulaVersionConflict as conflict:
        # 3) CAS 冲突 → 整批 rollback、409（不覆盖）
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error_code": "FORMULA_VERSION_CONFLICT",
                "expected_version": conflict.expected,
                "actual_version": conflict.actual,
                "target_cell": conflict.target_cell,
                "message": "批内存在版本冲突的公式，整批已回滚（未覆盖他人改动）。",
            },
        ) from conflict

    # 全部成功 → 登记有效定义变了的格（R2）→ router 统一 commit（原子）→ 投递
    await wp_changes.record_cells(db, project_id=wp.project_id, wp_code=wp_code, cells=changed_cells)
    await db.commit()
    await wp_changes.publish(db)
    return {"saved_count": len(saved_rows), "saved": saved_rows}


@router.delete("/formulas/{formula_id}")
async def delete_formula(
    wp_id: UUID,
    formula_id: UUID,
    expected_version: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """删除单条底稿公式。"""
    wp = await _load_wp(db, wp_id)
    # ── Task 5.2 / ADR-FMC-06：对象型写端点项目鉴权（edit 级，经 wp.project_id 反查）──
    await _authorize_wp_project(db, wp, user, min_permission="edit")
    existing = (
        await db.execute(
            sa.select(WpFormula).where(
                WpFormula.id == formula_id,
                WpFormula.wp_id == wp_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        raise HTTPException(status_code=404, detail="公式不存在")

    # ── ADR-FHIC-11 / 需求 13.4：删除强制 CAS ──
    if expected_version is None:
        raise HTTPException(status_code=428, detail={
            "error_code": "FORMULA_VERSION_REQUIRED",
            "message": "删除公式必须带当前版本号，请刷新后重试"})
    actual_version = getattr(existing, "definition_version", None)
    if actual_version is not None and actual_version != expected_version:
        raise HTTPException(status_code=409, detail={
            "error_code": "FORMULA_VERSION_CONFLICT",
            "message": "公式已被他人修改，请刷新后重试",
            "expected": expected_version, "actual": actual_version})

    # 删除前留存目标格坐标 + 表达式（delete 之后 ORM 对象字段不可靠）
    _target_cell = existing.target_cell
    _sheet_name = existing.sheet_name
    _old_expression = existing.expression
    _was_project_layer = wp_changes.is_project_layer(existing)

    # 🔴 2026-09-22 修复：必须传 project_id。`wp_formula_service.delete` 的第一道 ownership
    #    门是「project_id 为 None 即拒绝并 return False」（Req 10.6），此前这里不传 ⇒ 服务层
    #    永不执行 `db.delete(obj)`，而本函数又忽略返回值、无条件返回 `{"deleted": ...}` ⇒
    #    **恒假成功**：前端显示删除成功，刷新后公式仍在（真栈实测：DELETE 200 之后
    #    GET /formulas 仍返回该条，is_deleted 为 None）。
    #    同款缺陷在 `list_by_wp` 路径上已修过（见上方 `list_formulas` 的注释「此前缺
    #    project_id 恒空」），delete 是当时漏掉的最后一处。
    deleted = await wp_formula_service.delete(
        db, formula_id, project_id=wp.project_id
    )
    if not deleted:
        # 上面已按 (id, wp_id) 校验过存在性，走到这里只可能是 project 归属不匹配。
        # 不得再返回 200「已删除」—— 那正是本次修复要消灭的假成功。
        raise HTTPException(status_code=404, detail="公式不存在")

    # ── Task 5.4 / 需求 13.4：wp CRUD（删除）写审计哈希链（真实 user_id，commit 前只 flush）──
    _del_wp_code = await _resolve_wp_code(db, wp)
    await _write_wp_formula_audit(
        db,
        user=user,
        project_id=wp.project_id,
        wp_code=_del_wp_code,
        target_cell=_target_cell or "",
        action="delete",
        old_formula=_old_expression,
        new_formula="",
    )

    if _was_project_layer:  # R2：本项目层删了这一格 ⇒ 有效定义回到全局 / 预设，同事务登记
        await wp_changes.record_cells(db, project_id=wp.project_id, wp_code=_del_wp_code,
                                      cells=[(_sheet_name, _target_cell)])
    await db.commit()
    await wp_changes.publish(db)
    # NOTE: touch_wp_registry 已由 ACNR events.on_workpaper_saved 统一处理（R23.1/R23.2）

    payload: dict = {"deleted": str(formula_id)}

    # ─── custom 底稿：同时清掉该格在 xlsx 与投影里的求值结果（R6.4 完整语义）───
    # 🔴 只删 `wp_formula` 行不够：xlsx 里那格还留着上次求值结果，该格恢复可手工编辑后
    #    显示的是旧公式值。在 xlsx 权威口径下这是**数据错误**而非显示问题。
    # 🔴 加法式门控：非 custom 底稿此块整体跳过，delete_formula 路径逐字节不变。
    # 🔴 清格失败**不得让删除整体失败**（公式定义已删是用户意图，且已 commit），
    #    改为记 WARNING + 响应带 `cell_clear_failed` 让前端如实提示。
    if _target_cell and _sheet_name:
        try:
            from app.services.custom_workpaper_context import resolve_is_custom

            _wp_code = await _resolve_wp_code(db, wp)
            if await resolve_is_custom(db, wp, _wp_code):
                from app.services.custom_workpaper_projection import (
                    refresh_custom_projection,
                    write_cells_to_xlsx,
                )

                try:
                    write_cells_to_xlsx(
                        wp.file_path, _sheet_name, {_target_cell: None}
                    )
                    refresh_custom_projection(wp, _sheet_name)
                    await db.commit()
                    payload["cell_cleared"] = _target_cell
                except Exception as _clear_err:  # noqa: BLE001
                    logger.warning(
                        "delete_formula: custom 清格失败 wp_id=%s cell=%s: %s",
                        wp_id,
                        _target_cell,
                        _clear_err,
                    )
                    payload["cell_clear_failed"] = True
        except Exception as _ctx_err:  # noqa: BLE001 — 判定失败不影响删除结果
            logger.warning(
                "delete_formula: custom 判定失败 wp_id=%s: %s", wp_id, _ctx_err
            )

    return payload
