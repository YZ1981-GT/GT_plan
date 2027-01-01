"""项目级公式健康度服务测试（spec: formula-management-deep-optimization · R2）。

验证 compute_health 各维度聚合逻辑。使用 SQLite 内存库测试核心聚合，
PG 特定行为（如 JSONB）不在此测试范围。
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest

from app.services.formula_health_service import compute_health


@pytest.fixture
def project_id():
    return uuid.uuid4()


class TestPushCoverage:
    """维度 1：推送覆盖率（纯函数，不碰 DB）。"""

    def test_returns_dict_with_percentage(self):
        from app.services.formula_health_service import _push_coverage
        result = _push_coverage()
        assert isinstance(result, dict)
        assert "percentage" in result
        assert "cycles" in result

    def test_percentage_is_numeric(self):
        from app.services.formula_health_service import _push_coverage
        result = _push_coverage()
        assert isinstance(result["percentage"], (int, float))


class TestComputeHealthStructure:
    """compute_health 返回结构验证（mock DB 避免真实连接）。"""

    @pytest.mark.asyncio
    async def test_returns_six_dimensions(self, project_id, monkeypatch):
        """返回的 dict 包含全部六个维度键。"""
        from app.services import formula_health_service as service
        monkeypatch.setattr(service, "_consistency_gate_stats", AsyncMock(return_value={"available": False}))
        db = AsyncMock()
        # mock 所有查询返回空结果
        db.execute = AsyncMock(return_value=_MockResult(None))

        result = await compute_health(db, project_id, 2025)

        assert "push_coverage" in result
        assert "push_success_rate" in result
        assert "formula_config_rate" in result
        assert "pending_conflicts" in result
        assert "cross_check_pass_rate" in result
        assert "consistency_gate_summary" in result
        assert "stale_ratio" in result

    @pytest.mark.asyncio
    async def test_project_id_and_year_in_result(self, project_id, monkeypatch):
        from app.services import formula_health_service as service
        monkeypatch.setattr(service, "_consistency_gate_stats", AsyncMock(return_value={"available": False}))
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_MockResult(None))

        result = await compute_health(db, project_id, 2025)

        assert result["project_id"] == str(project_id)
        assert result["year"] == 2025

    @pytest.mark.asyncio
    async def test_graceful_on_db_error(self, project_id, monkeypatch):
        """DB 查询出错时各维度返回安全默认值，不抛异常。"""
        from app.services import formula_health_service as service
        monkeypatch.setattr(service, "_consistency_gate_stats", AsyncMock(return_value={"available": False}))
        db = AsyncMock()
        db.execute = AsyncMock(side_effect=Exception("DB down"))

        result = await compute_health(db, project_id, 2025)

        # 各维度应该有默认值，不抛异常
        assert result["push_success_rate"].get("has_run") is False or "error" in result["push_success_rate"]
        # 配置率读取失败必须标记不可用，不能把查询错误伪装成 0% 覆盖率。
        assert result["formula_config_rate"]["available"] is False
        assert result["formula_config_rate"]["coverage_rate"] is None
        assert result["formula_config_rate"]["error"] == "FORMULA_CONFIG_COVERAGE_UNAVAILABLE"
        assert result["pending_conflicts"].get("pending", 0) == 0


class TestPendingCount:
    """维度 4：冲突待确认数。"""

    @pytest.mark.asyncio
    async def test_zero_when_no_pending(self, project_id):
        from app.services.formula_health_service import _pending_count
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_MockScalar(0))

        result = await _pending_count(db, project_id)
        assert result["pending"] == 0

    @pytest.mark.asyncio
    async def test_nonzero_when_pending(self, project_id):
        from app.services.formula_health_service import _pending_count
        db = AsyncMock()
        db.execute = AsyncMock(return_value=_MockScalar(5))

        result = await _pending_count(db, project_id)
        assert result["pending"] == 5


class TestConfigCoverage:
    """维度 3：公式配置率。"""

    @pytest.mark.asyncio
    async def test_zero_when_no_rows(self, project_id, monkeypatch):
        from app.services import report_config_service
        from app.services.formula_settings import effective_report
        from app.services.formula_health_service import _config_coverage

        async def standard(_db, _project_id):
            return "enterprise"

        async def no_rows(*args, **kwargs):
            return []

        monkeypatch.setattr(
            report_config_service.ReportConfigService,
            "resolve_applicable_standard",
            staticmethod(standard),
        )
        monkeypatch.setattr(effective_report, "load_effective_report_configs", no_rows)

        result = await _config_coverage(object(), project_id, 2025)
        assert result["available"] is True
        assert result["total_rows"] == 0
        assert result["coverage_rate"] == 0


# ── 辅助 mock ──

class _MockResult:
    def __init__(self, value):
        self._value = value

    def scalars(self):
        return self

    def first(self):
        return self._value

    def all(self):
        return [] if self._value is None else [self._value]

    def scalar(self):
        return self._value


class _MockScalar:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class TestConsistencyExecutionSummary:
    def test_five_states_project_to_execution_counts(self):
        from types import SimpleNamespace
        from app.services.consistency_gate._models import execution_summary

        checks = [
            SimpleNamespace(status="passed", passed=True),
            SimpleNamespace(status="failed", passed=False),
            SimpleNamespace(status="not_executed", passed=False),
            SimpleNamespace(status="not_applicable", passed=False),
            SimpleNamespace(status="error", passed=False),
        ]
        summary = execution_summary(checks)
        assert summary["executed"] == 2
        assert summary["not_executed"] == 1
        assert summary["unavailable"] == 1
        assert summary["not_applicable"] == 1
        assert summary["pass_rate"] == 50.0
        assert summary["execution_rate"] == 50.0

    def test_no_executed_checks_has_no_pass_rate(self):
        from types import SimpleNamespace
        from app.services.consistency_gate._models import execution_summary

        summary = execution_summary([SimpleNamespace(status="not_applicable", passed=False)])
        assert summary["executed"] == 0
        assert summary["pass_rate"] is None
        assert summary["execution_rate"] is None


class TestConsistencyGateStatsSource:
    """R6：健康度的门禁统计取看板「数据一致性」卡片同一服务（含调整额一项），两处计数口径一致。"""

    @pytest.mark.asyncio
    async def test_uses_dashboard_card_service(self, project_id, monkeypatch):
        from app.services import consistency_check_service as ccs
        from app.services import formula_health_service as service

        summary = {"available": True, "counts": {"passed": 3}, "executed": 3}
        calls = []

        async def fake_full_chain(self, pid, year):
            calls.append((pid, year))
            return {"execution_summary": summary, "checks": []}

        monkeypatch.setattr(ccs.ConsistencyCheckService, "check_full_chain", fake_full_chain)
        assert await service._consistency_gate_stats(AsyncMock(), project_id, 2025) == summary
        assert calls == [(project_id, 2025)]

    @pytest.mark.asyncio
    async def test_failure_is_unavailable_not_passed(self, project_id, monkeypatch):
        from app.services import consistency_check_service as ccs
        from app.services import formula_health_service as service

        async def boom(self, pid, year):
            raise RuntimeError("gate down")

        monkeypatch.setattr(ccs.ConsistencyCheckService, "check_full_chain", boom)
        got = await service._consistency_gate_stats(AsyncMock(), project_id, 2025)
        assert got["available"] is False and got["executed"] == 0 and got["pass_rate"] is None
