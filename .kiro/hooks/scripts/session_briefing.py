# -*- coding: utf-8 -*-
"""SessionStart 简报：输出 git 状态 + 活跃 spec 摘要 + 上一条指令完成情况，供模型开场即带项目上下文。

由 .kiro/hooks/session-start-briefing.json 调用。任何一步失败都不阻塞会话启动（exit 0）：
git / spec 段失败静默跳过，「上一条指令完成情况」出错时输出一行提示。输出控制在 ~60 行内，避免撑爆上下文。
「上一条指令完成情况」的判定见同目录 last_instruction.py（会话记录读取在 session_log.py）。
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # .kiro/hooks/scripts -> 仓库根


def run(cmd, timeout=15):
    try:
        out = subprocess.run(
            cmd, cwd=ROOT, capture_output=True, timeout=timeout, shell=True
        )
        return out.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def main():
    lines = ["[session-briefing] 项目状态自动简报："]

    # 1. git 分支与近期提交
    branch = run("git rev-parse --abbrev-ref HEAD")
    head = run('git log -1 --format="%h %ad %s" --date=short')
    ahead = run("git rev-list --count @{u}..HEAD 2>nul")
    dirty = run("git status --porcelain 2>nul")
    n_dirty = len(dirty.splitlines()) if dirty else 0
    lines.append(f"git: 分支={branch or '?'} | 未推送={ahead or '?'} 提交 | 工作树脏文件={n_dirty}")
    if head:
        lines.append(f"最近提交: {head[:120]}")

    # 2. 最近修改的 spec tasks.md（推断当前活跃工作）
    specs_dir = ROOT / ".kiro" / "specs"
    if specs_dir.is_dir():
        candidates = []
        for d in specs_dir.iterdir():
            if not d.is_dir() or d.name.startswith("_"):
                continue
            tasks = d / "tasks.md"
            if tasks.exists():
                candidates.append((tasks.stat().st_mtime, d.name, tasks))
        candidates.sort(reverse=True)
        if candidates:
            import datetime
            recent = candidates[:3]
            lines.append("最近改动的 spec（mtime 倒序前 3）:")
            for mtime, name, tasks in recent:
                dt = datetime.datetime.fromtimestamp(mtime).strftime("%m-%d")
                text = tasks.read_text(encoding="utf-8", errors="replace")
                done = text.count("- [x]")
                total = done + text.count("- [ ]")
                lines.append(f"  - {name}（tasks {done}/{total}，最后改动 {dt}）")

    # 3. 上一条指令完成情况：从会话记录找上一会话的用户指令，没做完就要求本次会话接着做
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from last_instruction import briefing_lines, read_stdin_json

        hook = read_stdin_json()  # SessionStart 载荷：session_id / cwd
        lines.extend(briefing_lines(hook, cwd=str(hook.get("cwd") or ROOT)))
    except Exception as exc:  # 出错要看得见：整段静默消失会被当成「上一条指令没有遗留」
        lines.append(f"上一条指令完成情况：判定出错（{type(exc).__name__}: {str(exc)[:80]}），"
                     "可运行 python .kiro/hooks/scripts/last_instruction.py 排查")

    # 4. 提示（固定文案，帮助模型遵循工作流）
    lines.append(
        "提示：详细规范见 #memory/#conventions/#dev-history；"
        "改动前按 memory.md 铁律判断是否需要 spec；临时产物放仓库根 tmp_<任务名>/。"
    )

    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    # stdout 以 UTF-8 重绑：Kiro 捕获管道按 UTF-8 解码，Windows 管道下
    # Python 默认用本地代码页(GBK/cp936)写中文 ⇒ 乱码。环境变量须在解释器
    # 启动前设置才生效，事后 setdefault 是死代码，故改用 reconfigure。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
