"""项目报表口径（单体 / 合并）判定与「合并项目请走合并模块」提示的单一来源。

合并项目（``projects.report_scope = 'consolidated'``）的试算表、报表、附注都由合并模块生成：合并试算
``consol_trial``、与单体共用的 ``financial_report`` 槽位、合并附注 ``consol_note_data``。单体链路（统一刷新的
试算表重算 / 报表生成 / 公式推送 / 附注刷新，以及单体报表引擎）按本项目自己的四表库与 ``trial_balance``
取数，合并项目没有这些数据，照常执行会把合并报表写成 0（2026-12-21 重庆医药集团实测 financial_report 420 行全 0）。
"""
from __future__ import annotations

from typing import Any

CONSOLIDATED = "consolidated"


def is_consolidated_scope(report_scope: Any) -> bool:
    """``report_scope`` 是否为合并（不区分大小写、忽略首尾空白；非字符串一律不是）。"""
    return isinstance(report_scope, str) and report_scope.strip().lower() == CONSOLIDATED


def consol_refresh_all_endpoint(project_id: Any, year: Any) -> str:
    """合并模块全量刷新端点（``routers/consol_refresh.trigger_refresh_all``）。"""
    return f"POST /api/consolidation/{project_id}/{year}/refresh-all"


def consolidated_refresh_hint(project_id: Any, year: Any) -> str:
    """合并项目碰到单体链路时给用户的统一提示。"""
    return f"合并项目的报表由合并模块生成，请用合并模块的全量刷新（{consol_refresh_all_endpoint(project_id, year)}）"
