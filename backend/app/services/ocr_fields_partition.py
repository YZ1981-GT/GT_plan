"""``ocr_fields_cache`` 按来源分区。

写入只替换 ``by_source`` 里自己那一格，顶层旧字段保留给还在读旧结构的调用方。
来源名：``sampling_ledger``（抽凭台账）、``alt_doc``（函证替代程序）、``workpaper_ocr``（底稿页识别）。
"""

from __future__ import annotations

from typing import Any

SOURCE_SAMPLING_LEDGER = "sampling_ledger"
SOURCE_ALT_DOC = "alt_doc"
SOURCE_WORKPAPER_OCR = "workpaper_ocr"
KNOWN_SOURCES = (SOURCE_SAMPLING_LEDGER, SOURCE_ALT_DOC, SOURCE_WORKPAPER_OCR)


def resolve_source(fields: dict[str, Any] | None, explicit: str | None = None) -> str:
    """字段里已标明的已知来源优先，否则用调用方传入的，都没有算底稿页识别。"""
    declared = fields.get("source") if isinstance(fields, dict) else None
    if declared in KNOWN_SOURCES:
        return str(declared)
    if explicit in KNOWN_SOURCES:
        return str(explicit)
    return SOURCE_WORKPAPER_OCR


def build_merged_ocr_cache(
    existing: Any,
    *,
    fields: dict[str, Any],
    meta: dict[str, Any],
    confidence: float,
    source: str,
) -> dict[str, Any]:
    """在已有缓存上盖上本次来源，不删别的来源，也不删顶层旧键。"""
    if source not in KNOWN_SOURCES:
        raise ValueError(f"未知识别来源：{source}")
    base = dict(existing) if isinstance(existing, dict) else {}
    by_source = dict(base.get("by_source") or {})
    by_source[source] = {"source": source, "fields": dict(fields), "confidence": confidence}
    for key, value in fields.items():
        if key == "by_source":
            continue
        base[key] = value
    base["extracted_fields"] = dict(fields)
    base["confidence"] = confidence
    base["governed"] = False
    base["requires_human_confirmation"] = True
    base["_extract_meta"] = meta
    base["by_source"] = by_source
    return base


def iter_field_views(cache: Any) -> list[dict[str, Any]]:
    """读取顺序：抽凭分区、函证分区、底稿分区，然后旧的 ``extracted_fields``，最后顶层。"""
    if not isinstance(cache, dict):
        return []
    out: list[dict[str, Any]] = []
    by_source = cache.get("by_source")
    if isinstance(by_source, dict):
        keys = [key for key in KNOWN_SOURCES if key in by_source]
        keys.extend(key for key in by_source if key not in keys)
        for key in keys:
            part = by_source.get(key)
            if not isinstance(part, dict):
                continue
            out.append(part)
            inner = part.get("fields")
            if isinstance(inner, dict):
                view = dict(inner)
                view.setdefault("source", part.get("source") or key)
                out.append(view)
    extracted = cache.get("extracted_fields")
    if isinstance(extracted, dict):
        out.append(extracted)
    out.append(cache)
    return out
