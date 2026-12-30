"""平台 AI 任务与 Prompt 版本注册表。

任务代码是专业边界，不能由关键词猜测。Prompt 版本只追加，旧版本可按编号重放。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import Enum
from typing import FrozenSet


class AiTaskRisk(str, Enum):
    low = "low"
    normal = "normal"
    high = "high"
    prohibited = "prohibited"


class AiTrustZone(str, Enum):
    local_device = "local_device"
    firm_private = "firm_private"
    approved_provider = "approved_provider"
    restricted = "restricted"


#: 首批 Prompt 的批准记录；后续版本须写明批准人与适用范围（ADR-LLM-017）
_BASELINE_APPROVAL = "用户 2026-11-01 批准 spec llm-linkage-audit-practice-closure"


@dataclass(frozen=True)
class PromptVersion:
    """已发布 Prompt 版本。正文哈希锁在 ``backend/data/ai_prompt_version_lock.json``：
    已发布版本只能追加新版本号，不能原地修改（``scripts/check/check_ai_prompt_versions.py``）。"""

    prompt_id: str
    version: str
    content: str
    approved_by: str = _BASELINE_APPROVAL
    applies_to: str = "全部准则 / 全部行业"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AiTaskSpec:
    task_code: str
    risk_class: AiTaskRisk
    allowed_actions: FrozenSet[str]
    allowed_roles: FrozenSet[str]
    allowed_trust_zones: FrozenSet[AiTrustZone]
    mask_policy: str
    context_recipe: str
    prompt_id: str
    prompt_version: str
    output_schema: str
    verifier_id: str
    writeback_policy: str
    timeout_seconds: int
    max_output_tokens: int


_ALL_HUMAN_ROLES = frozenset({"admin", "partner", "manager", "auditor", "qc", "eqcr"})
_DRAFT_ROLES = frozenset({"admin", "partner", "manager", "auditor"})
_REVIEW_ROLES = frozenset({"admin", "partner", "manager", "qc", "eqcr"})
_LOCAL_OR_FIRM = frozenset({AiTrustZone.local_device, AiTrustZone.firm_private})
_APPROVED = frozenset({
    AiTrustZone.local_device,
    AiTrustZone.firm_private,
    AiTrustZone.approved_provider,
})


PROMPT_VERSIONS: dict[str, tuple[PromptVersion, ...]] = {
    "chat.audit_adviser": (
        PromptVersion(
            "chat.audit_adviser",
            "1.0.0",
            "你是审计辅助顾问。仅依据平台提供的资料回答；资料不足时明确说明。不得代替审计人员作最终专业判断。",
        ),
    ),
    "note.policy_draft": (
        PromptVersion(
            "note.policy_draft",
            "1.0.0",
            "你是审计附注编写助手。只依据参照资料生成供人工复核的会计政策措辞草稿；不得虚构企业采用的政策选择。",
        ),
    ),
    "note.change_analysis": (
        PromptVersion(
            "note.change_analysis",
            "1.0.0",
            "你是审计分析助手。只依据服务端权威事实描述变动；可能原因必须标为待核实假设，不得编造管理层解释或审计结论。",
        ),
    ),
    "note.rewrite": (
        PromptVersion(
            "note.rewrite",
            "1.0.0",
            "你是审计附注编写助手。保留原事实、数字和不确定性，只改写表达；只输出改写草稿。",
        ),
    ),
    "note.continue": (
        PromptVersion(
            "note.continue",
            "1.0.0",
            "你是审计附注编写助手。延续现有表述，只输出续写草稿；不得新增资料中不存在的数字和结论。",
        ),
    ),
    "note.completeness_review": (
        PromptVersion(
            "note.completeness_review",
            "1.0.0",
            "你是审计附注审核助手。只依据所给准则资料列出待人工核实的潜在披露缺口，不宣告完整性结论。",
        ),
    ),
    "review.workpaper": (
        PromptVersion(
            "review.workpaper",
            "1.0.0",
            "你是底稿复核辅助工具。系统检查是权威输入；你只能提出新增疑点，不得宣告底稿通过或决定签发。",
        ),
    ),
    "project.weekly_report": (
        PromptVersion(
            "project.weekly_report",
            "1.0.0",
            "根据服务端提供的项目进度事实润色周报。不得改变数字或自行补充项目事实。",
        ),
    ),
    "project.status_summary": (
        PromptVersion(
            "project.status_summary",
            "1.0.0",
            "根据服务端提供的指标生成项目状态摘要。风险结论须标明依据，不得替代合伙人判断。",
        ),
    ),
    "workpaper.subject_conclusion_advice": (
        PromptVersion(
            "workpaper.subject_conclusion_advice",
            "1.0.0",
            "输出科目结论措辞建议、判断因素、证据缺口和建议程序，供审计人员复核。不得生成最终审计意见。",
        ),
    ),
    "workpaper.analytical_review": (
        PromptVersion(
            "workpaper.analytical_review",
            "1.0.0",
            "只依据服务端余额和参照资料描述变动；原因必须标为待核实假设，不得虚构解释或下最终结论。",
        ),
    ),
    "workpaper.field_draft": (
        PromptVersion(
            "workpaper.field_draft",
            "1.0.0",
            "为指定底稿字段起草供人工复核的文字。只陈述输入事实；资料不足时列待补证据，不得宣告通过。",
        ),
    ),
    "voucher.evidence_extract": (
        PromptVersion(
            "voucher.evidence_extract",
            "1.0.0",
            "你是注册会计师审计助手。根据单据识别文字提取字段，只返回一个 JSON 对象，不要解释。"
            "documentType 取 bank_receipt、invoice、shipping、statement、contract、voucher 之一；无法判断留空字符串。"
            "记账凭证填写 voucherNo、voucherType、voucherDate（YYYY-MM-DD）、debitTotal、creditTotal、summary、"
            "attachmentCount、preparer、reviewer、bookkeeper，以及 lines（数组，元素含 account、debit、credit、summary）。"
            "其他单据填写 doc_no、date、amount、counterparty、summary。"
            "不要编造文字里没有的内容；没有的文本字段留空字符串，没有的金额留 0。",
        ),
    ),
    "voucher.check_note": (
        PromptVersion(
            "voucher.check_note",
            "1.0.0",
            "你是注册会计师审计助手。根据用户给出的凭证要素、账面比对和已发现的差异，起草一条单笔检查记录，供人工复核。"
            "只陈述输入里已经给出的凭证号、日期、对方单位、账面金额、单据金额和差异。"
            "输入里没有的金额、笔数、日期和单位不要写。"
            "不要宣告审计通过，不要建议发表审计意见。"
            "只返回一段中文，不要 JSON。",
        ),
        PromptVersion(
            "voucher.check_note",
            "1.0.1",
            "你是注册会计师审计助手。根据用户给出的凭证要素、账面比对和已发现的差异，起草一条单笔检查记录，供人工复核。"
            "只陈述输入里已经给出的凭证号、日期、对方单位、账面金额、单据金额和差异。"
            "输入里没有的金额、笔数、日期和单位不要写。"
            "「整张凭证借贷合计」包含其他分录，不是本行金额，不能据此说本行有差异。"
            "输入缺少单据金额或对方单位时，用一句话写明哪些要素未取得、待补充后复核，不要逐条列举。"
            "直接写记录正文：不要称呼、寒暄，不要向用户提问或请求补充，不用 Markdown。"
            "不要宣告审计通过，不要建议发表审计意见。"
            "只返回一段中文，不要 JSON。",
        ),
    ),
    "voucher.sample_summary": (
        PromptVersion(
            "voucher.sample_summary",
            "1.0.0",
            "你是注册会计师审计助手。根据用户给出的抽样事实，起草表级抽凭小结，供人工复核。"
            "小结只使用输入中的样本笔数、金额覆盖、关键项目全查笔数、异常笔数、异常金额、错报上限，以及是否需要扩大样本。"
            "输入里没有的金额和笔数不要写。错报上限未计算时不要编一个数字。"
            "不要宣告总体可接受，不要建议发表审计意见。"
            "只返回一段中文，不要 JSON。",
        ),
    ),
}


def _task(
    code: str,
    *,
    risk: AiTaskRisk,
    roles: FrozenSet[str],
    zones: FrozenSet[AiTrustZone],
    prompt: str,
    output: str = "text_draft",
    verifier: str = "nonempty_draft",
    writeback: str = "pending_only",
    context: str = "host_and_authorized_knowledge",
    tokens: int = 1500,
    actions: FrozenSet[str] | None = None,
    mask: str | None = None,
) -> AiTaskSpec:
    versions = PROMPT_VERSIONS[prompt]
    if actions is None:
        # 动作按输出语义派生（ADR-LLM-008）：复核类只读挑战；只展示不写回的低风险任务是 ask；
        # 其余形成待确认草稿。adopt/agent 不由任务本身授予。
        if output == "review_findings":
            actions = frozenset({"review"})
        elif writeback == "none" and risk is AiTaskRisk.low:
            actions = frozenset({"ask"})
        else:
            actions = frozenset({"draft"})
    return AiTaskSpec(
        task_code=code,
        risk_class=risk,
        allowed_actions=actions,
        allowed_roles=roles,
        allowed_trust_zones=zones,
        mask_policy=mask or ("strict" if AiTrustZone.approved_provider in zones else "role_based"),
        context_recipe=context,
        prompt_id=prompt,
        prompt_version=versions[-1].version,
        output_schema=output,
        verifier_id=verifier,
        writeback_policy=writeback,
        # 外层任务超时按输出上限放宽：本机模型约 10 token/s，另留 60 秒排队与首 token。
        timeout_seconds=max(90, tokens // 10 + 60),
        max_output_tokens=tokens,
    )


AI_TASK_SPECS: dict[str, AiTaskSpec] = {
    "chat.general": _task(
        "chat.general", risk=AiTaskRisk.low, roles=_ALL_HUMAN_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="chat.audit_adviser", writeback="none",
    ),
    "note.policy_draft": _task(
        "note.policy_draft", risk=AiTaskRisk.normal, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="note.policy_draft",
    ),
    "note.change_analysis": _task(
        "note.change_analysis", risk=AiTaskRisk.high, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="note.change_analysis",
        verifier="note_fact_claims", context="note_fact_pack_and_prior_year", tokens=800,
    ),
    "note.rewrite": _task(
        "note.rewrite", risk=AiTaskRisk.normal, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="note.rewrite", verifier="preserve_note_facts",
    ),
    "note.continue": _task(
        "note.continue", risk=AiTaskRisk.normal, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="note.continue", verifier="preserve_note_facts", tokens=800,
    ),
    "note.completeness_review": _task(
        "note.completeness_review", risk=AiTaskRisk.high, roles=_ALL_HUMAN_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="note.completeness_review", output="review_findings",
        verifier="citation_required", writeback="none", tokens=800,
    ),
    "review.workpaper": _task(
        "review.workpaper", risk=AiTaskRisk.high, roles=_REVIEW_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="review.workpaper", output="review_findings",
        verifier="review_advisory_only", writeback="review_findings_pending", tokens=3000,
    ),
    "project.weekly_report": _task(
        "project.weekly_report", risk=AiTaskRisk.low, roles=_DRAFT_ROLES,
        zones=_APPROVED, prompt="project.weekly_report", writeback="none", tokens=500,
    ),
    "project.status_summary": _task(
        "project.status_summary", risk=AiTaskRisk.high, roles=_REVIEW_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="project.status_summary", writeback="none", tokens=600,
        actions=frozenset({"review"}),
    ),
    "workpaper.subject_conclusion_advice": _task(
        "workpaper.subject_conclusion_advice", risk=AiTaskRisk.high, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="workpaper.subject_conclusion_advice",
        output="judgment_support", verifier="no_final_opinion", tokens=1200,
    ),
    "workpaper.analytical_review": _task(
        "workpaper.analytical_review", risk=AiTaskRisk.high, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="workpaper.analytical_review",
        verifier="note_fact_claims", writeback="none", tokens=800,
    ),
    "workpaper.field_draft": _task(
        "workpaper.field_draft", risk=AiTaskRisk.normal, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="workpaper.field_draft",
        verifier="preserve_note_facts", tokens=1200,
    ),
    # 凭证全文是客户数据：信任区不含外部供应商时仍用 strict，与台账 R9.3 一致。
    "voucher.evidence_extract": _task(
        "voucher.evidence_extract", risk=AiTaskRisk.normal, roles=_ALL_HUMAN_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="voucher.evidence_extract",
        output="structured_fields", verifier="voucher_evidence_json",
        writeback="none", tokens=800, mask="strict",
    ),
    # 凭证全文是客户数据，与 voucher.evidence_extract 一样强制 strict。
    "voucher.check_note": _task(
        "voucher.check_note", risk=AiTaskRisk.normal, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="voucher.check_note",
        verifier="note_fact_claims", tokens=800, mask="strict",
    ),
    "voucher.sample_summary": _task(
        "voucher.sample_summary", risk=AiTaskRisk.normal, roles=_DRAFT_ROLES,
        zones=_LOCAL_OR_FIRM, prompt="voucher.sample_summary",
        verifier="note_fact_claims", tokens=800, mask="strict",
    ),
}


class AiTaskNotRegistered(KeyError):
    pass


class PromptVersionNotFound(KeyError):
    pass


def get_ai_task_spec(task_code: str) -> AiTaskSpec:
    try:
        return AI_TASK_SPECS[task_code]
    except KeyError as exc:
        raise AiTaskNotRegistered(f"未登记 AI 任务：{task_code}") from exc


def get_prompt(prompt_id: str, version: str | None = None) -> PromptVersion:
    versions = PROMPT_VERSIONS.get(prompt_id)
    if not versions:
        raise PromptVersionNotFound(f"未登记 Prompt：{prompt_id}")
    if version is None:
        return versions[-1]
    for candidate in versions:
        if candidate.version == version:
            return candidate
    raise PromptVersionNotFound(f"Prompt {prompt_id} 不存在版本 {version}")


def validate_registry() -> None:
    """导入/CI 校验：任务引用真实且不可歧义的 Prompt 版本。"""
    if len(AI_TASK_SPECS) != len(set(AI_TASK_SPECS)):
        raise RuntimeError("AI task_code 重复")
    for code, spec in AI_TASK_SPECS.items():
        if code != spec.task_code:
            raise RuntimeError(f"AI task key 漂移：{code} != {spec.task_code}")
        prompt = get_prompt(spec.prompt_id, spec.prompt_version)
        if not prompt.content.strip():
            raise RuntimeError(f"Prompt 正文为空：{spec.prompt_id}@{spec.prompt_version}")
        if spec.risk_class is AiTaskRisk.prohibited and spec.writeback_policy != "none":
            raise RuntimeError(f"禁止任务不能配置写回：{code}")
        if not spec.allowed_actions or not spec.allowed_actions <= {"ask", "draft", "review"}:
            raise RuntimeError(f"任务动作只能取 ask/draft/review：{code}")
    for prompt_id, versions in PROMPT_VERSIONS.items():
        seen: set[str] = set()
        for item in versions:
            if item.prompt_id != prompt_id or item.version in seen:
                raise RuntimeError(f"Prompt 版本登记错误：{prompt_id}@{item.version}")
            if not item.approved_by.strip() or not item.applies_to.strip():
                raise RuntimeError(f"Prompt 缺批准人或适用范围：{prompt_id}@{item.version}")
            seen.add(item.version)


validate_registry()
