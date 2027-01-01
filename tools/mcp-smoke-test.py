#!/usr/bin/env python3
"""MCP 服务器冒烟测试 — initialize + list_tools + 代表性 tool call。

所有 MCP 都在本机启动，不经 Docker（Docker 版会把宿主代理地址注入容器、
IDE 重启后容器不退出）。一次性前置安装：
  uv tool install postgres-mcp==0.4.0
  gh release download v2.4.2 -R github/github-mcp-server -p github-mcp-server_Windows_x86_64.zip
    （按同一发布的 checksums 校验后，把 github-mcp-server.exe 解压到 %USERPROFILE%\\.local\\bin）
  copy tools\\mcp\\github-mcp.cmd %USERPROFILE%\\.local\\bin\\
  gh auth login   （github-mcp.cmd 启动时取 gh 的令牌，令牌不落盘）
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
NPX = r"C:\Program Files\nodejs\npx.cmd"
PYTHON = sys.executable
POSTGRES_MCP = shutil.which("postgres-mcp") or "postgres-mcp"
DATABASE_URI = "postgresql://postgres:postgres@127.0.0.1:5432/audit_platform"

# (name, command, args, env, probe_tool, probe_args)
SERVERS: list[tuple[str, str, list[str], dict[str, str] | None, str | None, dict | None]] = [
    (
        "gt-plan",
        PYTHON,
        [str(ROOT / "tools" / "gt-plan-mcp" / "server.py")],
        {"GT_PLAN_ROOT": str(ROOT)},
        "wp_lookup",
        {"wp_code": "H1"},
    ),
    (
        "postgres",
        POSTGRES_MCP,
        ["--access-mode=restricted"],
        {"DATABASE_URI": DATABASE_URI},
        "list_schemas",
        {},
    ),
    (
        "postgres-sql",
        POSTGRES_MCP,
        ["--access-mode=restricted"],
        {"DATABASE_URI": DATABASE_URI},
        "execute_sql",
        {"sql": "SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = 'public'"},
    ),
    (
        "docker-mcp",
        NPX,
        ["-y", "mcp-docker-server"],
        None,
        "list_containers",
        {"all": False},
    ),
    (
        "context7",
        NPX,
        ["-y", "@upstash/context7-mcp"],
        os.environ.get("CONTEXT7_API_KEY")
        and {"CONTEXT7_API_KEY": os.environ["CONTEXT7_API_KEY"]}
        or None,
        "resolve-library-id",
        {"libraryName": "vue", "query": "vue 3"},
    ),
    (
        "github",
        "cmd",
        ["/c", "github-mcp.cmd", "--read-only", "--toolsets=issues,pull_requests,repos"],
        None,
        "search_repositories",
        {"query": "github-mcp-server user:github", "perPage": 1},
    ),
    (
        "codegraph",
        NPX,
        [
            "-y",
            "@colbymchenry/codegraph",
            "serve",
            "--mcp",
            "--no-watch",
            "--path",
            str(ROOT),
        ],
        {"NODE_OPTIONS": "--max-old-space-size=512"},
        "codegraph_status",
        {},
    ),
]


async def probe_server(
    name: str,
    command: str,
    args: list[str],
    env: dict[str, str] | None,
    probe_tool: str | None,
    probe_args: dict | None,
) -> dict:
    merged_env = {**os.environ, **(env or {})}
    params = StdioServerParameters(command=command, args=args, env=merged_env)
    result: dict = {"name": name, "ok": False, "tools": [], "probe": None, "error": None}
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                result["tools"] = [t.name for t in tools_resp.tools]
                result["ok"] = len(result["tools"]) > 0

                if probe_tool and probe_tool in result["tools"]:
                    try:
                        call = await session.call_tool(
                            probe_tool, arguments=probe_args or {}
                        )
                        text_parts = [
                            c.text for c in call.content if hasattr(c, "text") and c.text
                        ]
                        result["probe"] = {
                            "tool": probe_tool,
                            "ok": not call.isError,
                            "preview": (text_parts[0][:300] if text_parts else str(call.content))[:300],
                        }
                    except Exception as exc:  # noqa: BLE001
                        result["probe"] = {"tool": probe_tool, "ok": False, "error": str(exc)}
                elif probe_tool is None:
                    result["probe"] = {"skipped": "no probe configured"}
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    return result


async def main() -> int:
    print("GT_plan MCP smoke test\n" + "=" * 40)
    failed = 0
    for entry in SERVERS:
        name, cmd, args, env, probe_tool, probe_args = entry
        print(f"\n[{name}] starting...")
        res = await probe_server(name, cmd, args, env, probe_tool, probe_args)
        if res["error"]:
            print(f"  FAIL initialize: {res['error']}")
            failed += 1
            continue
        print(f"  tools ({len(res['tools'])}): {', '.join(res['tools'][:8])}{'...' if len(res['tools']) > 8 else ''}")
        if res["probe"]:
            if res["probe"].get("skipped"):
                print(f"  probe: skipped (tools/list only)")
            elif res["probe"].get("ok"):
                print(f"  probe {res['probe']['tool']}: OK")
                preview = res["probe"].get("preview", "")
                if preview:
                    print(f"    preview: {preview[:120]}...")
            else:
                err = res["probe"].get("error") or res["probe"].get("preview")
                print(f"  probe {res['probe'].get('tool')}: FAIL — {err}")
                if name == "github":
                    print("    (github-mcp.cmd 取 gh 的令牌：先确认 gh auth status 已登录)")
                failed += 1
        if not res["ok"]:
            failed += 1
    print("\n" + "=" * 40)
    if failed:
        print(f"FAILED: {failed} server(s)")
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
