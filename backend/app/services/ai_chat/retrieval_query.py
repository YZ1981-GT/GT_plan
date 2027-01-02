"""追问补全（spec knowledge-retrieval-quality R2.3）。

只改送给知识检索的语句。发给模型的用户消息仍是本轮原话。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from app.services._zh_tokenize import query_terms

logger = logging.getLogger(__name__)

_HISTORY_LIMIT = 6
_MAX_QUERY_CHARS = 300
#: 较长的前缀放前面，只为读起来清楚；``startswith`` 对元组是「任一命中」。
_FOLLOW_UP_PREFIXES = ("还有", "另外", "继续", "具体", "那", "它", "这", "其", "该", "再")
_FOLLOW_UP_MARKERS = ("上述", "刚才", "前面", "上面", "以上")

__all__ = [
    "compose_retrieval_query",
    "is_follow_up",
    "knowledge_scope_ids",
    "knowledge_scope_uuids",
    "load_retrieval_query",
    "select_previous_user_texts",
]

_SCOPE_MENTION_TYPES = frozenset({"knowledge_folder", "knowledge_doc"})


def is_follow_up(query: str) -> bool:
    """本轮是不是追问：检索词不超过 2 个，或以前缀 / 指代词起句。"""
    text = (query or "").strip()
    if not text:
        return False
    if text.startswith(_FOLLOW_UP_PREFIXES):
        return True
    if any(marker in text for marker in _FOLLOW_UP_MARKERS):
        return True
    return len(query_terms(text)) <= 2


def compose_retrieval_query(query: str, previous_user_texts: Sequence[str]) -> str:
    """追问时拼成 ``上一问\\n本轮问``，最长 300 字。不是追问就原样返回。

    ``previous_user_texts`` 按时间正序，取最后一条非空（离本轮最近的上一问）。
    """
    current = query or ""
    if not is_follow_up(current):
        return current
    previous = ""
    for text in reversed(tuple(previous_user_texts or ())):
        candidate = (text or "").strip()
        if candidate:
            previous = candidate
            break
    if not previous:
        return current
    return f"{previous}\n{current.strip()}"[:_MAX_QUERY_CHARS]


def select_previous_user_texts(
    entries: Sequence[Any],
    *,
    current_run_id: Any = None,
) -> list[str]:
    """从历史里取出可当作「上一问」的用户消息（时间正序）。

    只要 role=user、status=completed，并且不是本轮 run。
    """
    current = str(current_run_id) if current_run_id else ""
    texts: list[str] = []
    for entry in entries:
        role = getattr(entry, "role", "")
        role = role.value if hasattr(role, "value") else role
        if str(role) != "user":
            continue
        status = getattr(entry, "status", "")
        status = status.value if hasattr(status, "value") else status
        if str(status) != "completed":
            continue
        run_id = getattr(entry, "run_id", None)
        if current and run_id is not None and str(run_id) == current:
            continue
        content = str(getattr(entry, "content", "") or "")
        if content.strip():
            texts.append(content)
    return texts


async def load_retrieval_query(db: Any, request: Any) -> str:
    """读本会话最近历史，拼出检索语句。读历史失败就用本轮原话，不阻断对话。"""
    query = str(getattr(request, "query", "") or "")
    if not is_follow_up(query):
        return query
    session_id = getattr(request, "session_id", None)
    if session_id is None or db is None:
        return query
    try:
        from app.services.ai_chat.persistence import load_recent_history

        entries = await load_recent_history(db, session_id=session_id, limit=_HISTORY_LIMIT)
        previous = select_previous_user_texts(
            entries, current_run_id=getattr(request, "run_id", None)
        )
    except Exception as exc:  # 检索补全失败不能挡住这一轮对话
        logger.warning("追问补全读取历史失败，按本轮原话检索：%s", type(exc).__name__)
        return query
    return compose_retrieval_query(query, previous)


def knowledge_scope_ids(host_type: str | None, mentions: Sequence[Any]) -> tuple[str, ...]:
    """无项目的全局宿主上，知识文件夹 / 文档引用就是本轮检索范围。

    其它宿主不收窄：在底稿里 @ 一个文件夹仍只是补充引用。
    """
    if host_type != "global_knowledge":
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for item in mentions or ():
        if isinstance(item, tuple) and len(item) >= 2:
            raw_type, raw_id = item[0], item[1]
        else:
            raw_type = getattr(item, "type", None)
            raw_id = getattr(item, "id", None)
        name = getattr(raw_type, "value", raw_type)
        text = str(raw_id or "").strip()
        if name not in _SCOPE_MENTION_TYPES or not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return tuple(out)


def knowledge_scope_uuids(values):
    from uuid import UUID
    out = []
    for raw in values or ():
        try:
            out.append(UUID(str(raw)))
        except (ValueError, TypeError):
            continue
    return out
