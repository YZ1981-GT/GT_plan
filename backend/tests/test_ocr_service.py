"""
OCR Service Unit Tests — Task 24.2
Test OCR service methods with mocked OCR responses.
Test document type detection and field extraction from different document types.

Requirements: 2.1-2.7
收口更新（spec ocr-unified-source-closure 任务 4）：像素识别一律经统一路由，
mock 目标从 `_get_ocr_engine` 改为 `UnifiedOCRService.recognize`。
"""

import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from decimal import Decimal
from uuid import uuid4

from app.services.ocr_service_v2 import OCRService, _extract_text_from_result
from app.models.ai_models import DocumentType, RecognitionStatus, MatchResult


@pytest.fixture
def mock_db_session():
    """Mock AsyncSession that never hits the real database."""
    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.refresh = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    return session


class TestOCRServiceRecognize:
    """Test OCRService.recognize_single()（统一路由收口后）"""

    @pytest.mark.asyncio
    async def test_recognize_single_success(self, mock_db_session, tmp_path):
        """Successful OCR recognition returns items and full text."""
        service = OCRService(mock_db_session)

        # 图像文件走提取管线的 image 分支 → ocr_call → UnifiedOCRService.recognize
        fake_img = tmp_path / "invoice.jpg"
        fake_img.write_bytes(b"\xff\xd8\xff fake jpeg")

        mock_result = {"text": "发票号码: 123456\n金额: ¥10,000.00", "engine": "paddle"}
        with patch(
            "app.services.unified_ocr_service.UnifiedOCRService.recognize",
            new=AsyncMock(return_value=mock_result),
        ) as mock_recognize:
            result = await service.recognize_single(str(fake_img))

        assert result["success"] is True
        assert result["method"] == "ocr"
        assert "items" in result
        assert "full_text" in result
        assert "stats" in result
        assert result["stats"]["total_lines"] == 2
        assert result["stats"]["avg_confidence"] > 0
        mock_recognize.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_recognize_single_empty_image(self, mock_db_session, tmp_path):
        """OCR 未识别出文字 = 如实失败（提取管线需求 2.3，不假成功）。"""
        service = OCRService(mock_db_session)

        fake_img = tmp_path / "empty.jpg"
        fake_img.write_bytes(b"\xff\xd8\xff fake jpeg")

        with patch(
            "app.services.unified_ocr_service.UnifiedOCRService.recognize",
            new=AsyncMock(return_value={"text": "", "engine": "paddle"}),
        ):
            result = await service.recognize_single(str(fake_img))

        assert result["success"] is False
        assert result["error"]
        assert result["items"] == []

    @pytest.mark.asyncio
    async def test_recognize_single_failure(self, mock_db_session, tmp_path):
        """OCR failure returns success=False with error."""
        service = OCRService(mock_db_session)

        fake_img = tmp_path / "corrupt.jpg"
        fake_img.write_bytes(b"not an image at all")

        with patch(
            "app.services.unified_ocr_service.UnifiedOCRService.recognize",
            new=AsyncMock(side_effect=Exception("Image read error")),
        ):
            result = await service.recognize_single(str(fake_img))

        assert result["success"] is False
        assert "error" in result

    @pytest.mark.asyncio
    async def test_recognize_single_pdf_text_layer(self, mock_db_session, tmp_path):
        """PDF 文本层直读（script 路径），不触发 OCR。"""
        fitz = pytest.importorskip("fitz")
        service = OCRService(mock_db_session)

        pdf_path = tmp_path / "text_layer.pdf"
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 72), "增值税专用发票\n金额: 1000.00\n税额: 130.00")
        doc.save(str(pdf_path))
        doc.close()

        with patch(
            "app.services.unified_ocr_service.UnifiedOCRService.recognize",
            new=AsyncMock(side_effect=AssertionError("文本层 PDF 不应触发 OCR")),
        ):
            result = await service.recognize_single(str(pdf_path))

        assert result["success"] is True
        assert result["method"] == "script"
        assert "1000.00" in result["raw_text"]


