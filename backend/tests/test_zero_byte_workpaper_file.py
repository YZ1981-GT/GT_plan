"""0 字节底稿文件按缺失处理（spec page-4xx-and-open-without-write R4.2）。

和平药房 2026-06-18 批量生成过 24 个 0 字节占位文件（A16-1 / A16-2 / A17-* 等）。
`is_file()` 对它们为真 ⇒ 原先 render-config 不回退模板库，A16-1 结构化视图一律「模板解析失败」；
共享解析器 `resolve_wp_file` 同口径；OnlyOffice 工作副本若为 0 字节也会原样打开。
xlsx / docx 都是 zip，0 字节不可能可读 ⇒ 三处都按缺失处理。
"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

from app.core.config import settings as app_settings


def test_resolver_treats_zero_byte_as_missing(tmp_path: Path) -> None:
    from app.services.wp_export.wp_file_resolver import resolve_wp_file

    empty = tmp_path / "A16-1.xlsx"
    empty.write_bytes(b"")
    # tmp_path 在允许根之外：若 0 字节被当成命中，会先撞边界判 path_rejected
    res = resolve_wp_file(str(empty), wp_code=None)
    assert res.path is None
    assert res.verdict == "missing", res.verdict

    fallback = resolve_wp_file(str(empty), wp_code="F2")
    assert fallback.verdict == "template_fallback", fallback.verdict
    assert fallback.path is not None and fallback.path.stat().st_size > 0


def test_render_template_path_falls_back_for_zero_byte_instance(tmp_path: Path) -> None:
    from app.routers.wp_render_config_helpers import _resolve_template_path

    empty = tmp_path / "A16-1.xlsx"
    empty.write_bytes(b"")
    got = _resolve_template_path(SimpleNamespace(file_path=str(empty)), "A16-1")
    assert got and Path(got) != empty
    assert Path(got).is_file() and Path(got).stat().st_size > 0

    real = tmp_path / "A16-1-real.docx"
    real.write_bytes(b"PK\x03\x04 not empty")
    assert _resolve_template_path(SimpleNamespace(file_path=str(real)), "A16-1") == str(real)


def test_onlyoffice_zero_byte_working_copy_is_recopied(tmp_path: Path, monkeypatch) -> None:
    from app.routers.wp_onlyoffice_router import _resolve_wp_file

    monkeypatch.setattr(app_settings, "STORAGE_ROOT", str(tmp_path))
    pid = uuid.UUID("33333333-3333-3333-3333-333333333333")
    storage_dir = tmp_path / "projects" / str(pid) / "workpapers" / "onlyoffice"
    storage_dir.mkdir(parents=True)
    (storage_dir / "D0.xlsx").write_bytes(b"")
    template = tmp_path / "template.xlsx"
    template.write_bytes(b"template content")

    result = _resolve_wp_file(pid, "D0", template)
    assert result.read_bytes() == b"template content"
