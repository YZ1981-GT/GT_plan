"""凭证影像证据提示（spec voucher-sampling-subject-rules R7.1~R7.3，ADR-9）。

- 一键抽凭目录涉及的全部底稿编码都声明「记账凭证 / 原始单据影像」（建议级）；目录新增底稿编码没声明即失败；
- 证据就绪度对抽凭样本逐笔缺影像给不阻断提示「抽凭 N 笔中 M 笔没有原始凭证影像」，状态仍是就绪；
- 签字前检查加「凭证影像（提示）」项，缺影像时 ``all_passed`` 不变；就绪面板的提示类目只给 warning、不影响 ready。
"""
from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio

from app.models.workpaper_models import SampledVoucher, SamplingRecord
from app.models.wp_optimization_models import EvidenceLink
from app.services.evidence_readiness import (
    VOUCHER_SAMPLES_MISSING,
    EvidenceReadinessService,
    ProjectEvidenceReadiness,
    WorkpaperEvidenceReadiness,
)
from app.services.voucher_sampling_batch_targets import BATCH_TARGETS
from app.services.workpaper_evidence_requirements import (
    RECOMMENDED,
    load_evidence_requirements_config_strict,
    requirement_key_for,
)
from tests.attachment_security_baseline._world import add_attachment, add_wp, sqlite_attachment_world
from tests.attachment_voucher_evidence._vk import vk


# ─── R7.1 / R7.3 声明守卫 ─────────────────────────────────────────────────────


def test_every_batch_target_declares_voucher_image():
    """一键抽凭目录新增底稿编码时，必须同时在证据声明里给它（或它命中的键）加凭证影像，级别为建议。"""
    cfg = load_evidence_requirements_config_strict()
    problems = []
    for code in sorted({t.wp_code for t in BATCH_TARGETS}):
        key = requirement_key_for(code, cfg)
        vouchers = [d for d in cfg.get(key or "", []) if d["type"] == "voucher"]
        if not vouchers:
            problems.append(f"{code}：没有凭证影像声明（命中键 {key}）")
        elif any(d["level"] != RECOMMENDED for d in vouchers):
            problems.append(f"{code}：凭证影像应为建议级（只提示）")
    assert problems == []


def test_voucher_declarations_never_required():
    """凭证类声明全部是建议级：只提示、不阻断签字、导出、归档（R7.2）。"""
    cfg = load_evidence_requirements_config_strict()
    levels = {d["level"] for decls in cfg.values() for d in decls if d["type"] == "voucher"}
    assert levels == {RECOMMENDED}


# ─── R7.2 底稿证据就绪提示 ────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def world(monkeypatch):
    async with sqlite_attachment_world(monkeypatch) as w:
        await w.db.run_sync(lambda s: [t.create(s.connection(), checkfirst=True)
                                       for t in (SampledVoucher.__table__, SamplingRecord.__table__)])
        yield w


async def _sample(world, wp, no):
    return await world._add(SampledVoucher(
        project_id=world.target.id, year=2025, voucher_no=no, voucher_date=date(2025, 1, 7),
        voucher_type="记", company_code="default", phase="final", working_paper_id=wp.id, batch_id=uuid.uuid4(),
    ))


async def _voucher_link(world, wp, no):
    who = await world.edit_member()
    att = await add_attachment(world, world.target, file_name=f"记-{no}.pdf", attachment_type="evidence")
    await world._add(EvidenceLink(wp_id=wp.id, attachment_id=att.id, evidence_type="voucher",
                                  voucher_key=vk(no), created_by=who.user.id))


async def test_sample_gap_is_a_non_blocking_hint(world):
    wp = await add_wp(world, world.target, wp_code="K1")   # 一键抽凭新声明的底稿编码
    for no in ("0001", "0002", "0003"):
        await _sample(world, wp, no)
    await _voucher_link(world, wp, "0001")

    result = await EvidenceReadinessService(world.db).evaluate_workpaper(wp.id)
    assert result.status == "ready" and result.missing_types == ()
    hints = [w for w in result.warnings if w["error_code"] == VOUCHER_SAMPLES_MISSING]
    assert [(h["message"], h["blocking"]) for h in hints] == [("抽凭 3 笔中 2 笔没有原始凭证影像", False)]

    project = await EvidenceReadinessService(world.db).evaluate_project(world.target.id)
    total, missing, rows = project.voucher_sample_gaps()
    assert (total, missing, [r.wp_id for r in rows]) == (3, 2, [wp.id])