class TestOCRServiceClassify:
    """Test OCRService.classify_document()"""

    @pytest.mark.asyncio
    async def test_classify_sales_invoice(self, mock_db_session):
        """Classifies sales invoice correctly."""
        service = OCRService(mock_db_session)

        ocr_text = (
            "增值税发票\n销售方: A公司\n购买方: B公司\n"
            "金额: 10,000.00元\n税额: 1,300.00元\n"
            "价税合计: 11,300.00元"
        )

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_model.model_name = "qwen2.5:7b"
            mock_active.return_value = mock_model
            mock_chat.return_value = "sales_invoice"

            result = await service.classify_document(ocr_text)

        assert result == "sales_invoice"

    @pytest.mark.asyncio
    async def test_classify_purchase_invoice(self, mock_db_session):
        """Classifies purchase invoice correctly."""
        service = OCRService(mock_db_session)

        ocr_text = (
            "增值税专用发票\n销售方: 供应商公司\n购买方: 客户公司\n"
            "金额: 50,000.00元\n税额: 6,500.00元"
        )

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model
            mock_chat.return_value = "purchase_invoice"

            result = await service.classify_document(ocr_text)

        assert result == "purchase_invoice"

    @pytest.mark.asyncio
    async def test_classify_bank_receipt(self, mock_db_session):
        """Classifies bank receipt correctly."""
        service = OCRService(mock_db_session)

        ocr_text = (
            "银行收款回单\n收款人: ABC公司\n"
            "付款人: XYZ公司\n交易金额: 100,000.00元\n"
            "摘要: 货款"
        )

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model
            mock_chat.return_value = "bank_receipt"

            result = await service.classify_document(ocr_text)

        assert result == "bank_receipt"

    @pytest.mark.asyncio
    async def test_classify_empty_text_defaults_to_other(self, mock_db_session):
        """Empty OCR text defaults to 'other' type."""
        service = OCRService(mock_db_session)

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model

            result = await service.classify_document("")

        assert result == "other"

    @pytest.mark.asyncio
    async def test_classify_unknown_defaults_to_other(self, mock_db_session):
        """LLM returns unknown type defaults to 'other'."""
        service = OCRService(mock_db_session)

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model
            mock_chat.return_value = "some_random_type"

            result = await service.classify_document("random text that doesn't match")

        assert result == "other"


