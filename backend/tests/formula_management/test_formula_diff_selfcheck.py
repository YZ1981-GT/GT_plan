"""差异自检服务守卫（tmp_formula_review2/HANDOFF_3TASKS.md 任务 2 / #8）。

钉住三件事：
1. 服务对真实科目产出结构正确（code/meta_count/issues，issue 带 kind/id/detail）。
2. 判据复用骨架单一真源——人为构造「元数据有 id 但三集合都没登记」的科目，binding_missing 必报。
3. 措辞判据生效：REALTIME 理由含英文标识符 / 空理由 ⇒ realtime_reason；说明露英文 ⇒ source_identifier。
4. 端点契约：GET /api/formula-diff-selfcheck 登录可访、返回汇总结构。
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services import formula_diff_selfcheck as svc


# ── 1. 真实科目结构 ──────────────────────────────────────────────────────────

class TestRealSubjectShape:
    def test_d1_clean_or_wellformed(self):
        r = svc.selfcheck_subject("D1")
        assert r["code"] == "D1"
        assert isinstance(r["meta_count"], int)
        assert r["meta_count"] > 0
        for it in r["issues"]:
            assert set(it) == {"kind", "id", "detail"}
            assert it["kind"] in {"binding_missing", "realtime_stale", "realtime_reason", "source_identifier"}

    def test_unknown_subject_empty(self):
        r = svc.selfcheck_subject("ZZ9")
        assert r["meta_count"] == 0
        assert r["issues"] == []

    def test_selfcheck_all_aggregates(self):
        r = svc.selfcheck_all(["D1", "ZZ9"])
        assert r["total_subjects"] == 2
        assert r["total_issues"] == sum(len(s["issues"]) for s in r["subjects"])
        assert set(r["by_kind"]) <= {"binding_missing", "realtime_stale", "realtime_reason", "source_identifier"}


# ── 2. 判据复用骨架：构造缺口必报 binding_missing ─────────────────────────────

class TestBindingCompletenessViaSkeleton:
    def test_unregistered_id_reports_binding_missing(self, monkeypatch):
        """元数据有一个 id，但 bindings 三集合都没有它 ⇒ binding_completeness 必报。"""
        meta = [{"id": "XX-1.test", "formula": "1+1", "source": "测试", "sheets": ["XX-1"],
                 "file": "f.ts", "owner": "o", "symbol": None, "category": "计算"}]
        from app.services.formula_hub.formula_value_bindings import SubjectBindings
        sb = SubjectBindings(())  # 无值绑定、无勾稽、无 REALTIME
        monkeypatch.setattr(svc, "_load_subject_meta", lambda code: meta)
        monkeypatch.setattr(svc.formula_value_bindings, "subject_bindings", lambda code: sb)
        r = svc.selfcheck_subject("XX")
        kinds = [it["kind"] for it in r["issues"]]
        assert "binding_missing" in kinds

    def test_realtime_registered_satisfies(self, monkeypatch):
        """同一 id 登记进 REALTIME（带合规理由）⇒ 不再报 binding_missing。"""
        meta = [{"id": "XX-1.test", "formula": "1+1", "source": "测试", "sheets": ["XX-1"],
                 "file": "f.ts", "owner": "o", "symbol": None, "category": "计算"}]
        from app.services.formula_hub.formula_value_bindings import SubjectBindings
        sb = SubjectBindings((), realtime={"XX-1.test": "页面实时计算，无后端值来源"})
        monkeypatch.setattr(svc, "_load_subject_meta", lambda code: meta)
        monkeypatch.setattr(svc.formula_value_bindings, "subject_bindings", lambda code: sb)
        r = svc.selfcheck_subject("XX")
        assert not any(it["kind"] == "binding_missing" for it in r["issues"])


# ── 3. 措辞判据 ───────────────────────────────────────────────────────────────

class TestWordingProblems:
    def test_realtime_english_reason_reported(self):
        from app.services.formula_hub.formula_value_bindings import SubjectBindings
        problems = svc._sk.realtime_reason_problems({"XX-1.a": "use some calcEngine here"})
        assert problems, "英文标识符理由应被点名"

    def test_realtime_empty_reason_reported(self):
        problems = svc._sk.realtime_reason_problems({"XX-1.a": "   "})
        assert problems, "空理由应被点名"

    def test_source_identifier_english_reported(self):
        meta = [{"id": "XX-1.a", "source": "用 calcEngine 计算合计"}]
        problems = svc._sk.source_identifier_problems(meta)
        assert problems, "说明露英文标识符应被点名"


# ── 4. 端点契约 ───────────────────────────────────────────────────────────────

class TestEndpointContract:
    def _client(self):
        from app.deps import get_current_user
        from app.routers import formula_catalog
        from app.models.core import User
        api = FastAPI()
        api.include_router(formula_catalog.router)

        async def _override_user():
            return User(id="u1", username="t", email="t@t.com", role="auditor")  # type: ignore[arg-type]

        api.dependency_overrides[get_current_user] = _override_user
        return TestClient(api)

    def test_selfcheck_endpoint_returns_summary(self):
        c = self._client()
        resp = c.get("/api/formula-diff-selfcheck?subjects=D1")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total_subjects"] == 1
        assert "total_issues" in data and "by_kind" in data
        assert isinstance(data["subjects"], list)

    def test_selfcheck_endpoint_requires_login(self):
        from app.routers import formula_catalog
        api = FastAPI()
        api.include_router(formula_catalog.router)
        c = TestClient(api)
        resp = c.get("/api/formula-diff-selfcheck")
        assert resp.status_code in (401, 403), f"未登录应拒，实得 {resp.status_code}"