"""签发与导出包的实时证据就绪门。"""
from __future__ import annotations

from app.models.phase14_enums import GateSeverity, GateType
from app.services.gate_engine import GateRule, GateRuleHit, rule_registry

_MAX_LISTED_TYPES = 6  # 消息里最多列几类缺失的必传证据
_KEY_OCR_UNCONFIRMED = "关键证据识别结果未人工确认"


def _missing_detail(blockers) -> str:
    """阻断底稿里缺的必传证据（按声明组去重、按组排序，最多列 6 类），再加关键证据识别结果未确认（不计入 6 类）。"""
    kinds: set[tuple[str, str]] = set()
    ocr_unconfirmed = False
    for row in blockers:
        for req in row.requirements:
            if req.get("blocking"):
                kinds.add((str(req.get("requirement_key") or ""), str(req.get("label") or req.get("type") or "")))
        ocr_unconfirmed = ocr_unconfirmed or "key_evidence_ocr_confirmation" in row.missing_types
    listed = [f"{label}（{key} 组）" for key, label in sorted(kinds)]  # 阻断底稿按 id 排，类别排序后文案才稳定
    text = "、".join(listed[:_MAX_LISTED_TYPES])
    if len(listed) > _MAX_LISTED_TYPES:
        text += f"等 {len(listed)} 类"
    parts = [text, _KEY_OCR_UNCONFIRMED if ocr_unconfirmed else ""]
    return "、".join(part for part in parts if part)


class EvidenceReadinessRule(GateRule):
    rule_code = "EVIDENCE-READINESS"
    error_code = "EVIDENCE_NOT_READY"
    severity = GateSeverity.blocking

    async def check(self, db, context: dict):
        from app.services.evidence_readiness import EvidenceReadinessService

        project_id = context.get("project_id")
        if project_id is None:
            return self.not_executed("缺少项目，无法判断审计证据是否就绪")
        result = await EvidenceReadinessService(db).evaluate_project(project_id)
        if result.status in {"ready", "not_declared"}:
            return None
        blockers = result.blockers
        unknown = result.status == "unknown"
        codes = [row.wp_code or "未知底稿" for row in blockers[:10]]
        if unknown:
            message = "证据状态无法判断，禁止继续正式签发或归档"
            action = "请在底稿附件中补齐并确认要求的证据后重试"
        else:
            detail = _missing_detail(blockers)
            message = (
                f"必传证据未齐{'：' + detail if detail else ''}；"
                f"涉及 {len(blockers)} 张底稿：{'、'.join(codes)}"
            )
            action = "请在底稿附件中补齐必传证据；确属线下留存或不适用的，由项目合伙人在附件抽屉标记后重试"
        return GateRuleHit(
            rule_code=self.rule_code,
            error_code="EVIDENCE_READINESS_UNKNOWN" if unknown else self.error_code,
            severity=GateSeverity.blocking,
            message=message,
            location={
                "project_id": str(project_id),
                "workpaper_ids": [str(row.wp_id) for row in blockers[:20]],
                "status": result.status,
            },
            suggested_action=action,
        )


def register_evidence_readiness_rule() -> None:
    rule_registry.register_all(
        [GateType.sign_off, GateType.export_package], EvidenceReadinessRule(),
    )


register_evidence_readiness_rule()
