"""底稿条目写入契约错误 → 404 / 409 与中文原因。

``ChecklistResponseWriter`` 从 active 底稿解析项目归属：底稿不存在 / 已删除、或调用方声明的项目与底稿归属不符时
抛窄业务异常。没有本处理器时这类异常落到泛型处理器变成 500，界面看不出是底稿状态问题
（spec checklist-response-write-contract-closure R2.5 / R5.3）。
"""
from __future__ import annotations

from fastapi import Request
from starlette.responses import JSONResponse

from app.services.checklist_response_writer import (
    ChecklistResponseProjectMismatch,
    ChecklistResponseWriterError,
)


async def checklist_response_writer_error_handler(
    _request: Request, exc: ChecklistResponseWriterError
) -> JSONResponse:
    if isinstance(exc, ChecklistResponseProjectMismatch):
        status, code, message = 409, "WORKPAPER_PROJECT_MISMATCH", "底稿所属项目与请求不一致，本次未保存"
    else:
        status, code, message = 404, "WORKPAPER_NOT_FOUND", "底稿不存在或已删除，本次未保存"
    return JSONResponse(status_code=status, content={"code": status, "error_code": code, "message": message})
