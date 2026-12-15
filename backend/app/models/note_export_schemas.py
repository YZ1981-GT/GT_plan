from __future__ import annotations

from pydantic import BaseModel, Field


class NoteWordExportRequest(BaseModel):
    """附注 Word 预览确认与下载共用请求。"""

    sections: list[str] | None = None
    skip_empty: bool = False
    confirmation_token: str | None = None
