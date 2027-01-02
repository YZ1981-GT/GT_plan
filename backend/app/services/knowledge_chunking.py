"""知识文档结构化切块（spec knowledge-retrieval-quality R1）。

旧做法（``knowledge_index_service._chunk_text``）每 500 字硬切：同一条复核要点被劈成两半，
块里也没有它属于哪篇、哪一节，不同科目模板化的同名小节（「1.1 存在性认定」）向量上分不开。

本模块只处理**知识文档**正文（业务数据分块仍走 ``_chunk_text``）：

* 按标题分节：Markdown ``#``~``######``；非 Markdown 行再认中文结构标题
  「第X编 / 章 / 节」「一、」「（一）」「第X条」（行首；「一、」「（一）」限短行）。代码块内不认。
* 每节带标题路径（一级 → 本节）。只有标题行的节并入紧跟的下级节；相邻小节都不足
  ``MIN_CHARS`` 时在同一上级下合并（路径取共同前缀）；超过 ``MAX_CHARS`` 的节按空行 → 换行 →
  句末标点切开，相邻两块重叠约 ``OVERLAP`` 字。
* 文档开头的 YAML 头不进块。
* 块的 ``start`` / ``end`` 是原文下标：预览定位段落、词法层与索引对齐都靠它。

纯函数、无 IO；``chunk_document`` 按正文缓存（词法层每次检索会对候选文档重复切块）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

__all__ = [
    "MAX_CHARS",
    "MIN_CHARS",
    "OVERLAP",
    "PATH_SEP",
    "DocChunk",
    "chunk_document",
    "find_chunk",
    "front_matter_span",
    "index_text",
    "parse_chunk_index",
    "passage_view",
    "split_header",
]

MAX_CHARS = 800
MIN_CHARS = 200
OVERLAP = 80
PATH_SEP = " › "
_HEADER_OPEN, _HEADER_CLOSE = "〔", "〕"
#: 路径元素最长字数（超长标题截断，避免块首路径行喧宾夺主）
_PATH_ELEMENT_MAX = 60
#: 「一、」「（一）」只在短行上算标题（长行是以序号开头的段落）
_SHORT_HEADING_MAX = 40
#: YAML 头最多找这么多行的结束标记（找不到就不当 YAML 头）
_FRONT_MATTER_MAX_LINES = 80

_ATX = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_NUM = r"[一二三四五六七八九十百千零〇两\d]+"
_CN_NUM = r"[一二三四五六七八九十百千零〇两]+"
_ARTICLE = re.compile(rf"^(第{_NUM}条)(?:[\s　]|$)")
#: (规则, 级别, 是否限短行)
#: 「第一章 总则」；标题与序号之间没空格时只认短行（「第一章总则」），长行是以它开头的正文
_PART_TAIL = r"(?:[\s　]|$|[^\s。；，,]{1,18}$)"
_CN_RULES = (
    (re.compile(rf"^第{_NUM}编{_PART_TAIL}"), 1, False),
    (re.compile(rf"^第{_NUM}章{_PART_TAIL}"), 2, False),
    (re.compile(rf"^第{_NUM}节{_PART_TAIL}"), 3, False),
    (re.compile(rf"^{_CN_NUM}、\S"), 4, True),
    (re.compile(rf"^[（(]{_CN_NUM}[）)]\s*\S"), 5, True),
)
_SENTENCE_END = "。；！？!?;"


@dataclass(frozen=True)
class DocChunk:
    index: int
    heading_path: tuple[str, ...]
    #: 原文（content_text）下标，含 start、不含 end；重叠块的 start 小于上一块的 end
    start: int
    end: int
    #: ``text[start:end].strip()``
    body: str


@dataclass
class _Section:
    start: int
    end: int
    path: tuple[str, ...]
    #: 本节第一行是不是标题行（只有标题行的节要并入下一节）
    heading_end: int | None = None


_YAML_KEY = re.compile(r"^[\w\u4e00-\u9fff][\w\u4e00-\u9fff \t-]*:(\s|$)")


def front_matter_span(text: str) -> int:
    """开头 YAML 头（``---`` … ``---``/``...``，其中至少一行 ``键:``）结束后的下标；没有返回 0。

    要求有键行：文档开头恰好是一条分隔线 ``---`` 时不能把后面到下一条分隔线之间的正文吞掉。
    """
    if not text.startswith("---"):
        return 0
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return 0
    pos = len(lines[0])
    has_key = False
    for line in lines[1:_FRONT_MATTER_MAX_LINES]:
        pos += len(line)
        if line.strip() in ("---", "..."):
            return pos if has_key else 0
        has_key = has_key or bool(_YAML_KEY.match(line))
    return 0


def _clean_title(title: str) -> str:
    t = title.replace("**", "").replace("__", "").strip().rstrip("：:").strip()
    return t[:_PATH_ELEMENT_MAX]


@dataclass(frozen=True)
class _Style:
    #: 有 Markdown 标题：只认 Markdown 标题 —— 正文里以「一、」「第X条」开头的列表行若再当标题，
    #: 会按级别把 ``####`` 这类更深的 Markdown 标题弹出栈，结构就乱了
    markdown: bool
    #: 有「第X条」：法规文本里「一、」「（一）」是条下面的项，不是标题
    articles: bool


def _document_style(lines: list[str], begin: int) -> _Style:
    pos, in_fence = 0, False
    markdown = articles = False
    for line in lines:
        line_start, pos = pos, pos + len(line)
        if line_start < begin:
            continue
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        stripped = line.strip()
        if _ATX.match(stripped):
            markdown = True
            break
        articles = articles or bool(_ARTICLE.match(stripped))
    return _Style(markdown=markdown, articles=articles)


def _heading(line: str, in_fence: bool, style: _Style) -> tuple[int, str] | None:
    """行 → (级别, 路径元素)；不是标题返回 None。中文结构规则只给没有 Markdown 标题的文档用。"""
    if in_fence:
        return None
    stripped = line.strip()
    if not stripped:
        return None
    m = _ATX.match(stripped)
    if m:
        title = _clean_title(m.group(2))
        return (len(m.group(1)), title) if title else None
    if style.markdown:
        return None
    m = _ARTICLE.match(stripped)
    if m:
        return 6, m.group(1)
    for rule, level, short_only in _CN_RULES:
        if short_only and style.articles:
            continue
        if rule.match(stripped):
            if short_only and len(stripped) > _SHORT_HEADING_MAX:
                return None
            return level, _clean_title(stripped)
    return None


def _sections(text: str, begin: int) -> list[_Section]:
    sections: list[_Section] = []
    stack: list[tuple[int, str]] = []
    current = _Section(start=begin, end=begin, path=())
    lines = text.splitlines(keepends=True)
    style = _document_style(lines, begin)
    in_fence = False
    pos = 0
    for line in lines:
        line_start, pos = pos, pos + len(line)
        if line_start < begin:
            continue
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        found = _heading(line, in_fence, style)
        if found is None:
            continue
        level, title = found
        current.end = line_start
        sections.append(current)
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        current = _Section(
            start=line_start, end=line_start, path=tuple(t for _, t in stack), heading_end=pos
        )
    current.end = len(text)
    sections.append(current)
    return [s for s in sections if text[s.start:s.end].strip()]


def _common_prefix(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[str, ...]:
    out = []
    for x, y in zip(a, b):
        if x != y:
            break
        out.append(x)
    return tuple(out)


def _merge(text: str, sections: list[_Section]) -> list[_Section]:
    # ① 只有标题行的节并入紧跟的下级节（上级标题已在下级路径里）
    folded: list[_Section] = []
    pending: _Section | None = None
    for sec in sections:
        if pending is not None:
            if sec.path[: len(pending.path)] == pending.path and sec.path != pending.path:
                sec = _Section(pending.start, sec.end, sec.path, sec.heading_end)
            else:
                folded.append(pending)
            pending = None
        heading_only = sec.heading_end is not None and not text[sec.heading_end:sec.end].strip()
        if heading_only:
            pending = sec
        else:
            folded.append(sec)
    if pending is not None:
        folded.append(pending)
    # ② 相邻小节（都不足 MIN_CHARS）在同一上级下合并
    merged: list[_Section] = []
    for sec in folded:
        if merged:
            prev = merged[-1]
            prefix = _common_prefix(prev.path, sec.path)
            small = (prev.end - prev.start) < MIN_CHARS and (sec.end - sec.start) < MIN_CHARS
            fits = (sec.end - prev.start) <= MAX_CHARS
            same_parent = bool(prefix) or (not prev.path and not sec.path)
            if small and fits and same_parent:
                merged[-1] = _Section(prev.start, sec.end, prefix)
                continue
        merged.append(sec)
    return merged


def _cut_point(text: str, start: int, end: int) -> int:
    """在 (start, start+MAX_CHARS] 内找最靠后的自然切点；找不到按上限硬切。"""
    limit = min(end, start + MAX_CHARS)
    window = text[start:limit]
    floor = MAX_CHARS // 3
    for sep in ("\n\n", "\n"):
        idx = window.rfind(sep)
        if idx >= floor:
            return start + idx + len(sep)
    for i in range(len(window) - 1, floor - 1, -1):
        if window[i] in _SENTENCE_END:
            return start + i + 1
    return limit


def _overlap_start(text: str, cut: int, prev_start: int) -> int:
    """下一块起点：从切点回退 OVERLAP 字，再对齐到换行 / 句末之后（不得退到上一块起点）。"""
    lo = max(prev_start + 1, cut - OVERLAP)
    if lo >= cut:
        return cut
    window = text[lo:cut]
    idx = window.find("\n")
    if idx < 0:
        idx = next((i for i, ch in enumerate(window) if ch in _SENTENCE_END), -1)
    return lo + idx + 1 if 0 <= idx < len(window) - 1 else lo


def _split(text: str, sec: _Section) -> list[tuple[int, int]]:
    if sec.end - sec.start <= MAX_CHARS:
        return [(sec.start, sec.end)]
    pieces: list[tuple[int, int]] = []
    start = sec.start
    while sec.end - start > MAX_CHARS:
        cut = _cut_point(text, start, sec.end)
        pieces.append((start, cut))
        nxt = _overlap_start(text, cut, start)
        start = nxt if nxt > start else cut
    pieces.append((start, sec.end))
    return pieces


@lru_cache(maxsize=256)
def chunk_document(text: str) -> tuple[DocChunk, ...]:
    """知识文档正文 → 结构化块（确定性：同一正文永远得到同样的块与编号）。"""
    if not text or not text.strip():
        return ()
    begin = front_matter_span(text)
    chunks: list[DocChunk] = []
    for sec in _merge(text, _sections(text, begin)):
        for start, end in _split(text, sec):
            body = text[start:end].strip()
            if body:
                chunks.append(DocChunk(len(chunks), sec.path, start, end, body))
    return tuple(chunks)


def index_text(chunk: DocChunk) -> str:
    """入索引 / 注入用的块文本：首行标题路径 + 正文（无路径时只有正文）。"""
    if not chunk.heading_path:
        return chunk.body
    return f"{_HEADER_OPEN}{PATH_SEP.join(chunk.heading_path)}{_HEADER_CLOSE}\n{chunk.body}"


def split_header(text: str | None) -> tuple[str, str]:
    """块文本 → (标题路径, 正文)；没有路径行时路径为空串。"""
    raw = text or ""
    if raw.startswith(_HEADER_OPEN):
        head, sep, rest = raw.partition("\n")
        if sep and head.endswith(_HEADER_CLOSE):
            return head[1:-1], rest
    return "", raw


def find_chunk(text: str | None, index: int) -> DocChunk | None:
    """按分块号取块（越界返回 None）。"""
    chunks = chunk_document(text or "")
    return chunks[index] if 0 <= index < len(chunks) else None


def parse_chunk_index(value: object) -> int | None:
    """分块号：非负整数（含 ``0`` 与数字字符串）。缺失、空串、负数、非整数 → None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        text = value.strip()
        if not text.isascii() or not text.isdigit():
            return None
        return int(text)
    return None


def passage_view(text: str | None, index: object) -> dict | None:
    """预览用的段落。命中返回 index / heading_path / start / end / text；否则 None。

    ``heading_path`` 用 `` › `` 连接，不带 ``〔〕``。``text`` 是块正文，不是整篇。
    分块号缺失、无法解析、越界，或正文为空，都返回 None（调用方不要把 None 写进响应）。
    """
    number = parse_chunk_index(index)
    if number is None or not text or not text.strip():
        return None
    chunk = find_chunk(text, number)
    if chunk is None:
        return None
    return {
        "index": chunk.index,
        "heading_path": PATH_SEP.join(chunk.heading_path),
        "start": chunk.start,
        "end": chunk.end,
        "text": chunk.body,
    }
