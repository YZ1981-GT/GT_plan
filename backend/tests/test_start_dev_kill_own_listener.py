"""start-dev.bat :kill_own_listener 只结束本仓库自己的监听进程。

IDE 终端里的 npm run dev / 手工拉起的 run_uvicorn 没有 GT-Frontend / GT-Backend
窗口标题。旧启动器把这种存活监听当成未知进程，端口不放，后端在启动前就退出。
本守卫从 bat 原样提取命令：命令行带 run_uvicorn.py 的监听要被杀掉，旁边一个
无关监听必须还在。
"""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BAT = REPO_ROOT / "start-dev.bat"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="netstat/taskkill")

_LISTENER = """
import socket
import sys
import time

sock = socket.socket()
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.bind(("127.0.0.1", int(sys.argv[1])))
sock.listen(1)
time.sleep(40)
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _alive(pid: int) -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}"],
        capture_output=True, text=True, errors="replace",
    )
    return str(pid) in out.stdout


def _listening(port: int) -> bool:
    out = subprocess.run(
        ["netstat", "-ano"], capture_output=True, text=True, errors="replace",
    ).stdout
    return re.search(rf"^\s*TCP\s+\S+:{port}\s+\S+\s+LISTENING\s+", out, re.M) is not None


def _command(port: int, root: str) -> str:
    text = BAT.read_bytes().decode("ascii")
    section = re.search(r"^:kill_own_listener\r?\n(.*?)^exit /b 0", text, re.M | re.S)
    assert section, "start-dev.bat 缺少 :kill_own_listener"
    call = re.search(
        r'^powershell\b[^"\r\n]*?\s-Command\s+"(.*?)"', section.group(1), re.M | re.S,
    )
    assert call, ":kill_own_listener 必须是单次 powershell 调用"
    body = call.group(1)
    assert "!" not in body, "延迟展开会吃掉 powershell 里的 !"
    return body.replace("%~1", str(port)).replace("%~2", root)


def test_kill_own_listener_spares_unrelated_process(tmp_path: Path) -> None:
    script = tmp_path / "listen.py"
    script.write_text(_LISTENER, encoding="utf-8")
    own_port, other_port = _free_port(), _free_port()
    own = subprocess.Popen([sys.executable, str(script), str(own_port), "run_uvicorn.py"])
    other = subprocess.Popen([sys.executable, str(script), str(other_port), "leave-me"])
    try:
        deadline = time.time() + 10
        while time.time() < deadline and not (_listening(own_port) and _listening(other_port)):
            time.sleep(0.1)
        assert _listening(own_port) and _listening(other_port)

        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _command(own_port, str(tmp_path))],
            capture_output=True, text=True, errors="replace", timeout=30,
        )
        deadline = time.time() + 10
        while time.time() < deadline and _alive(own.pid):
            time.sleep(0.1)
        assert not _alive(own.pid), "带 run_uvicorn.py 的监听没有被清掉"
        assert not _listening(own_port)

        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _command(other_port, str(tmp_path))],
            capture_output=True, text=True, errors="replace", timeout=30,
        )
        assert _alive(other.pid), "无关监听被误杀"
        assert _listening(other_port)
    finally:
        for proc in (own, other):
            if proc.poll() is None:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/F", "/T"], capture_output=True)
