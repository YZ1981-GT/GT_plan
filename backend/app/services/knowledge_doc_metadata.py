"""知识文档属性：YAML 头解析、校验与读写视图（spec knowledge-retrieval-quality R3.2 / R3.3）。

上传只调用 ``apply_front_matter``：解析或校验失败记日志，不抛、不改已写入的正文。
编辑接口把 ``validate_metadata`` 的 ``ValueError``（中文原因）转成 HTTP 422。

未出现的键保持原值；出现且为 null / 空白表示清空该字段。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any
from urllib.parse import urlsplit

import yaml

from app.models.knowledge_models import strip_nul
from app.services.knowledge_chunking import front_matter_span

logger = logging.getLogger(__name__)

#: 英文值 → 中文。对话渲染（``knowledge_render.authority_label``）引用这一份，不要另写一套。
AUTHORITY_LABELS = {
    "law": "法律法规",
    "standard": "准则",
    "regulation": "监管规定",
    "guidance": "指引",
    "internal": "所内资料",
    "external": "外部观点",
}
_LABEL_TO_LEVEL = {label: level for level, label in AUTHORITY_LABELS.items()}

#: (规范键, 认的别名，靠前的优先)。YAML 头与编辑入参共用。
_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("source_url", ("source_url", "source", "url", "来源")),
    ("author", ("author", "发布机构", "作者")),
    ("published_on", ("published_on", "published", "date", "发布日期")),
    ("effective_on", ("effective_on", "effective", "生效日期")),
    ("expired_on", ("expired_on", "expired", "失效日期")),
    ("authority_level", ("authority_level", "authority", "权威级别")),
    ("tags", ("tags", "标签")),
)
_DATE_FIELDS = {
    "published_on": "发布日期",
    "effective_on": "生效日期",
    "expired_on": "失效日期",
}
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_URL_MAX = 2000
_AUTHOR_MAX = 200
_TAG_MAX_COUNT = 30
_TAG_MAX_LEN = 50
_ASSIGNABLE = tuple(name for name, _aliases in _FIELDS)

__all__ = [
    "AUTHORITY_LABELS",
    "apply_front_matter",
    "apply_metadata",
    "metadata_view",
    "parse_authority",
    "parse_front_matter",
    "validate_metadata",
]


def parse_authority(value: Any) -> str | None:
    """认英文值与中文名。认不出返回 None，不抛（由 ``validate_metadata`` 决定拒不拒）。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered in AUTHORITY_LABELS:
        return lowered
    return _LABEL_TO_LEVEL.get(text)


def parse_front_matter(text: Any) -> dict[str, Any]:
    """文档开头 ``---`` … ``---`` / ``...`` 的 YAML 头 → 规范键字典。

    任何异常、头不完整、不是映射，都返回 ``{}``，绝不抛到上传流程。
    只认 ``_FIELDS`` 里的键；同一字段多个别名时靠前的那个生效。
    """
    try:
        if not isinstance(text, str) or not text.strip():
            return {}
        block = _yaml_block(text.lstrip("\ufeff"))
        if block is None:
            return {}
        loaded = yaml.safe_load(block)
    except Exception:
        logger.warning("知识文档 YAML 头无法解析", exc_info=True)
        return {}
    if not isinstance(loaded, dict):
        return {}
    return _canonicalize(loaded)


def validate_metadata(payload: Any, *, currents: Sequence[Any] | None = None) -> dict[str, Any]:
    """校验编辑入参或 YAML 头。返回只含「这次出现的键」的规范字典，``None`` 表示清空。

    校验不过抛 ``ValueError``，消息是中文原因。``currents`` 里每一条的生效 / 失效日期
    都要在写入后仍满足「失效不早于生效」（只在这次改了其中一个日期时检查）。
    """
    if not isinstance(payload, dict):
        raise ValueError("属性格式不正确")
    present = _canonicalize(payload)
    cleaned = {key: _clean(key, present[key]) for key in present}
    if "effective_on" in present or "expired_on" in present:
        samples = currents if currents else (None,)
        for current in samples:
            effective = cleaned["effective_on"] if "effective_on" in cleaned else _as_date(_attr(current, "effective_on"))
            expired = cleaned["expired_on"] if "expired_on" in cleaned else _as_date(_attr(current, "expired_on"))
            if effective is not None and expired is not None and expired < effective:
                raise ValueError("失效日期不能早于生效日期")
    return cleaned


def apply_metadata(doc: Any, values: Mapping[str, Any]) -> None:
    """把 ``validate_metadata`` 的结果写到文档上。没出现的键不动。"""
    for key in _ASSIGNABLE:
        if key in values:
            setattr(doc, key, values[key])