class TestOCRServiceFieldExtraction:
    """Test OCRService.extract_fields()"""

    @pytest.mark.asyncio
    async def test_extract_fields_sales_invoice(self, mock_db_session):
        """Extracts structured fields from sales invoice."""
        service = OCRService(mock_db_session)

        ocr_text = (
            "发票号码: FP12345678\n"
            "购买方: ABC科技有限公司\n"
            "金额: 100,000.00\n"
            "税额: 13,000.00\n"
            "开票日期: 2024-01-15"
        )

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model
            mock_chat.return_value = (
                '[{"field_name":"invoice_no","field_value":"FP12345678","confidence":0.98},'
                '{"field_name":"buyer_name","field_value":"ABC科技有限公司","confidence":0.95},'
                '{"field_name":"amount","field_value":"100000.00","confidence":0.92},'
                '{"field_name":"seller_name","field_value":"某销售方","confidence":0.90},'
                '{"field_name":"tax_id","field_value":"91310000MA1FL0000X","confidence":0.90}]'
            )

            result = await service.extract_fields(ocr_text, "sales_invoice")

        # 先走规则层（ocr_rule_engine），LLM 只补清单内规则没取到的字段，结果按清单顺序（G10 口径，
        # 清单见 ocr_document_fields）。规则层取到 开票日期 / 购买方 / 金额 / 税额，并算出价税合计 total；
        # 发票号码 FP12345678 带字母前缀规则层不认 ⇒ 由 LLM 补；销售方在清单内 ⇒ LLM 补的并入；
        # LLM 重复给出的 buyer_name / amount 不得再并入，清单外的 tax_id 也不得并入
        assert [(f["field_name"], f["method"]) for f in result] == [
            ("invoice_no", "llm"), ("invoice_date", "rule"), ("buyer_name", "rule"),
            ("seller_name", "llm"), ("amount", "rule"), ("tax_amount", "rule"),
            ("total", "rule_computed"),
        ]
        by_name = {f["field_name"]: f for f in result}
        assert by_name["invoice_no"]["field_value"] == "FP12345678"
        assert by_name["invoice_no"]["confidence_score"] == 0.98
        assert by_name["buyer_name"]["field_value"] == "ABC科技有限公司"
        assert by_name["amount"]["field_value"] == "100000.00"
        assert by_name["total"]["field_value"] == "113000.00"
        # 只向 LLM 要清单内缺失的三个字段
        system_prompt = mock_chat.await_args.kwargs["messages"][0]["content"]
        assert "【待提取字段】invoice_no, seller_name, goods_name" in system_prompt

    @pytest.mark.asyncio
    async def test_extract_fields_bank_receipt(self, mock_db_session):
        """Extracts structured fields from bank receipt."""
        service = OCRService(mock_db_session)

        ocr_text = (
            "交易日期: 2024-01-20\n"
            "对方户名: XYZ公司\n"
            "交易金额: 50,000.00元\n"
            "摘要: 货款"
        )

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model
            mock_chat.return_value = (
                '[{"field_name":"transaction_date","field_value":"2024-01-20","confidence":0.99},'
                '{"field_name":"counterparty_name","field_value":"XYZ公司","confidence":0.97},'
                '{"field_name":"amount","field_value":"50000.00","confidence":0.93}]'
            )

            result = await service.extract_fields(ocr_text, "bank_receipt")

        # 规则层取到交易日期 / 对方户名 / 金额 / 摘要；通用发票正则由「日期」误抓的 invoice_date
        # 不在银行回单清单内 ⇒ 不输出（G10 口径）。LLM 回来的三个字段规则层都已有 ⇒ 一个都不并入
        assert [(f["field_name"], f["method"]) for f in result] == [
            ("transaction_date", "rule"), ("counterparty_name", "rule"),
            ("amount", "rule"), ("summary", "rule"),
        ]
        values = {f["field_name"]: f["field_value"] for f in result}
        assert values == {
            "transaction_date": "2024-01-20", "counterparty_name": "XYZ公司",
            "amount": "50000.00", "summary": "货款",
        }
        system_prompt = mock_chat.await_args.kwargs["messages"][0]["content"]
        assert "【待提取字段】payer_name, payee_name, transaction_type" in system_prompt

    @pytest.mark.asyncio
    async def test_extract_fields_two_party_bank_receipt_does_not_guess_counterparty(self, mock_db_session):
        """票面只有付款人 / 收款人：两方照取，counterparty_name 不从中猜（收款回单的收款人是本单位）。"""
        service = OCRService(mock_db_session)
        ocr_text = (
            "中国工商银行电子回单\n交易日期：2025年2月20日\n付款人：深圳制造有限公司\n"
            "收款人：上海贸易有限公司\n交易金额：100,000.00\n用途：货款"
        )
        with patch.object(service.ai, "get_active_model", new_callable=AsyncMock), patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock, return_value="[]"
        ):
            result = await service.extract_fields(ocr_text, "bank_receipt")

        assert {f["field_name"]: f["field_value"] for f in result} == {
            "transaction_date": "2025-02-20", "payer_name": "深圳制造有限公司",
            "payee_name": "上海贸易有限公司", "amount": "100000.00", "summary": "货款",
        }

    @pytest.mark.asyncio
    async def test_extract_fields_rule_only_type_is_not_empty(self, mock_db_session):
        """住宿发票只由规则分类器给出；原先不在字段表里 ⇒ 结果恒为空。"""
        service = OCRService(mock_db_session)
        ocr_text = "如家商务酒店\n入住日期：2025年3月1日\n离店日期：2025-03-03\n住宿天数：2\n房费：¥1,200.00"
        with patch.object(service.ai, "get_active_model", new_callable=AsyncMock), patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock, return_value="[]"
        ):
            result = await service.extract_fields(ocr_text, "accommodation_receipt")

        assert [(f["field_name"], f["field_value"]) for f in result] == [
            ("hotel_name", "如家商务酒店"), ("check_in", "2025-03-01"), ("check_out", "2025-03-03"),
            ("nights", "2"), ("amount", "1200.00"),
        ]

    @pytest.mark.asyncio
    async def test_extract_fields_invalid_json_fallback(self, mock_db_session):
        """Invalid LLM response returns empty list gracefully."""
        service = OCRService(mock_db_session)

        with patch.object(
            service.ai, "get_active_model", new_callable=AsyncMock
        ) as mock_active, patch.object(
            service.ai, "chat_completion", new_callable=AsyncMock
        ) as mock_chat:
            mock_model = MagicMock()
            mock_active.return_value = mock_model
            mock_chat.return_value = "This is not JSON output"

            result = await service.extract_fields("some text", "sales_invoice")

        assert result == []

    @pytest.mark.asyncio
    async def test_extract_fields_empty_doc_type(self, mock_db_session):
        """Unknown document type returns empty fields list."""
        service = OCRService(mock_db_session)

        result = await service.extract_fields("some text", "unknown_type")

        assert result == []


