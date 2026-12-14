"""附件原件取件与提取的共享入口（spec ocr-unified-source-closure 任务 6 收敛）。

``attachment_ocr_worker`` 自带同名的 ``fetch_original_bytes`` / ``extract_attachment``
（worker 层保留私有实现以隔离启动依赖）；本模块是给 **service 层**（ocr_fields_service /
confirmation_reply_ocr 等）复用的同一入口，内部直接委托 worker 的实现——
保证「下载字节 + 提取管线」全平台只有一份行为，调用方打桩也只需认一处语义。

不 import worker 的启动/主循环部分（那些在 worker 模块函数内惰性加载），
模块级 import 本 worker 模块无副作用。
"""
from __future__ import annotations

from typing import Any

from app.workers.attachment_ocr_worker import (  # noqa: F401 — re-export
    extract_attachment,
    fetch_original_bytes,
)


async def extract_original(file_name: str, content: bytes) -> Any:
    """字节 → 提取管线（委托 worker 的 extract_attachment，行为单一来源）。"""
    return await extract_attachment(file_name, content)