def apply_front_matter(doc: Any) -> None:
    """``.md`` 写库后调用。失败只记日志，文档属性留空，不改 ``content_text``。"""
    try:
        raw = parse_front_matter(getattr(doc, "content_text", None) or "")
        if not raw:
            return
        values = validate_metadata(raw, currents=(doc,))
    except Exception as exc:
        logger.warning(
            "知识文档 YAML 头无效，属性留空 doc=%s：%s",
            getattr(doc, "id", None),
            exc,
        )
        return
    apply_metadata(doc, values)


def metadata_view(doc: Any, can_manage: bool) -> dict[str, Any]:
    """给前端：六个属性、权威级别中文、标签、``can_manage``。"""
    level = getattr(doc, "authority_level", None) or None
    tags = getattr(doc, "tags", None)
    return {
        "source_url": getattr(doc, "source_url", None),
        "author": getattr(doc, "author", None),
        "published_on": _iso(getattr(doc, "published_on", None)),
        "effective_on": _iso(getattr(doc, "effective_on", None)),
        "expired_on": _iso(getattr(doc, "expired_on", None)),
        "authority_level": level,
        "authority_label": AUTHORITY_LABELS.get(str(level)) if level else None,
        "tags": list(tags) if isinstance(tags, list) else [],
        "can_manage": bool(can_manage),
    }


def _yaml_block(text: str) -> str | None:
    """与切块同一套开头 YAML 头（有键行、80 行内闭合）。没有返回 None。"""
    if front_matter_span(text) <= 0:
        return None
    inner: list[str] = []
    for line in text.splitlines()[1:]:
        if line.strip() in ("---", "..."):
            break
        inner.append(line)
    return "\n".join(inner)


def _canonicalize(loaded: Mapping[Any, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for canonical, aliases in _FIELDS:
        for alias in aliases:
            if alias in loaded:
                out[canonical] = loaded[alias]
                break
    return out


def _clean(key: str, value: Any) -> Any:
    if key == "source_url":
        return _clean_url(value)
    if key == "author":
        return _clean_author(value)
    if key in _DATE_FIELDS:
        return _clean_date(value, _DATE_FIELDS[key])
    if key == "authority_level":
        return _clean_authority(value)
    if key == "tags":
        return _clean_tags(value)
    raise ValueError("属性格式不正确")


def _clean_url(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("来源链接只接受 http 或 https")
    text = strip_nul(value).strip()
    if not text:
        return None
    if len(text) > _URL_MAX:
        raise ValueError("来源链接不能超过 2000 个字符")
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.netloc or any(ch.isspace() for ch in text):
        raise ValueError("来源链接只接受 http 或 https")
    return text


def _clean_author(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("作者须为文字")
    text = strip_nul(value).strip()
    if not text:
        return None
    if len(text) > _AUTHOR_MAX:
        raise ValueError("作者不能超过 200 个字")
    return text


def _clean_date(value: Any, label: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError(f"{label}须为 YYYY-MM-DD")
    text = value.strip()
    if not text:
        return None
    match = _DATE_RE.match(text)
    if match is None:
        raise ValueError(f"{label}须为 YYYY-MM-DD")
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError as exc:
        raise ValueError(f"{label}不是有效日期") from exc


def _clean_authority(value: Any) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    level = parse_authority(value)
    if level is None:
        raise ValueError("权威级别无法识别")
    return level


def _clean_tags(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        items: list[Any] = re.split(r"[,，]", text)
    elif isinstance(value, list):
        if not value:
            return None
        items = value
    else:
        raise ValueError("标签须为文字列表")
    cleaned: list[str] = []
    for item in items:
        if item is None:
            continue
        if not isinstance(item, str):
            raise ValueError("标签须为文字")
        tag = strip_nul(item).strip()
        if not tag:
            continue
        if len(tag) > _TAG_MAX_LEN:
            raise ValueError("单个标签不能超过 50 个字")
        cleaned.append(tag)
    if len(cleaned) > _TAG_MAX_COUNT:
        raise ValueError("标签不能超过 30 个")
    return cleaned or None


def _as_date(value: Any) -> date | None:
    """读已落库的日期。坏值当没有，避免编辑其它字段时被历史脏数据打断。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        match = _DATE_RE.match(value.strip())
        if match is None:
            return None
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    return None


def _attr(current: Any, name: str) -> Any:
    if current is None:
        return None
    if isinstance(current, Mapping):
        return current.get(name)
    return getattr(current, name, None)


def _iso(value: Any) -> str | None:
    parsed = _as_date(value)
    return parsed.isoformat() if parsed is not None else None
