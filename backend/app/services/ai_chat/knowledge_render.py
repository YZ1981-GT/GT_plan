"""关联知识的相邻块合并与编号渲染（spec knowledge-retrieval-quality R4.1 / R4.2）。"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime
from typing import Any

from app.services.knowledge_chunking import split_header
from app.services.knowledge_doc_metadata import AUTHORITY_LABELS
#: 没有原文起止位置时，短于这个长度的文本前缀不算重叠。
#: shortcut: 单字碰巧相同会被当成重叠删掉，有 span 时按位置、不设这个下限。
_MIN_TEXT_OVERLAP = 8

__all__ = [
    "AUTHORITY_LABELS",
    "authority_label",
    "hit_header",
    "merge_adjacent_hits",
    "render_knowledge_block",
]


def authority_label(level: str | None) -> str | None:
    if not level:
        return None
    return AUTHORITY_LABELS.get(str(level))


def merge_adjacent_hits(hits: list[Any]) -> list[Any]:
    """同一来源、``chunk_index`` 连续的命中合成一条，留在名次更靠前的那一格。"""
    if len(hits) < 2:
        return list(hits)
    grouped: dict[tuple[str, str], list[int]] = {}
    for index, hit in enumerate(hits):
        if _chunk_index(hit) is None:
            continue
        grouped.setdefault((_source_type(hit), _source_id(hit)), []).append(index)

    drop: set[int] = set()
    replacement: dict[int, Any] = {}
    for positions in grouped.values():
        ordered = sorted(positions, key=lambda item: (_chunk_index(hits[item]), item))
        run: list[int] = []
        previous: int | None = None

        def flush() -> None:
            if len(run) >= 2:
                anchor = min(run)
                by_index = sorted(run, key=lambda item: (_chunk_index(hits[item]), item))
                replacement[anchor] = _merge_run(
                    [hits[item] for item in by_index], hits[anchor]
                )
                drop.update(item for item in run if item != anchor)
            run.clear()

        for position in ordered:
            current = _chunk_index(hits[position])
            if previous is not None and current != previous + 1:
                flush()
            run.append(position)
            previous = current
        flush()

    merged: list[Any] = []
    for index, hit in enumerate(hits):
        if index in drop:
            continue
        merged.append(replacement.get(index, hit))
    return merged


def render_knowledge_block(hits: list[Any], *, today: date | None = None) -> str:
    """``【资料n】`` 头 + 去掉块首路径行的正文。"""
    current = today or date.today()
    blocks: list[str] = []
    for number, hit in enumerate(hits, start=1):
        blocks.append(f"{hit_header(hit, number, today=current)}\n{_body(hit)}")
    return "\n\n".join(blocks)


def hit_header(hit: Any, n: int, *, today: date | None = None) -> str:
    name = getattr(hit, "source_name", "") or _source_type(hit) or "知识"
    path = getattr(hit, "heading_path", "") or ""
    if not path:
        path, _body_text = split_header(getattr(hit, "content", "") or "")
    title = f"{name} › {path}" if path else name
    suffix = _meta_suffix(getattr(hit, "doc_meta", None), today or date.today())
    return f"【资料{n}】{title}{suffix}"


def _merge_run(ordered: list[Any], anchor: Any) -> Any:
    content, path = _joined_content(ordered)
    changes = {
        "content": content,
        "chunk_index": min(_chunk_index(hit) for hit in ordered),
        "heading_path": path or getattr(anchor, "heading_path", "") or "",
    }
    if dataclasses.is_dataclass(anchor):
        return dataclasses.replace(anchor, **changes)
    from app.services.doc_ai_context_builder import SearchHit

    return SearchHit(
        source_type=_source_type(anchor),
        source_id=_source_id(anchor),
        content=content,
        score=float(getattr(anchor, "score", 0.0) or 0.0),
        chunk_index=changes["chunk_index"],
        source_name=getattr(anchor, "source_name", "") or "",
        doc_version=getattr(anchor, "doc_version", None),
        is_stale=bool(getattr(anchor, "is_stale", False)),
        heading_path=changes["heading_path"],
        doc_meta=getattr(anchor, "doc_meta", None),
        number=getattr(anchor, "number", None),
    )


def _joined_content(ordered: list[Any]) -> tuple[str, str]:
    first_path, first_body = _piece(ordered[0])
    pieces = [getattr(ordered[0], "content", "") or ""]
    accumulated = first_body
    previous_span = _span(ordered[0])
    for hit in ordered[1:]:
        body = _without_overlap(accumulated, _piece(hit)[1], previous_span, _span(hit))
        previous_span = _span(hit) or previous_span
        if not body:
            continue
        pieces.append(body)
        accumulated = f"{accumulated}\n{body}" if accumulated else body
    return "\n".join(pieces), first_path


def _piece(hit: Any) -> tuple[str, str]:
    header, body = split_header(getattr(hit, "content", "") or "")
    path = getattr(hit, "heading_path", "") or header
    return path, body


def _without_overlap(
    previous_body: str,
    next_body: str,
    previous_span: tuple[int, int] | None,
    next_span: tuple[int, int] | None,
) -> str:
    if previous_span and next_span and next_span[0] < previous_span[1]:
        overlap = previous_span[1] - next_span[0]
        if overlap <= 0:
            return next_body
        return next_body[overlap:] if overlap < len(next_body) else ""
    return _drop_text_prefix(previous_body, next_body)


def _drop_text_prefix(previous: str, nxt: str) -> str:
    limit = min(len(previous), len(nxt))
    for size in range(limit, _MIN_TEXT_OVERLAP - 1, -1):
        if previous.endswith(nxt[:size]):
            return nxt[size:]
    return nxt


def _body(hit: Any) -> str:
    _path, body = split_header(getattr(hit, "content", "") or "")
    return body


def _meta_suffix(meta: Any, today: date) -> str:
    if not isinstance(meta, dict):
        return ""
    parts: list[str] = []
    label = authority_label(meta.get("authority_level"))
    if label:
        parts.append(label)
    effective = _date_text(meta.get("effective_on"))
    if effective:
        parts.append(effective)
    expired = _as_date(meta.get("expired_on"))
    if expired is not None and expired < today:
        parts.append("已失效")
    if not parts:
        return ""
    return "（" + "｜".join(parts) + "）"


def _date_text(value: Any) -> str:
    parsed = _as_date(value)
    return parsed.isoformat() if parsed else ""


def _as_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if len(text) < 10:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _chunk_index(hit: Any) -> int | None:
    value = getattr(hit, "chunk_index", None)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _span(hit: Any) -> tuple[int, int] | None:
    start = getattr(hit, "span_start", None)
    end = getattr(hit, "span_end", None)
    if isinstance(start, bool) or isinstance(end, bool):
        return None
    if isinstance(start, int) and isinstance(end, int):
        return start, end
    return None


def _source_type(hit: Any) -> str:
    return str(getattr(hit, "source_type", "") or "")


def _source_id(hit: Any) -> str:
    return str(getattr(hit, "source_id", "") or "")
