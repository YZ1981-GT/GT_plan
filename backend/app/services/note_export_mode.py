# -*- coding: utf-8 -*-
"""附注 Word 导出：排版模式的单一判定、模板缺失错误、导出提醒的编码。

spec: note-word-export-entry-unification（R1 / R2.5 / R3.3 / R4.2 / R5.2）

生成附注 Word 的入口（交付中心「生成附注」、一键生成全套、附注编辑页导出、项目附注导出、组合导出包、
底稿批量导出）都从 ``resolve_note_export_mode`` 取排版模式；其他模块不得再根据
``USE_TEMPLATE_FILL_SERVICE`` 自行推算（守卫 ``tests/test_note_export_mode_single_source.py``）。
改造前 4 个入口不传模式、落到 ``NoteWordExporter.export`` 的默认值 ``programmatic``，同一份附注
从不同入口导出得到两种排版。
"""
from __future__ import annotations

import base64
import json
from typing import Iterable, Literal

NoteExportMode = Literal["template", "programmatic"]
NOTE_EXPORT_MODES: tuple[str, str] = ("template", "programmatic")

#: 直接返回文件流的两个端点只能经响应头带回导出提醒（前端同名常量在 ``services/noteWordExport.ts``）
WARNINGS_HEADER = "X-Note-Export-Warnings"
#: 反向代理的响应头缓冲默认只有 4~8 KB，超过会直接 502 ⇒ 编码后的长度设上限
WARNINGS_HEADER_MAX_CHARS = 2048

_TEMPLATE_LABELS = {"soe": "国企", "listed": "上市"}
_SCOPE_LABELS = {"standalone": "单体", "consolidated": "合并"}


class NoteTemplateMissingError(FileNotFoundError):
    """附注模板文件缺失。消息只含模板类型与口径；服务器上的绝对路径只写日志，不随错误返回给用户。"""


def template_missing_message(variant_key: str) -> str:
    """``soe_standalone`` → 「附注模板文件缺失（国企单体附注模板）…」。"""
    template_type, _, scope = (variant_key or "").partition("_")
    label = f"{_TEMPLATE_LABELS.get(template_type, template_type)}{_SCOPE_LABELS.get(scope, scope)}"
    return f"附注模板文件缺失（{label}附注模板），未生成文件；请联系管理员补齐模板后再导出"


def resolve_note_export_mode(explicit: str | None = None) -> NoteExportMode:
    """附注 Word 的排版模式：显式指定优先，否则按 ``settings.USE_TEMPLATE_FILL_SERVICE``。

    显式值只能是 ``template`` / ``programmatic``，其他值抛 ``ValueError``（路由转 422）。
    空串按未指定处理，与改造前交付中心对请求体 ``mode`` 的处理一致。
    """
    if explicit is None or explicit == "":
        from app.core.config import settings

        return "template" if settings.USE_TEMPLATE_FILL_SERVICE else "programmatic"
    if explicit in NOTE_EXPORT_MODES:
        return explicit  # type: ignore[return-value]
    raise ValueError(f"不支持的附注导出模式「{explicit}」，只能是 template 或 programmatic")


def _clean(warnings: Iterable[object] | None) -> list[str]:
    return [text for text in (str(w).strip() for w in (warnings or [])) if text]


def encode_export_warnings(
    warnings: Iterable[object] | None, *, max_chars: int = WARNINGS_HEADER_MAX_CHARS
) -> str | None:
    """导出提醒 → 响应头的值：base64url(UTF-8 JSON ``{"items": [...], "omitted": N}``)，去掉末尾 ``=``。

    没有提醒返回 None（不发这个头）。编码后超过 ``max_chars`` 时从末尾开始丢条目，``omitted``
    记丢掉的条数，前端据此提示「另有 N 条」。
    """
    items = _clean(warnings)
    if not items:
        return None
    total = len(items)
    while True:
        payload = json.dumps(
            {"items": items, "omitted": total - len(items)}, ensure_ascii=False, separators=(",", ":")
        )
        encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
        if len(encoded) <= max_chars or not items:
            return encoded
        items = items[:-1]


def decode_export_warnings(value: str | None) -> tuple[list[str], int]:
    """``encode_export_warnings`` 的逆运算（测试与验收探针用；前端 ``readExportWarnings`` 同口径）。"""
    if not value:
        return [], 0
    data = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8"))
    return [str(item) for item in data.get("items", [])], int(data.get("omitted", 0))


def warnings_headers(warnings: Iterable[object] | None) -> dict[str, str]:
    """下载响应要加的头：有提醒时 ``{WARNINGS_HEADER: 编码值}``，否则空字典。"""
    encoded = encode_export_warnings(warnings)
    return {WARNINGS_HEADER: encoded} if encoded else {}


def warnings_text(warnings: Iterable[object] | None) -> str | None:
    """组合导出包 / 底稿批量导出包里的提醒文件正文；没有提醒返回 None（不写文件）。"""
    items = _clean(warnings)
    if not items:
        return None
    return "\n".join(["附注导出提醒（不影响本次导出）", "", *(f"- {item}" for item in items), ""])