async def test_no_hint_when_every_sample_has_image(world):
    wp = await add_wp(world, world.target, wp_code="G7")
    await _sample(world, wp, "0001")
    await _voucher_link(world, wp, "0001")
    result = await EvidenceReadinessService(world.db).evaluate_workpaper(wp.id)
    assert result.status == "ready"
    assert not [w for w in result.warnings if w["error_code"] == VOUCHER_SAMPLES_MISSING]


# ─── R7.2 签字前检查：提示项不计入 all_passed ─────────────────────────────────


def _gap_evidence(missing: int) -> ProjectEvidenceReadiness:
    pid = uuid.uuid4()
    samples = {"total": 5, "with_evidence": 5 - missing, "missing": missing, "missing_items": [], "truncated": False}
    req = {"type": "voucher", "label": "记账凭证/原始单据影像", "level": RECOMMENDED, "satisfied": True,
           "samples": samples, "waiver": None, "blocking": False}
    warnings = ({"error_code": VOUCHER_SAMPLES_MISSING, "message": f"抽凭 5 笔中 {missing} 笔没有原始凭证影像",
                 "total": 5, "missing": missing, "blocking": False},) if missing else ()
    wp = WorkpaperEvidenceReadiness(wp_id=uuid.uuid4(), project_id=pid, wp_code="K1", status="ready",
                                    requirements=(req,), warnings=warnings)
    return ProjectEvidenceReadiness(project_id=pid, status="ready", workpapers=(wp,), counts={"ready": 1})


def _scalar_db(*values):
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[SimpleNamespace(scalar=lambda v=v: v) for v in values])
    return db


@pytest.mark.parametrize("missing", [0, 2])
async def test_workpaper_readiness_hint_does_not_change_all_passed(monkeypatch, missing):
    from app.services.partner_service import SignReadinessService

    evidence = _gap_evidence(missing)

    async def fake_project(self, project_id):
        return evidence

    monkeypatch.setattr(EvidenceReadinessService, "evaluate_project", fake_project)
    # 总数 1、已复核 1、QC 阻断 0、说明为空 0、不一致 0 ⇒ 前五项全部通过
    got = await SignReadinessService(_scalar_db(1, 1, 0, 0, 0)).check_workpaper_readiness(evidence.project_id)
    hint = next(c for c in got["checks"] if c["check_name"] == "凭证影像（提示）")
    assert got["all_passed"] is True
    assert (hint["passed"], hint["severity"], hint["hint_only"]) == (missing == 0, "warning", True)
    assert hint["detail"] == ("抽凭 5 笔均有原始凭证影像" if missing == 0 else "抽凭 5 笔中 2 笔没有原始凭证影像")


def test_sign_readiness_hint_group_is_warning_and_keeps_ready():
    from app.services.readiness_facade import build_readiness_response
    from app.services.voucher_image_hint import CATEGORY_ID, sign_readiness_findings

    findings = sign_readiness_findings(_gap_evidence(2))
    gate = SimpleNamespace(hit_rules=[], decision="allow", trace_id="t")
    plain = build_readiness_response(gate_type="sign_off", gate_result=gate, extra_findings={},
                                     gate_eval_id="e", expires_at_iso="x")
    got = build_readiness_response(gate_type="sign_off", gate_result=gate,
                                   extra_findings={CATEGORY_ID: findings}, gate_eval_id="e", expires_at_iso="x")
    group = next(g for g in got["groups"] if g["id"] == CATEGORY_ID)
    assert (got["ready"], group["name"], group["status"]) == (True, "凭证影像（提示）", "warning")
    assert [f["message"] for f in group["findings"]] == [
        "抽凭 5 笔中 2 笔没有原始凭证影像", "K1：抽凭 5 笔中 2 笔没有原始凭证影像",
    ]
    assert {f["severity"] for f in group["findings"]} == {"warning"}
    assert got["checks"] == plain["checks"]           # legacy 11 项不变
    assert not [g for g in plain["groups"] if g["id"] == CATEGORY_ID]   # 没缺口不出现该类目
    assert sign_readiness_findings(_gap_evidence(0)) == []
