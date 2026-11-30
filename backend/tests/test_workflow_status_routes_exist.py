"""工作流进度条「下一步」按钮的跳转路径必须是前端真实存在的路由。

2026-11-30 浏览器全链路走查：报表页工作流条「生成附注」跳到 ``/projects/{id}/disclosure``，
前端只有 ``projects/:projectId/disclosure-notes`` ⇒ 直接落到 404 页。
本守卫从 ``workflow_status.py`` 源码取出全部 ``/projects/{project_id}/<段>`` 路径，
逐个到前端 ``router/domains/*.ts`` 里找 ``projects/:projectId/<段>`` 声明。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_SRC = ROOT / "backend" / "app" / "routers" / "workflow_status.py"
ROUTER_DIR = ROOT / "audit-platform" / "frontend" / "src" / "router" / "domains"

_ROUTE_RE = re.compile(r'"route":\s*f"/projects/\{project_id\}/([\w\-/]+)"')
_FRONT_RE = re.compile(r"path:\s*'projects/:projectId/([\w\-/]+)'")


def _backend_routes() -> list[str]:
    return _ROUTE_RE.findall(WORKFLOW_SRC.read_text(encoding="utf-8"))


def _frontend_routes() -> set[str]:
    found: set[str] = set()
    for f in ROUTER_DIR.glob("*.ts"):
        found.update(_FRONT_RE.findall(f.read_text(encoding="utf-8")))
    return found


def test_backend_next_actions_extracted() -> None:
    """防空转：六步里至少五个下一步动作能被抽出来。"""
    routes = _backend_routes()
    assert len(routes) >= 5, routes
    assert "disclosure-notes" in routes


def test_frontend_routes_extracted() -> None:
    front = _frontend_routes()
    assert {"reports", "workpapers", "disclosure-notes", "mapping"} <= front, sorted(front)


def test_every_next_action_route_exists_in_frontend() -> None:
    front = _frontend_routes()
    missing = [r for r in _backend_routes() if r not in front]
    assert missing == [], f"工作流下一步跳转到前端不存在的路由：{missing}"
