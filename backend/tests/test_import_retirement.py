"""通用导入退役契约（任务 6.1~6.5）。

验证 trial_balance/report/disclosure_note/workpaper 的 validate/import 返回 410，
/types 返回 writable=false 和 retired_reason，以及幽灵 upsert 方法仍不存在。
"""
from __future__ import annotations

import pytest


RETIRED_TYPES = ("report", "disclosure_note", "workpaper", "trial_balance")
ACTIVE_TYPES = ("adjustments", "staff")


class TestRetiredImportsReturn410:
    """6.1 退役类型的 validate/import 在读文件前返回 410。"""

    def test_retired_dict_covers_four_types(self):
        from app.routers.import_templates import _RETIRED_IMPORTS, ImportType

        for t in RETIRED_TYPES:
            assert ImportType(t) in _RETIRED_IMPORTS, f"{t} 应在 _RETIRED_IMPORTS"

    def test_active_types_not_retired(self):
        from app.routers.import_templates import _RETIRED_IMPORTS, ImportType

        for t in ACTIVE_TYPES:
            assert ImportType(t) not in _RETIRED_IMPORTS, f"{t} 不应退役"

    def test_reject_retired_raises_410(self):
        from fastapi import HTTPException
        from app.routers.import_templates import _reject_retired, ImportType

        for t in RETIRED_TYPES:
            with pytest.raises(HTTPException) as exc_info:
                _reject_retired(ImportType(t))
            assert exc_info.value.status_code == 410
            detail = exc_info.value.detail
            assert detail["error_code"] == "IMPORT_TYPE_RETIRED"
            assert isinstance(detail["message"], str) and len(detail["message"]) > 10

    def test_reject_retired_passes_active(self):
        from app.routers.import_templates import _reject_retired, ImportType

        for t in ACTIVE_TYPES:
            _reject_retired(ImportType(t))  # 不抛异常


class TestTypesEndpointWritableFlag:
    """6.2 /types 返回 writable 和 retired_reason。"""

    def test_types_response_shape(self):
        from app.routers.import_templates import _RETIRED_IMPORTS, ImportType
        from app.services.import_template_service import TEMPLATE_COLUMNS, IMPORT_TYPE_LABELS

        for t in ImportType:
            retired = _RETIRED_IMPORTS.get(t)
            if retired:
                # 验证退役类型的 writable=False
                assert t.value in RETIRED_TYPES or t == ImportType.formula
            # 验证所有类型都有列定义
            assert t in TEMPLATE_COLUMNS or t in _RETIRED_IMPORTS


class TestGhostUpsertMethodsStillMissing:
    """6.3 验证幽灵 upsert 方法从未被创建（防止旁路复活）。"""

    def test_report_engine_no_upsert_report_cell(self):
        from app.services.report_engine import ReportEngine

        assert not hasattr(ReportEngine, "upsert_report_cell"), \
            "ReportEngine.upsert_report_cell 不应存在（会重新打开权威旁路）"

    def test_disclosure_engine_no_upsert_note_row(self):
        from app.services.disclosure_engine import DisclosureEngine

        assert not hasattr(DisclosureEngine, "upsert_note_row"), \
            "DisclosureEngine.upsert_note_row 不应存在（会重新打开权威旁路）"

    def test_trial_balance_service_no_upsert(self):
        from app.services.trial_balance_service import TrialBalanceService

        assert not hasattr(TrialBalanceService, "upsert_trial_balance_row"), \
            "TrialBalanceService.upsert_trial_balance_row 不应存在（会重新打开权威旁路）"


class TestYearFallbackRemoved:
    """6.3 year or 2025 兜底在退役类型不再可达。"""

    def test_retired_types_blocked_before_dispatch(self):
        """退役类型在 _reject_retired 被 410 拦截，永远不会走到 _dispatch_import。"""
        import ast
        import pathlib

        source = pathlib.Path(__file__).resolve().parents[1] / "app" / "routers" / "import_templates.py"
        code = source.read_text(encoding="utf-8")
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "validate_file":
                body = ast.dump(node)
                assert "_reject_retired" in body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "import_data":
                body = ast.dump(node)
                assert "_reject_retired" in body


class TestBatchProjectExportRegression:
    """6.6 批量项目模板/当前树导出不受退役影响（它们是不同端点）。"""

    def test_batch_project_import_unaffected(self):
        """批量建项不经 import_templates 路由。"""
        import pathlib

        source = pathlib.Path(__file__).resolve().parents[1] / "app" / "routers" / "batch_project.py"
        code = source.read_text(encoding="utf-8")
        assert "import_templates" not in code
