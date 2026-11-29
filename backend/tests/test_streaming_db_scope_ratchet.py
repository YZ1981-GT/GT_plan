"""
test_streaming_db_scope_ratchet.py

流式路由 DB 作用域棘轮守卫
（spec platform-heavy-jobs-and-capacity-closure A6）。

判据：
1. 基线存在且非空（缺失即失败，不能静默退化成「无候选」）。
2. 候选数**只减不增**。
3. 基线**不得虚高**（防「改大基线蒙过关」）。
4. `--write` 拒绝上调。
5. 扫描器真的能命中（用真实候选现算非零，防「扫描器坏了返回空」）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPT = _BACKEND / "scripts" / "check" / "check_streaming_db_scope.py"
_BASELINE = _BACKEND / "data" / "streaming_db_scope_baseline.json"


def _run(*args: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.check.check_streaming_db_scope", *args],
        cwd=str(_BACKEND), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=600,
        env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


class TestBaseline:
    def test_script_exists(self) -> None:
        assert _SCRIPT.exists()

    def test_baseline_exists_and_consistent(self) -> None:
        """基线必须存在且 count 与明细一致。

        B4（2026-11-23）已把 111 条全部迁移，基线 count=0 是正常终态；
        「扫描器真的会命中」改由 TestScannerHits 的合成源码保证，不再靠基线非空。
        """
        assert _BASELINE.exists(), f"缺少基线 {_BASELINE}；先跑 --write"
        data = json.loads(_BASELINE.read_text(encoding="utf-8"))
        assert data["count"] >= 0
        assert len(data["candidates"]) == data["count"]

    def test_baseline_criteria_documented(self) -> None:
        data = json.loads(_BASELINE.read_text(encoding="utf-8"))
        assert "StreamingResponse" in data["criteria"]
        assert "FileResponse" in data["criteria"]
        assert "scope" in data["criteria"]


_VIOLATING = """
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
router = APIRouter()

@router.get("/x")
async def bad(db=Depends(get_db)):
    return StreamingResponse(iter([]))

@router.get("/y")
async def good(db=Depends(get_db, scope="function")):
    return StreamingResponse(iter([]))

@router.get("/z")
async def not_stream(db=Depends(get_db)):
    return {}
"""


def _scan_synthetic(tmp_path: Path, monkeypatch, source: str):
    from scripts.check import check_streaming_db_scope as mod

    app = tmp_path / "backend" / "app"
    app.mkdir(parents=True)
    (app / "r.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(mod, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(mod, "_BACKEND_APP", app)
    return mod, mod.scan()


class TestScannerHits:
    def test_scanner_hits_only_request_scoped_stream_routes(self, tmp_path: Path, monkeypatch) -> None:
        """合成源码：只有「流式 + 请求级 get_db」那一条命中，function-scope 与非流式不命中。"""
        _, found = _scan_synthetic(tmp_path, monkeypatch, _VIOLATING)
        assert [c["function"] for c in found] == ["bad"]
        assert found[0]["file"].endswith("r.py") and isinstance(found[0]["lineno"], int)

    def test_real_tree_has_no_candidates(self) -> None:
        """B4 终态：真实代码树候选为 0（新增流式路由必须一开始就 function-scope）。"""
        from scripts.check.check_streaming_db_scope import scan

        assert scan() == []


class TestCheckPasses:
    def test_check_passes_on_frozen_baseline(self) -> None:
        """`--check` 必须与冻结基线一致。

        🔴 断言 stdout 有内容（只判 returncode 会漏掉解码失败导致的假绿）。
        """
        rc, out, err = _run("--check")
        assert out.strip(), f"无输出（stderr={err!r}）"
        assert rc == 0, f"{out}\n{err}"

    def test_check_fails_when_baseline_missing(self, tmp_path: Path, monkeypatch) -> None:
        """基线缺失必须失败（不能当「无候选」放行）。"""
        from scripts.check import check_streaming_db_scope as mod

        monkeypatch.setattr(mod, "_BASELINE", tmp_path / "nope.json")
        rc = mod.main(["--check"])
        assert rc == 1

    def test_check_fails_when_candidates_increase(self, tmp_path: Path, monkeypatch, capsys) -> None:
        """候选增加必须失败，且点名新增项。"""
        mod, _ = _scan_synthetic(tmp_path, monkeypatch, _VIOLATING)
        monkeypatch.setattr(mod, "_load_baseline", lambda: {"count": 0, "candidates": []})
        rc = mod.main(["--check"])
        assert rc == 1
        assert "bad" in capsys.readouterr().err

    def test_check_fails_when_baseline_inflated(self, monkeypatch) -> None:
        """基线虚高必须失败（防「改大基线蒙过关」）。真实树候选为 0，基线 100 即虚高。"""
        from scripts.check import check_streaming_db_scope as mod

        monkeypatch.setattr(
            mod, "_load_baseline", lambda: {"count": 100, "candidates": []},
        )
        assert mod.main(["--check"]) == 1


class TestWriteRefusesRaise:
    def test_write_refuses_to_raise_baseline(self, tmp_path: Path, monkeypatch) -> None:
        """`--write` 在候选增加时必须拒绝（否则棘轮失效）。"""
        mod, _ = _scan_synthetic(tmp_path, monkeypatch, _VIOLATING)
        monkeypatch.setattr(mod, "_load_baseline", lambda: {"count": 0, "candidates": []})
        wrote: list[int] = []
        monkeypatch.setattr(mod, "_write_baseline", lambda c: wrote.append(len(c)))
        assert mod.main(["--write"]) == 1
        assert wrote == [], "拒绝上调时不应写盘"


class TestA6DocReference:
    def test_tasks_md_records_the_ratchet(self) -> None:
        """A6 的棘轮必须在 tasks.md 里有登记（防「建了守卫但 spec 不知道」）。"""
        p = _BACKEND.parent / ".kiro" / "specs" / "_archive" / "188-platform-heavy-jobs-and-capacity-closure" / "tasks.md"
        text = p.read_text(encoding="utf-8")
        assert "check_streaming_db_scope" in text
        assert "streaming_db_scope_baseline" in text
