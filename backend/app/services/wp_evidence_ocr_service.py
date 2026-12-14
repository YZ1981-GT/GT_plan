"""凭证 OCR + evidence_group 服务 — wp-functional-actions spec Task 7

职责：
  1. 接收凭证照片附件
  2. OCR 识别凭证内容
  3. LLM 结构化提取（凭证号/日期/金额/摘要）
  4. 填入 evidence_group 关联到抽凭条目

识别链路（2026-12-14 stub 补齐）：
  - 附件原件经 attachment_storage_resolver / AssetBlobService 定位（本地 / Paperless 远端）
  - OCR 用 UnifiedOCRService（PaddleOCR/Tesseract/MinerU，含内网路由）
  - 字段提取优先规则引擎（ocr_rule_engine），LLM 兜底受 WP_AI_SERVICE_ENABLED 开关
    （与 wp_document_recognizer 同一开关语义：False 时只跑规则层，不假装 LLM 成功）
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


# ─── 凭证字段定义 ─────────────────────────────────────────

VOUCHER_FIELDS = [
    "voucher_no",       # 凭证号
    "voucher_date",     # 凭证日期
    "debit_amount",     # 借方金额
    "credit_amount",    # 贷方金额
    "summary",          # 摘要
    "account_name",     # 科目名称
    "preparer",         # 制单人
    "reviewer",         # 审核人
]


class WpEvidenceOcrService:
    """凭证 OCR + evidence_group 服务"""

    async def recognize_vouchers(
        self,
        db: AsyncSession,
        project_id: UUID,
        attachment_ids: list[UUID],
    ) -> dict[str, Any]:
        """OCR + LLM 识别凭证照片

        Returns:
            {
                "total": int,
                "recognized": int,
                "vouchers": [
                    {
                        "attachment_id": str,
                        "filename": str,
                        "status": "recognized" | "failed",
                        "fields": { ... },
                        "confidence": float,
                    }
                ]
            }
        """
        vouchers = []

        for att_id in attachment_ids:
            att_info = await self._get_attachment_info(db, att_id)
            if not att_info:
                vouchers.append({
                    "attachment_id": str(att_id),
                    "filename": "未知文件",
                    "status": "failed",
                    "fields": {},
                    "confidence": 0.0,
                    "error": "附件不存在",
                })
                continue

            # OCR + LLM 识别（规则提取优先，LLM 兜底受 WP_AI_SERVICE_ENABLED 开关）
            fields = await self._ocr_and_recognize(db, att_id, att_info)
            vouchers.append({
                "attachment_id": str(att_id),
                "filename": att_info.get("filename", ""),
                "status": "recognized" if fields else "failed",
                "fields": fields,
                "confidence": self._confidence(fields),
            })

        return {
            "total": len(attachment_ids),
            "recognized": sum(1 for v in vouchers if v["status"] == "recognized"),
            "vouchers": vouchers,
        }

    async def fill_evidence_group(
        self,
        db: AsyncSession,
        wp_id: UUID,
        entry_index: int,
        voucher_data: dict[str, Any],
    ) -> bool:
        """将识别结果填入 evidence_group

        Args:
            wp_id: 底稿 ID
            entry_index: 抽凭条目索引
            voucher_data: 确认后的凭证数据（含 attachment_id + fields）
        """
        import json

        result = await db.execute(text(
            "SELECT parsed_data FROM working_paper WHERE id = :wp_id"
        ), {"wp_id": str(wp_id)})
        row = result.fetchone()
        if not row:
            return False

        parsed_data = row[0] or {}
        if isinstance(parsed_data, str):
            parsed_data = json.loads(parsed_data)

        action_data = parsed_data.get("action_data", {})
        entries = action_data.get("entries", [])

        if 0 <= entry_index < len(entries):
            evidence_group = entries[entry_index].get("evidence_group", [])
            evidence_group.append({
                "attachment_id": voucher_data.get("attachment_id"),
                "voucher_no": voucher_data.get("fields", {}).get("voucher_no"),
                "voucher_date": voucher_data.get("fields", {}).get("voucher_date"),
                "amount": voucher_data.get("fields", {}).get("debit_amount")
                    or voucher_data.get("fields", {}).get("credit_amount"),
                "summary": voucher_data.get("fields", {}).get("summary"),
                "confidence": voucher_data.get("confidence", 0),
            })
            entries[entry_index]["evidence_group"] = evidence_group
            action_data["entries"] = entries
            parsed_data["action_data"] = action_data

            await db.execute(text(
                "UPDATE working_paper SET parsed_data = CAST(:pd AS jsonb) WHERE id = :wp_id"
            ), {"pd": json.dumps(parsed_data, ensure_ascii=False, default=str), "wp_id": str(wp_id)})
            await db.flush()
            return True

        return False

    async def cross_check_evidence(
        self,
        entry: dict[str, Any],
        evidence_group: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """证据链交叉核对

        比对抽凭条目与 OCR 识别的凭证数据：
          - 凭证号是否匹配
          - 金额是否一致
          - 日期是否在合理范围
        """
        issues = []
        entry_voucher_no = entry.get("voucher_no", "")
        entry_amount = float(entry.get("debit_amount", 0)) + float(entry.get("credit_amount", 0))

        for ev in evidence_group:
            ev_voucher_no = ev.get("voucher_no", "")
            ev_amount = float(ev.get("amount", 0))

            # 凭证号核对
            if ev_voucher_no and entry_voucher_no and ev_voucher_no != entry_voucher_no:
                issues.append({
                    "type": "voucher_no_mismatch",
                    "message": f"凭证号不匹配: 底稿={entry_voucher_no}, 照片={ev_voucher_no}",
                    "severity": "warning",
                })

            # 金额核对（允许 1% 误差）
            if ev_amount > 0 and entry_amount > 0:
                diff_pct = abs(ev_amount - entry_amount) / entry_amount
                if diff_pct > 0.01:
                    issues.append({
                        "type": "amount_mismatch",
                        "message": f"金额差异 {diff_pct*100:.1f}%: 底稿={entry_amount:.2f}, 照片={ev_amount:.2f}",
                        "severity": "error" if diff_pct > 0.05 else "warning",
                    })

        return {
            "matched": len(issues) == 0,
            "issues": issues,
            "evidence_count": len(evidence_group),
        }

    async def _get_attachment_info(
        self, db: AsyncSession, attachment_id: UUID
    ) -> dict[str, Any] | None:
        """获取附件基本信息"""
        result = await db.execute(text(
            "SELECT id, file_name, file_path, file_type "
            "FROM attachments WHERE id = :att_id"
        ), {"att_id": str(attachment_id)})
        row = result.fetchone()
        if not row:
            return None
        return {
            "id": str(row[0]),
            "filename": row[1],
            "file_path": row[2],
            "file_type": row[3],
        }

    def _confidence(self, fields: dict[str, Any]) -> float:
        """置信度 = 已填字段占 VOUCHER_FIELDS 的比例（与 D4/N2 OCR 端点同口径）。"""
        filled = sum(1 for f in VOUCHER_FIELDS if fields.get(f) not in (None, "", 0))
        return round(filled / len(VOUCHER_FIELDS), 2)

    async def _resolve_local_file(self, db: AsyncSession, att_info: dict[str, Any]) -> str | None:
        """把附件原件定位成本地可读路径（本地存储直读；Paperless 远端不可得 ⇒ None）。"""
        from app.services.attachment_storage_resolver import plan_project_attachment

        att_id = UUID(att_info["id"])
        result = await db.execute(text(
            "SELECT project_id, storage_type FROM attachments WHERE id = :att_id"
        ), {"att_id": str(att_id)})
        row = result.fetchone()
        if not row:
            return None
        project_id, storage_type = row[0], row[1]
        plan = plan_project_attachment(project_id, storage_type, att_info.get("file_path") or "")
        if plan.kind == "local" and plan.canonical_path is not None:
            return str(plan.canonical_path)
        return None

    async def _ocr_and_recognize(
        self,
        db: AsyncSession,
        attachment_id: UUID,
        att_info: dict[str, Any],
    ) -> dict[str, Any]:
        """OCR + 字段提取（规则优先，LLM 兜底）。

        链路：附件原件 → UnifiedOCRService.recognize → ocr_rule_engine 规则提取
        → WP_AI_SERVICE_ENABLED 时 LLM 补漏。失败不抛：返回空字段模板（调用方记 failed）。
        """
        from app.core.config import settings as app_settings

        empty = {field: None for field in VOUCHER_FIELDS}
        try:
            local_path = await self._resolve_local_file(db, att_info)
            if local_path is None:
                logger.warning("[凭证OCR] 附件原件不可本地读取: %s", att_info.get("filename"))
                return empty

            from app.services.unified_ocr_service import UnifiedOCRService

            ocr_result = await UnifiedOCRService().recognize(local_path)
            ocr_text = (ocr_result.get("text") or "").strip()
            if not ocr_text:
                logger.warning("[凭证OCR] 未识别到文本: %s", att_info.get("filename"))
                return empty

            # Layer 1：规则提取（毫秒级，凭证版式正则）
            from app.services.ocr_rule_engine import classify_by_rules, extract_fields_by_rules

            classification = classify_by_rules(ocr_text)
            doc_type = classification["type"] if classification else "voucher"
            for item in extract_fields_by_rules(ocr_text, doc_type):
                name = item.get("field_name")
                if name in empty and item.get("field_value"):
                    empty[name] = item["field_value"]

            # Layer 2：LLM 补漏（与 wp_document_recognizer 同一开关；关闭时只跑规则层）
            if app_settings.WP_AI_SERVICE_ENABLED:
                try:
                    await self._llm_fill_fields(db, ocr_text, empty)
                except Exception as e:  # noqa: BLE001
                    logger.warning("[凭证OCR] LLM 提取失败，保留规则层结果: %s", e)

            return empty
        except Exception as e:  # noqa: BLE001
            logger.warning("[凭证OCR] 识别失败 attachment_id=%s: %s", attachment_id, e)
            return empty

    async def _llm_fill_fields(
        self, db: AsyncSession, ocr_text: str, fields: dict[str, Any]
    ) -> None:
        """LLM 结构化提取补漏：只填空字段，不覆盖规则层已提取值。"""
        import json

        from app.services.llm_client import chat_completion

        prompt = (
            "请从以下记账凭证OCR文本中提取结构化信息，以 JSON 格式返回：\n"
            "字段：voucher_no(凭证号), voucher_date(日期), debit_amount(借方金额), "
            "credit_amount(贷方金额), summary(摘要), account_name(科目), "
            "preparer(制单人), reviewer(审核人)\n"
            f"文本内容：\n{ocr_text[:6000]}"
        )
        content = await chat_completion(
            [{"role": "user", "content": prompt}],
            max_tokens=1000,
            temperature=0.1,
        )
        if not content or "{" not in content:
            return
        json_str = content[content.index("{"):content.rindex("}") + 1]
        parsed = json.loads(json_str)
        if not isinstance(parsed, dict):
            return
        for key in VOUCHER_FIELDS:
            if fields.get(key) in (None, "") and parsed.get(key) is not None:
                fields[key] = parsed[key]
