"""Evidence 产物完整性校验的换行容差（2026-12-01）。

背景：`app.security.evidence_manifest` 把产物的 `sha256` / `size` 记成**录制那台机器的字节**。
产物都是文本（json / txt / xml / md），仓库 blob 存 LF、Windows 工作树检出成 CRLF ⇒ 在 Windows 上
录制的记录值在 Linux 检出上恒不相符。实测归档 spec 的 manifest 有 43 个产物、29 个只差换行，
`python -m app.security.evidence_manifest` 在 CI（Linux）上恒报 58 个问题 —— 这是结构性永假门禁，
不是真实完整性信号。

这里钉死修复后的口径两侧，防止「容差」被放大成「任何改动都放过」：
  1. 只差换行（LF ↔ CRLF）→ 通过；
  2. 实质内容改一个字节 → 必须打红；
  3. `size` 被改成别的形态的值（哈希对、尺寸错）→ 必须打红（不许半匹配）；
  4. 完整性判据与 `completion_guard` 共用同一函数（两处不许各写一套口径）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.security import completion_guard as cg
from app.security import evidence_manifest as em


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _seed_spec(tmp_path: Path, artifact_bytes: bytes) -> tuple[Path, Path, dict]:
    """造一个最小 spec 目录：一个产物 + 一份按 **LF 字节** 记录的 manifest。"""
    spec_dir = tmp_path / "spec"
    (spec_dir / "evidence" / "artifacts").mkdir(parents=True)
    artifact = spec_dir / "evidence" / "artifacts" / "report.json"
    artifact.write_bytes(artifact_bytes)
    lf = artifact_bytes.replace(b"\r\n", b"\n")
    manifest_path = spec_dir / "evidence" / "manifest.json"
    manifest = {
        "spec": "eol-probe",
        "schema_version": em.SCHEMA_VERSION,
        "created_at": "2026-12-01T00:00:00+00:00",
        "runs": [
            {
                "run_id": "1-0001",
                "seq": 1,
                "task_id": "1",
                "test_ids": [],
                "criterion_ids": [],
                "status": "passed",
                "command": None,
                "started_at": "2026-12-01T00:00:00+00:00",
                "finished_at": "2026-12-01T00:00:00+00:00",
                "artifacts": [
                    {
                        "path": "evidence/artifacts/report.json",
                        "sha256": _sha(lf),
                        "size": len(lf),
                    }
                ],
            }
        ],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return spec_dir, manifest_path, manifest


def _problems(spec_dir: Path, manifest_path: Path) -> list[str]:
    # schema 不参与本判据：传 manifest 自己的路径会让 jsonschema 校验失败，故指一个不存在的
    # schema 路径并把「schema missing」这条排除，只看 artifact 完整性结论。
    raw = em.precheck(manifest_path, spec_dir / "evidence" / "no-schema.json", spec_dir)
    return [p for p in raw if "schema missing" not in p]


def test_crlf_checkout_passes_against_lf_record(tmp_path: Path) -> None:
    """Windows 检出（CRLF）对上 LF 记录 —— 只差换行，必须通过。"""
    spec_dir, manifest_path, _ = _seed_spec(tmp_path, b'{\r\n  "ok": true\r\n}\r\n')
    assert _problems(spec_dir, manifest_path) == []


def test_lf_checkout_passes_against_lf_record(tmp_path: Path) -> None:
    """Linux 检出（LF）对上 LF 记录 —— 原字节相符，必须通过。"""
    spec_dir, manifest_path, _ = _seed_spec(tmp_path, b'{\n  "ok": true\n}\n')
    assert _problems(spec_dir, manifest_path) == []


def test_substantive_one_byte_change_is_still_red(tmp_path: Path) -> None:
    """换行之外改一个字节 —— 必须打红（容差不得退化成「什么都放过」）。"""
    spec_dir, manifest_path, _ = _seed_spec(tmp_path, b'{\n  "ok": true\n}\n')
    artifact = spec_dir / "evidence" / "artifacts" / "report.json"
    artifact.write_bytes(b'{\n  "ok": fals\n}\n')
    problems = _problems(spec_dir, manifest_path)
    assert len(problems) == 1 and "report.json" in problems[0], problems


def test_half_match_sha_ok_size_wrong_is_red(tmp_path: Path) -> None:
    """哈希对上、尺寸是另一种形态的值 —— 必须打红（(sha, size) 要成对命中）。"""
    spec_dir, manifest_path, manifest = _seed_spec(tmp_path, b'{\n  "ok": true\n}\n')
    manifest["runs"][0]["artifacts"][0]["size"] += 2  # CRLF 形态的尺寸
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    problems = _problems(spec_dir, manifest_path)
    assert len(problems) == 1 and "report.json" in problems[0], problems


def test_completion_guard_shares_the_same_integrity_predicate() -> None:
    """两个消费方共用同一判据函数：不许各自写一套换行口径。"""
    assert cg.artifact_matches_record is em.artifact_matches_record


def test_archived_spec_manifest_is_clean_under_both_eol_shapes() -> None:
    """归档 spec 的真实 manifest：当前检出与其 LF / CRLF 形态都应判干净（CI 的 Linux 检出同理）。"""
    assert em.precheck() == []
    for art in (a for run in em.load_manifest()["runs"] for a in run.get("artifacts", [])):
        abs_path = em.SPEC_DIR / art["path"]
        variants = em.artifact_integrity_variants(abs_path)
        assert (art["sha256"], art["size"]) in variants, f"{art['path']} 记录值不在任何换行形态里"
