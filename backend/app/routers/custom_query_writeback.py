"""高级查询：退役写入口的 410 兼容桩（独立 router 模块）。

从 ``routers/custom_query.py`` 抽出；advanced-query-safety-and-consistency-closure
R1 把三个写端点统一退役为 410。2026-12-27 死代码清退批删除了退役前留体的
``writeback_preview`` / ``writeback_confirm`` 处理器与配套请求模型 / helper
（``WritebackTargetSpec`` / ``WritebackPreviewRequest`` / ``WritebackConfirmRequest`` /
``_validate_note_writeback_targets`` / ``_writer_http_error`` / ``_to_writeback_targets``）
—— 它们的唯一调用方是已退役的路由自身，路由桩不再触达 snapshot_writer、审计或 outbox。

`custom_query` 对本模块仅 re-export ``writeback_retired_error``（cell-writeback 桩共用）。

_Requirements: 9.1, 9.2, 9.3, 9.4, 9.5（R1 HTTP 回写面退役）
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/custom-query", tags=["custom-query"])

WRITEBACK_RETIRED_DETAIL = {
    "error_code": "ADVANCED_QUERY_WRITEBACK_RETIRED",
    "message": "高级查询写回已下线，请在来源业务页面完成编辑或发布",
    "replacement": "使用查询结果的“打开”进入底稿、附注、调整分录或报表页面",
}


def writeback_retired_error() -> HTTPException:
    """统一的 410 契约；退役桩不得声明数据库、认证或请求体依赖。"""
    return HTTPException(status_code=410, detail=WRITEBACK_RETIRED_DETAIL)


@router.post("/writeback-preview", status_code=410)
async def writeback_preview_gone():
    raise writeback_retired_error()


@router.post("/writeback-confirm", status_code=410)
async def writeback_confirm_gone():
    raise writeback_retired_error()
