from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class NoteWordExportRequest(BaseModel):
    """附注 Word 预览确认与下载共用请求。"""

    sections: list[str] | None = None
    #: 模板排版本来就按规则省略空章节与空表，此字段只影响程序化排版（保留兼容）
    skip_empty: bool = False
    confirmation_token: str | None = None
    #: 排版模式；不传时跟随 USE_TEMPLATE_FILL_SERVICE（spec note-word-export-entry-unification R1）
    mode: Literal["template", "programmatic"] | None = Field(default=None)
    #: 合并项目的中间层汇总节点；不传 = 企业树根节点（spec consol-five-feature-closure R2.4）
    node_key: str | None = Field(default=None, max_length=200)

    @field_validator("mode", mode="before")
    @classmethod
    def blank_mode_follows_default(cls, value):  # noqa: ANN001, ANN206 - Pydantic before validator
        """旧客户端会发送空字符串；与统一 resolver 一致，按未指定处理。"""
        return None if isinstance(value, str) and not value.strip() else value