class TestOCRServiceBatch:
    """Test OCRService.batch_recognize() and get_task_status()"""

    @pytest.mark.asyncio
    async def test_batch_recognize_returns_task_id(self, mock_db_session):
        """batch_recognize returns a task_id string."""
        service = OCRService(mock_db_session)

        file_paths = ["/path/to/doc1.jpg", "/path/to/doc2.jpg"]

        with patch(
            "app.services.ocr_service_v2._batch_recognize_sync"
        ) as mock_sync, patch(
            "asyncio.get_event_loop"
        ) as mock_loop:
            mock_loop.return_value.run_in_executor = AsyncMock()

            task_id = await service.batch_recognize(
                project_id=uuid4(),
                file_paths=file_paths,
                user_id=uuid4(),
            )

        assert isinstance(task_id, str)
        assert len(task_id) > 0

    @pytest.mark.asyncio
    async def test_get_task_status_pending(self, mock_db_session):
        """get_task_status returns correct status for pending task."""
        service = OCRService(mock_db_session)

        # Manually insert a task
        from app.services.ocr_service_v2 import _task_status

        task_id = "test-task-123"
        _task_status[task_id] = {
            "status": "pending",
            "total": 5,
            "processed": 0,
            "failed": 0,
            "errors": [],
        }

        result = await service.get_task_status(task_id)

        assert result["status"] == "pending"
        assert result["total"] == 5

    @pytest.mark.asyncio
    async def test_get_task_status_not_found(self, mock_db_session):
        """get_task_status returns not_found for unknown task."""
        service = OCRService(mock_db_session)

        result = await service.get_task_status("nonexistent-task-id")

        assert result["status"] == "not_found"


class TestExtractTextFromResult:
    """Test the _extract_text_from_result helper（统一路由结果形态）"""

    def test_extract_text_from_result_normal(self):
        """UnifiedOCRService result dict splits lines into items."""
        unified_result = {
            "text": "发票号: 123\n金额: 1000",
            "engine": "paddle",
            "regions": [
                {"text": "发票号: 123", "confidence": 0.95},
                {"text": "金额: 1000", "confidence": 0.92},
            ],
        }

        items = _extract_text_from_result(unified_result)

        assert len(items) == 2
        assert items[0]["text"] == "发票号: 123"
        assert items[1]["text"] == "金额: 1000"
        assert all(i["confidence"] == 0.9 for i in items)

    def test_extract_text_from_result_empty(self):
        """Empty result returns empty list."""
        assert _extract_text_from_result(None) == []
        assert _extract_text_from_result({}) == []
        assert _extract_text_from_result({"text": ""}) == []

    def test_extract_text_from_result_malformed(self):
        """Blank lines are skipped; plain string input still works."""
        assert _extract_text_from_result({"text": "  \n\n x \n"}) == [
            {"text": "x", "confidence": 0.9}
        ]
        assert _extract_text_from_result("一行文本") == [
            {"text": "一行文本", "confidence": 0.9}
        ]


class TestDocumentTypeMapping:
    """Test document type mapping constants"""

    def test_document_field_rules_has_all_types(self):
        """DOCUMENT_FIELD_RULES has entries for all 12 types."""
        service = OCRService.__new__(OCRService)

        expected_types = [
            "sales_invoice",
            "purchase_invoice",
            "bank_receipt",
            "bank_statement",
            "outbound_order",
            "inbound_order",
            "logistics_order",
            "voucher",
            "tax_return",
            "contract",
            "bank_reconciliation",
            "other",
        ]

        for doc_type in expected_types:
            assert doc_type in service.DOCUMENT_FIELD_RULES

    def test_document_type_labels_has_all_types(self):
        """DOCUMENT_TYPE_LABELS has Chinese labels for all types."""
        service = OCRService.__new__(OCRService)

        assert service.DOCUMENT_TYPE_LABELS["sales_invoice"] == "销售发票"
        assert service.DOCUMENT_TYPE_LABELS["purchase_invoice"] == "采购发票"
        assert service.DOCUMENT_TYPE_LABELS["bank_receipt"] == "银行收付款回单"
        assert service.DOCUMENT_TYPE_LABELS["bank_statement"] == "银行对账单"
        assert service.DOCUMENT_TYPE_LABELS["contract"] == "合同协议"
        assert service.DOCUMENT_TYPE_LABELS["other"] == "其他单据"


class TestProcessImageBytes:
    """Test the standalone process_image_bytes function（统一路由收口后）"""

    @pytest.mark.asyncio
    async def test_process_image_bytes_success(self):
        """process_image_bytes returns OCR result for image bytes."""
        with patch(
            "app.services.unified_ocr_service.UnifiedOCRService.recognize",
            new=AsyncMock(
                return_value={"text": "测试文本", "engine": "paddle", "regions": []}
            ),
        ):
            from app.services.ocr_service_v2 import process_image_bytes

            result = await process_image_bytes(
                b"fake_image_bytes", ocr_type="测试"
            )

        assert result["success"] is True
        assert "items" in result
        assert "stats" in result
        assert result["full_text"] == "测试文本"

    @pytest.mark.asyncio
    async def test_process_image_bytes_failure(self):
        """process_image_bytes handles failure gracefully."""
        from app.services.ocr_service_v2 import process_image_bytes

        with patch(
            "app.services.unified_ocr_service.UnifiedOCRService.recognize",
            new=AsyncMock(side_effect=Exception("decode error")),
        ):
            result = await process_image_bytes(b"bad_bytes")

        assert result["success"] is False
        assert "error" in result
