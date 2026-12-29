"""签字前「凭证影像（提示）」：抽凭样本逐笔缺原始凭证影像的汇总（spec voucher-sampling-subject-rules R7.2 / ADR-9）。

事实来自证据就绪度（:meth:`ProjectEvidenceReadiness.voucher_sample_gaps`，与底稿证据提示同一口径）；
这里只把它排成签字前检查的一项 / 就绪面板的提示 finding。只提示：不计入 ``all_passed``，finding 恒为 warning。
"""

from __future__ import annotations

from typing import Any

from app.services.evidence_readiness import VOUCHER_SAMPLES_MISSING, ProjectEvidenceReadiness

CHECK_NAME = "凭证影像（提示）"
#: 就绪面板的提示类目（``readiness_facade.SIGN_OFF_HINT_CATEGORIES``）
CATEGORY_ID = "voucher_evidence"
ACTION_HINT = "在底稿附件里按凭证挂上记账凭证或原始单据影像；只提示，不阻断签字、导出、归档"


def summary_text(total: int, missing: int) -> str:
    if total <= 0:
        return "没有登记的抽凭样本"
    if missing <= 0:
        return f"抽凭 {total} 笔均有原始凭证影像"
    return f"抽凭 {total} 笔中 {missing} 笔没有原始凭证影像"


def workpaper_readiness_check(evidence: ProjectEvidenceReadiness) -> dict[str, Any]:
    """签字前底稿专项检查的一项；``hint_only`` 标明不参与 ``all_passed``。"""
    if evidence.status == "unknown":
        return {"check_name": CHECK_NAME, "passed": False, "severity": "warning", "hint_only": True,
                "detail": "证据状态无法判断，未统计凭证影像", "failed_wp_ids": []}
    total, missing, rows = evidence.voucher_sample_gaps()
    return {
        "check_name": CHECK_NAME,
        "passed": missing == 0,
        "severity": "warning",
        "hint_only": True,
        "detail": summary_text(total, missing),
        "failed_wp_ids": [str(r.wp_id) for r in rows],
    }


def sign_readiness_findings(evidence: ProjectEvidenceReadiness) -> list[dict[str, Any]]:
    """就绪面板提示：一条全项目汇总 + 每张有缺口的底稿一条（可跳转）；没有缺口返回空。"""
    total, missing, rows = evidence.voucher_sample_gaps()
    if missing <= 0:
        return []

    def finding(message: str, location: dict[str, Any]) -> dict[str, Any]:
        return {
            "rule_code": "EVIDENCE-VOUCHER-IMAGE",
            "error_code": VOUCHER_SAMPLES_MISSING,
            "severity": "warning",
            "message": message,
            "location": location,
            "action_hint": ACTION_HINT,
        }

    out = [finding(summary_text(total, missing), {"project_id": str(evidence.project_id)})]
    for row in sorted(rows, key=lambda r: (r.wp_code or "", str(r.wp_id))):
        for w in row.warnings:
            if w.get("error_code") == VOUCHER_SAMPLES_MISSING:
                out.append(finding(
                    f"{row.wp_code or '未知底稿'}：{w['message']}",
                    {"project_id": str(evidence.project_id), "wp_id": str(row.wp_id)},
                ))
    return out
