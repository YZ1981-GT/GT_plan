"""附注行标题库加载与「按标题补行」（spec disclosure-dynamic-rows-from-workpaper R9）。

数据 ``backend/data/note_row_title_library.json`` 由 ``scripts/gen/gen_note_row_title_library.py`` 从两版附注模板种子生成。
附注表格按实际内容出行后没有数的行不在附注里；公式推送找不到行时，用本模块判断这张表的模板里有没有这一行（按标题，
认行名变体与别名表），有就按模板顺序把行插回原位再写数。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

_PATH = Path(__file__).resolve().parents[2] / "data" / "note_row_title_library.json"
_CACHE: dict[str, Any] | None = None
_MTIME = 0.0


def _load() -> dict[str, Any]:
    global _CACHE, _MTIME
    try:
        mtime = _PATH.stat().st_mtime
    except OSError:
        return {}
    if _CACHE is None or mtime != _MTIME:
        try:
            _CACHE = json.loads(_PATH.read_text(encoding="utf-8")).get("templates") or {}
        except (OSError, json.JSONDecodeError, AttributeError):
            _CACHE = {}
        _MTIME = mtime
    return _CACHE


def table_titles(template_type: str | None, section: str | None, table: str | None) -> list[dict[str, Any]]:
    """模板表的行标题（按模板顺序）；没有该表返回 ``[]``。"""
    if not (template_type and section and table):
        return []
    return list(((_load().get(template_type) or {}).get(section) or {}).get(table) or [])


def _norm(label: Any) -> str:
    return re.sub(r"\s+", "", str(label or ""))


def _candidates(labels: Sequence[Any]) -> list[str]:
    out: list[str] = []
    for raw in labels:
        text = _norm(raw)
        if not text:
            continue
        out.append(text)
        if "_" in text:  # 多科目 binding 的「科目名_科目码」
            out.append(text.rsplit("_", 1)[0])
        if text.endswith("小计"):
            out.append(text[: -len("小计")])
    return list(dict.fromkeys(c for c in out if c))


def match_title(titles: Sequence[Mapping[str, Any]], labels: Sequence[Any]) -> str | None:
    """取数行名 → 模板行标题（不认合计行）：精确 → 去科目码 / 小计后缀 → 别名表；对不上返回 None。"""
    by_norm = {_norm(t["label"]): t["label"] for t in titles if not t.get("total")}
    cands = _candidates(labels)
    for c in cands:
        if c in by_norm:
            return by_norm[c]
    try:
        from app.services.formula_push.note_writer import _build_reverse_aliases, _load_aliases

        reverse, aliases = _build_reverse_aliases(), _load_aliases()
    except Exception:  # noqa: BLE001 — 别名表不可用就只按标题
        return None
    for c in cands:
        canonical = reverse.get(c)
        if canonical is None:
            continue
        for name in [canonical, *aliases.get(canonical, [])]:
            if _norm(name) in by_norm:
                return by_norm[_norm(name)]
    return None


def insert_position(rows: Sequence[Any], titles: Sequence[Mapping[str, Any]], title: str) -> int:
    """新行按模板顺序该插的位置：排在第一个模板序号更大的已有行之前；都不比它靠后就追加到末尾。"""
    order = {_norm(t["label"]): i for i, t in enumerate(titles)}
    target = order.get(_norm(title))
    if target is None:
        return len(rows)
    for i, row in enumerate(rows):
        label = row.get("label") if isinstance(row, Mapping) else None
        idx = order.get(_norm(label))
        if idx is not None and idx > target:
            return i
    return len(rows)


def insert_row_by_title(rows: list[Any], titles: Sequence[Mapping[str, Any]], title: str,
                        fields: Sequence[str]) -> int:
    """按模板顺序插入一行 ``{label: 标题, 字段: None}``，返回新行下标（就地改 ``rows``）。"""
    pos = insert_position(rows, titles, title)
    rows.insert(pos, {"label": title, **{f: None for f in fields}})
    return pos
