# -*- coding: utf-8 -*-
"""开场简报「上一条指令完成情况」：找出上一会话里用户交代的指令，判断做完没有、还剩什么。

数据源是 Kiro 会话记录 ~/.kiro/sessions/<工作区哈希>/sess_*/{session.json,messages.jsonl}。
messages.jsonl 每行 {"id","timestamp"(UTC),"payload":{"type":...}}，2026-12-16 抽查 40 个会话核实：
- 每条 user 记录（用户原文，不含钩子注入）开启一轮，之后依次是 turn_start、UserPromptSubmit 钩子、
  assistant（operationType=Say 是回复，Reasoning 是思考）、tool_call / tool_result、Stop 钩子
  （ContextualHookInvoked，hookId=<钩子文件>#hook-N）和钩子续跑的回复、turn_end
- turn_end.stopReason：end_turn 正常结束 / cancelled 被打断 / error 出错（多为上下文超限 400）/ max_tokens / tool_use
- Stop 钩子只在模型正常停下时触发 ⇒ 钩子触发之后才 cancelled 的轮次，正文已经做完（打断的是钩子续跑）
- id 以 summary_ 开头的 assistant 是上下文压缩摘要；pending_interaction 没等到 interaction_resolved = 停在等用户回答
- 钩子 stdin（SessionStart）= {"session_id","hook_event_name","cwd"}（Kiro 扩展 bor()），据此排除当前会话

进度记录：Stop 钩子「记录指令进度」（.kiro/hooks/instruction-progress.json）让模型每轮在回复里写一行
「【指令进度】已完成：…；剩余：…」，这里取最后一行判断还剩什么；没有这行时退回看最后一轮怎么结束、
任务清单（todo_list 最后一次结果）和最后回复里提到的剩余事项。

调试：python last_instruction.py [--session <当前会话 id>] [--cwd <工作区>]
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SESSIONS_ROOT = HOME / ".kiro" / "sessions"
HANDOFF_CONSUMED = HOME / ".kiro" / "hooks" / "state" / "handoff-consumed"
USER_HOOK_DIR = HOME / ".kiro" / "hooks"

#: 上下文守卫在 400 后自动新开会话时发的开场白（~/.kiro/hooks/scripts/context_guard_watch.py 的 KICKOFF）
KICKOFF_PREFIX = "继续上一会话未完成的任务"
PROGRESS_MARK = "【指令进度】"
RUNNING_WINDOW = 600         # 最后一轮没结束、且 10 分钟内还在写 ⇒ 正在运行的并发会话
MAX_AGE = 72 * 3600          # 超过 3 天的会话只提示、不要求续做
MAX_SCAN = 40                # 最多往回看几个会话
TAIL_BYTES = 262_144         # 判断会话是否在运行只读文件尾部
SUBSTANTIVE_MIN_CHARS = 16   # 去掉标点后短于此的消息（「继续」「推送」）算对上一条指令的跟进
CHAIN_MAX_DEPTH = 4          # 400 续接链最多往回追几层

_WANTED = {"user", "turn_start", "turn_end", "assistant", "tool_call", "tool_result",
           "ContextualHookInvoked", "pending_interaction", "interaction_resolved"}
_HEAD_RE = re.compile(r'^\{"id":"((?:[^"\\]|\\.)*)","timestamp":"([^"]*)","payload":\{"type":"(\w+)"')
_STOP_RE = re.compile(r'"stopReason":"(\w+)"')
_STRIP_RE = re.compile(r"[\s\u3000，。！？、；：,.!?;:~～…·`*\"'“”‘’()（）\[\]【】<>《》\-]+")
#: 回复里「还有事没做完」的说法。「还没」「下一步」误报多（「PR 还没开」「下一步可以开 PR」多是建议），不收
_LEFT_RE = re.compile(
    r"剩余|还剩|未完成|没完成|没做完|尚未|仍未|待办|遗留|下个会话|新会话|新开会话|未核实"
    r"|待你|需要你|等你|待确认|拍板|没做[：:]|未做[：:]"
)
#: 上游报错原文（400 超限），不是模型的回复
_ERROR_MARKS = ("context length", "BadRequestError", "上游返回 400")
_WAIT_RE = re.compile(r"待你|等你|需你|需要你|请你|待用户|等用户|待确认|拍板")
_NONE_LEFT = {"无", "没有", "暂无", "无剩余", "-", "—", "none"}


def _epoch(ts) -> float:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # 多段内容：只要文字段
        parts = [str(c.get("text") or "") if isinstance(c, dict) else str(c) for c in content]
        return "\n".join(p for p in parts if p)
    return ""


def _json_obj(content):
    if isinstance(content, dict):
        return content
    if isinstance(content, str) and content.lstrip().startswith("{"):
        try:
            return json.loads(content)
        except ValueError:
            return None
    return None


def _clip(text, n: int) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= n else one[: n - 1] + "…"


def _ago(seconds: float) -> str:
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} 分钟前"
    if seconds < 86400:
        return f"{int(seconds // 3600)} 小时前"
    return f"{int(seconds // 86400)} 天前"


def classify(text: str) -> str:
    """instruction 实质指令 / followup 跟进（继续、推送、选 A…）/ kickoff 400 续接开场白 / ignore。"""
    t = (text or "").strip()
    if not t or t.startswith("<HOOK_INSTRUCTION>"):
        return "ignore"
    if t.startswith(KICKOFF_PREFIX):
        return "kickoff"
    return "instruction" if len(_STRIP_RE.sub("", t)) >= SUBSTANTIVE_MIN_CHARS else "followup"


class StopHooks:
    """按钩子文件里的 trigger 认出哪些 ContextualHookInvoked 是 Stop 钩子。"""

    def __init__(self, hook_dirs):
        self.files: set[str] = set()
        self.stop_ids: set[str] = set()
        for d in hook_dirs:
            try:
                files = sorted(Path(d).glob("*.json"))
            except OSError:
                continue
            for f in files:
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                key = os.path.normcase(os.path.abspath(f))
                self.files.add(key)
                hooks = data.get("hooks") if isinstance(data, dict) else None
                for i, h in enumerate(hooks if isinstance(hooks, list) else []):
                    if isinstance(h, dict) and h.get("trigger") == "Stop":
                        self.stop_ids.add(f"{key}#hook-{i}")

    def is_stop(self, payload: dict, has_said: bool) -> bool:
        path, sep, idx = str(payload.get("hookId") or "").rpartition("#hook-")
        if sep and path:
            key = os.path.normcase(os.path.abspath(path))
            if key in self.files:
                return f"{key}#hook-{idx}" in self.stop_ids
        # 钩子文件读不到（已删 / 改名）：Stop 钩子只会在模型本轮说过话之后触发，提问类钩子都在一轮开头
        return has_said and payload.get("hookActionType") == "askAgent"


@dataclass
class Turn:
    """一轮 = 一条用户消息及其后的全部记录。"""

    text: str
    ts: float
    kind: str
    attachments: int = 0
    end: str | None = None        # turn_end.stopReason；None = 这一轮没结束
    stop_hooked: bool = False     # Stop 钩子已触发 = 模型正常停下过
    says: list = field(default_factory=list)      # [(时间, 回复正文, 是否在 Stop 钩子之后)]
    todo: dict | None = None      # 这一轮最后一次任务清单结果
    pending: dict = field(default_factory=dict)   # 还没答复的提问 toolCallId → 问题
    last_ts: float = 0.0

    def final_reply(self) -> str:
        """正文的最后一条回复（Stop 钩子续跑之前，跳过上游报错原文）；正文没说话就取最后一条。"""
        said = [s for s in self.says if not any(m in s[1] for m in _ERROR_MARKS)]
        pick = [s for s in said if not s[2]] or said
        return pick[-1][1] if pick else ""


def _iter_records(mj: Path, todo_ids: set):
    """产出 (id, 时间, 类型, payload)；思考、普通工具结果等大记录不解析。"""
    with mj.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = _HEAD_RE.match(line)
            if m:  # 快速路径：紧凑 JSON 的记录头就带类型，格式变了再走完整解析
                rid, ptype = m.group(1), m.group(3)
                if ptype not in _WANTED:
                    continue
                if ptype == "assistant" and '"operationType":"Reasoning"' in line:
                    continue
                if ptype == "tool_call" and '"toolName":"todo_list"' not in line[:800]:
                    continue
                if ptype == "tool_result" and rid.removesuffix("-result") not in todo_ids:
                    continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            p = obj.get("payload") if isinstance(obj, dict) else None
            if not isinstance(p, dict) or p.get("type") not in _WANTED:
                continue
            ptype = p["type"]
            if ptype == "tool_call" and p.get("toolName") != "todo_list":
                continue
            if ptype == "tool_result" and str(p.get("toolCallId") or "") not in todo_ids:
                continue
            yield str(obj.get("id") or ""), _epoch(obj.get("timestamp")), ptype, p


def parse_turns(mj: Path, stop_hooks: StopHooks) -> list[Turn]:
    turns: list[Turn] = []
    todo_ids: set[str] = set()
    cur: Turn | None = None
    try:
        for rid, ts, ptype, p in _iter_records(mj, todo_ids):
            if ptype == "user":
                text = _text(p.get("content")).strip()
                att = len(p.get("images") or []) + len(p.get("documents") or [])
                kind = classify(text) if text or not att else "followup"  # 只发了截图也算跟进
                if kind == "ignore":
                    continue  # 不是用户本人的输入：后面的记录仍归上一轮
                cur = Turn(text=text, ts=ts, kind=kind, attachments=att, last_ts=ts)
                turns.append(cur)
                continue
            if cur is None:
                continue
            cur.last_ts = max(cur.last_ts, ts)
            if ptype == "turn_end":
                cur.end = str(p.get("stopReason") or "unknown")
            elif ptype == "ContextualHookInvoked":
                if stop_hooks.is_stop(p, has_said=bool(cur.says)):
                    cur.stop_hooked = True
            elif ptype == "assistant":
                if rid.startswith("summary_") or p.get("operationType") not in (None, "", "Say"):
                    continue
                content = p.get("content")
                if isinstance(content, str) and content.strip():
                    cur.says.append((ts, content, cur.stop_hooked))
            elif ptype == "tool_call":
                if p.get("toolCallId"):
                    todo_ids.add(str(p["toolCallId"]))
            elif ptype == "tool_result":
                data = _json_obj(p.get("content"))
                if isinstance(data, dict) and isinstance(data.get("tasks"), list):
                    cur.todo = data
            elif ptype == "pending_interaction":
                cur.pending[str(p.get("toolCallId") or rid)] = str(p.get("question") or "")
            elif ptype == "interaction_resolved":
                cur.pending.pop(str(p.get("toolCallId") or ""), None)
    except OSError:
        pass
    return turns


@dataclass
class Tail:
    """只读文件尾部得到的会话概况（选会话用，不做完整解析）。"""

    open_turn: bool       # 最后一个 turn_start 之后还没有 turn_end
    last_ts: float        # 最后一条对话活动的时间（重新打开会话追加的 session_start 不算）
    mtime: float
    last_stop: str        # 最后一个 turn_end 的 stopReason


def read_tail(mj: Path) -> Tail | None:
    try:
        st = mj.stat()
        with mj.open("rb") as fh:
            if st.st_size > TAIL_BYTES:
                fh.seek(st.st_size - TAIL_BYTES)
                fh.readline()  # 丢掉被截断的半行
            data = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    last_start = last_end = -1
    last_ts, last_stop = 0.0, ""
    for i, line in enumerate(data.splitlines()):
        m = _HEAD_RE.match(line)
        if m:
            ts, ptype = m.group(2), m.group(3)
        else:
            try:
                obj = json.loads(line)
                ts, ptype = obj.get("timestamp"), (obj.get("payload") or {}).get("type")
            except (ValueError, AttributeError):
                continue
        if ptype == "turn_start":
            last_start = i
        elif ptype == "turn_end":
            last_end = i
            sm = _STOP_RE.search(line)
            last_stop = sm.group(1) if sm else ""
        if ptype in ("user", "turn_start", "turn_end", "assistant", "tool_call", "tool_result"):
            last_ts = max(last_ts, _epoch(ts))
    open_turn = last_start > last_end or (last_start == -1 and last_end == -1)
    return Tail(open_turn, last_ts or st.st_mtime, st.st_mtime, last_stop)


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _session_dirs(ws: Path) -> list[Path]:
    try:
        return [d for d in ws.iterdir() if d.is_dir() and d.name.startswith("sess_")]
    except OSError:
        return []


def _meta(sd: Path) -> dict:
    try:
        data = json.loads((sd / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _norm_path(p: str) -> str:
    return os.path.normcase(os.path.abspath(p)).rstrip("\\/") if p else ""


def workspace_dir(sessions_root: Path, session_id: str, cwd: str) -> Path | None:
    """会话记录里本工作区的目录：有当前会话 id 直接定位，否则按 session.json 的 workspacePaths 匹配 cwd。"""
    try:
        ws_dirs = [d for d in sessions_root.iterdir() if d.is_dir()]
    except OSError:
        return None
    if session_id:
        for ws in ws_dirs:
            if (ws / session_id).is_dir():
                return ws
    want, best = _norm_path(cwd), None
    if not want:
        return None
    for ws in ws_dirs:
        for sd in sorted(_session_dirs(ws), key=_mtime, reverse=True)[:3]:
            paths = _meta(sd).get("workspacePaths") or []
            if any(_norm_path(str(p)) == want for p in paths if p):
                if best is None or _mtime(sd) > best[0]:
                    best = (_mtime(sd), ws)
                break
    return best[1] if best else None


def workspace_key(cwd: str) -> str:
    """与上下文守卫交接文件同一套命名（context_guard_resume.workspace_key_for）。"""
    try:
        real = os.path.realpath(cwd)
    except OSError:
        real = cwd
    return real.rstrip("\\/").lower().replace(":", "").replace("\\", "_").replace("/", "_")


def handoff_source(consumed_dir: Path, ws_key: str, first_ts: float) -> str:
    """400 续接会话开场时认领的交接摘要（归档名带认领时间）里记着来源会话 id。"""
    best = None
    try:
        files = list(consumed_dir.glob(f"{ws_key}-*.md"))
    except OSError:
        return ""
    for f in files:
        m = re.search(r"-(\d{8}-\d{6})\.md$", f.name)
        if not m:
            continue
        try:
            t = time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
        except (ValueError, OverflowError):
            continue
        if first_ts - 120 <= t <= first_ts + 600 and (best is None or abs(t - first_ts) < best[0]):
            best = (abs(t - first_ts), f)
    if best is None:
        return ""
    try:
        with best[1].open("r", encoding="utf-8", errors="replace") as fh:
            head = fh.readline()
    except OSError:
        return ""
    m = re.match(r"<!--\s*source_session:\s*(\S+)\s*-->", head)
    return m.group(1) if m else ""


OUTCOME_TEXT = {
    "interrupted": "最后一轮做到一半被打断",
    "overflow": "上下文超限（400）中断",
    "error": "最后一轮出错中断",
    "truncated": "最后一轮输出超长被截断",
    "abandoned": "最后一轮没有正常结束（窗口被关或进程退出）",
    "waiting": "停在等你回答提问",
}


def outcome_of(turns: list[Turn], tail: Tail, now: float) -> str:
    """最后一轮怎么结束的：normal / running / waiting / 以及 OUTCOME_TEXT 里的各种中断。"""
    last = turns[-1]
    if last.end is None:
        if now - tail.mtime < RUNNING_WINDOW:
            return "running"
        return "waiting" if last.pending else "abandoned"
    if last.end == "end_turn" or (last.end == "cancelled" and last.stop_hooked):
        return "waiting" if last.pending else "normal"
    if last.end == "error":
        said = last.says[-1][1] if last.says else ""
        return "overflow" if ("context length" in said or "input_tokens" in said) else "error"
    if last.end == "max_tokens":
        return "truncated"
    return "waiting" if last.pending else "interrupted"


def main_index(turns: list[Turn]) -> int | None:
    """最后一条实质指令所在轮；只有 400 续接开场白和跟进 ⇒ None（真正的指令在上一个会话里）。"""
    for i in range(len(turns) - 1, -1, -1):
        if turns[i].kind == "instruction":
            return i
    if any(t.kind == "kickoff" for t in turns):
        return None
    for i in range(len(turns) - 1, -1, -1):
        if turns[i].kind == "followup":
            return i
    return None


def parse_progress(line: str) -> tuple[str, str]:
    body = line.split(PROGRESS_MARK, 1)[1].strip().lstrip("*`：: ").strip()
    m = re.search(r"剩余\s*[:：]", body)
    done, left = (body[: m.start()], body[m.end():]) if m else (body, "")
    done = re.sub(r"^已完成\s*[:：]\s*", "", done.strip()).strip(" ；;，,。*`")
    return done, left.strip(" ；;，,。*`")


def span_progress(turns: list[Turn], start: int) -> dict | None:
    """从指令那一轮起最后一行【指令进度】。"""
    for ti in range(len(turns) - 1, start - 1, -1):
        for ts, text, _ in reversed(turns[ti].says):
            for line in reversed(text.splitlines()):
                if PROGRESS_MARK in line:
                    done, left = parse_progress(line)
                    return {"turn": ti, "ts": ts, "done": done, "left": left}
    return None


def span_todo(turns: list[Turn], start: int) -> dict | None:
    """从指令那一轮起最后一次任务清单结果（更早的清单属于更早的指令，不算）。"""
    for t in reversed(turns[start:]):
        if t.todo is not None:
            tasks = [x for x in t.todo.get("tasks") or [] if isinstance(x, dict)]
            left = [str(x.get("task_description") or "") for x in tasks if not x.get("completed")]
            return {"desc": str(t.todo.get("description") or ""), "total": len(tasks), "left": left}
    return None


def leftover_lines(text: str) -> list[str]:
    """回复里提到还没做完、要用户决定、留给下个会话的句子。"""
    out = []
    for raw in text.splitlines():
        if raw.lstrip().startswith(("|", "```")):  # 表格行（「| spec | 进度 | 剩余 |」）和代码块标记
            continue
        line = raw.strip().lstrip("-*>#•· ").strip()
        if len(line) < 6 or PROGRESS_MARK in line or line.startswith(("我的理解", "1. 目标", "2. 问题")):
            continue
        if _LEFT_RE.search(line):
            out.append(_clip(line, 140))
    return out


def span_leftovers(turns: list[Turn], start: int) -> list[str]:
    """最近一条提到剩余事项的正文回复里的句子（只看正文，不看 Stop 钩子续跑的编排器输出）。"""
    for t in reversed(turns[start:]):
        hits = leftover_lines(t.final_reply())
        if hits:
            return hits[-2:]
    return []


def _same_start(a: str, b: str) -> bool:
    """去掉标点后开头 30 个字相同（短的一方不足 30 字就比它的全长，至少 12 字）= 同一条指令重发。"""
    na, nb = _STRIP_RE.sub("", a), _STRIP_RE.sub("", b)
    n = min(30, len(na), len(nb))
    return n >= 12 and na[:n] == nb[:n]


def superseded(turns: list[Turn], upto: int) -> list[tuple[float, str]]:
    """同一会话里更早的指令：做到一半被打断，下一条又是别的实质指令（不是原样重发）。返回 (时间, 原话)。"""
    idx = [i for i, t in enumerate(turns[: upto + 1]) if t.kind == "instruction"]
    out = []
    for a, b in zip(idx, idx[1:]):
        last = turns[b - 1]  # a 这条指令的最后一轮（含其后的跟进）
        finished = last.end == "end_turn" or (last.end == "cancelled" and last.stop_hooked)
        if not finished and not _same_start(turns[a].text, turns[b].text):
            out.append((turns[a].ts, turns[a].text))
    return out[-2:]


def first_user(mj: Path, max_lines: int = 400) -> tuple[float, str] | None:
    """会话的第一条用户消息（判断一条指令是不是已在别的会话重新发起）。"""
    try:
        with mj.open("r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= max_lines:
                    break
                m = _HEAD_RE.match(line)
                if m and m.group(3) != "user":
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                p = obj.get("payload") if isinstance(obj, dict) else None
                if isinstance(p, dict) and p.get("type") == "user":
                    return _epoch(obj.get("timestamp")), _text(p.get("content")).strip()
    except OSError:
        pass
    return None


def judge(outcome: str, progress: dict | None, todo: dict | None, leftovers: list[str]) -> tuple[str, list[str]]:
    """done 已完成 / unfinished 未完成 / waiting 等用户决定 / unknown 不确定，附判定依据。"""
    reasons: list[str] = []
    by_outcome = None
    if outcome == "waiting":
        by_outcome = "waiting"
        reasons.append(OUTCOME_TEXT["waiting"])
    elif outcome in OUTCOME_TEXT:
        by_outcome = "unfinished"
        reasons.append(OUTCOME_TEXT[outcome])
    by_progress = None
    left = (progress or {}).get("left") or ""
    if left:
        if left.lower() in _NONE_LEFT or re.fullmatch(r"无[。.]?", left):
            by_progress = "done"
            reasons.append("进度记录写明没有剩余")
        elif _WAIT_RE.search(left):
            by_progress = "waiting"
            reasons.append("进度记录写明在等你决定")
        else:
            by_progress = "unfinished"
            reasons.append("进度记录写明还有剩余")
    todo_left = bool(todo and todo["left"])
    if todo_left:
        reasons.append(f"任务清单 {todo['total'] - len(todo['left'])}/{todo['total']} 项完成")
    if by_outcome == "unfinished":
        return "unfinished", reasons
    if "waiting" in (by_outcome, by_progress):
        return "waiting", reasons
    if by_progress == "unfinished":
        return "unfinished", reasons
    if by_progress == "done":
        return ("unknown" if todo_left else "done"), reasons
    if todo_left:
        return "unfinished", reasons
    if leftovers:
        reasons.append("最后回复提到还有没做的事")
        return "unknown", reasons
    reasons.append("最后一轮正常结束，回复里没提剩余事项")
    return "done", reasons


def _overflowed_before(first_ts: float, tails: dict, seen: set) -> Path | None:
    """兜底找续接来源：开场前 30 分钟内以 400 出错结束的会话里最近的一个。"""
    best = None
    for name, (sd, t) in tails.items():
        if name in seen or t.open_turn or t.last_stop != "error":
            continue
        if first_ts - 1800 <= t.last_ts <= first_ts + 5 and (best is None or t.last_ts > best[0]):
            best = (t.last_ts, sd)
    return best[1] if best else None


def resolve_origin(turns: list[Turn], sid: str, ws: Path, tails: dict, consumed_dir: Path,
                   ws_key: str, stop_hooks: StopHooks) -> tuple[list[Turn] | None, int]:
    """400 续接会话里没有实质指令：沿交接摘要的来源会话往回找，直到找到有指令的会话。"""
    seen, cur, chain = {sid}, turns, 0
    while chain < CHAIN_MAX_DEPTH:
        first = cur[0].ts if cur else 0.0
        src = handoff_source(consumed_dir, ws_key, first) if first else ""
        sd = ws / src if src and src not in seen else None
        if sd is None or not sd.is_dir():
            sd = _overflowed_before(first, tails, seen)
        if sd is None:
            return None, chain
        seen.add(sd.name)
        chain += 1
        cur = parse_turns(sd / "messages.jsonl", stop_hooks)
        if cur and main_index(cur) is not None:
            return cur, chain
    return None, chain


LEVEL_HEAD = {"done": "✅ 已完成", "unfinished": "⚠️ 未完成", "waiting": "⏸ 等你决定", "unknown": "❓ 不确定是否做完"}
DIRECTIVE = {
    "unfinished": ("⇒ 上一条指令没做完：本次会话先接着做剩余部分（以进度记录 / 任务清单为准；动手前用 git 状态、"
                   "tasks.md、文件现状核实，别重做已完成的）。用户本条消息若明确改派了别的任务，以本条消息为准，"
                   "并在回复里说明上一条还剩什么。"),
    "waiting": "⇒ 上一条指令停在等你决定：先把待决事项摆给用户；用户本条消息已经给了答复，就按答复接着做完。",
    "unknown": "⇒ 不确定上一条指令做完没有：先核实上面提到的剩余事项（读文件、查 git / tasks.md），确有没做的就接着做完。",
}
_BROKEN = ("interrupted", "overflow", "error", "truncated", "abandoned")


def _quotes(items: list[str], each: int, limit: int) -> str:
    return "".join(f"「{_clip(x, each)}」" for x in items[-limit:])


def _stopped_at(turns: list[Turn]) -> str:
    """中断前最后说的话（跳过 400 报错原文）。"""
    for t in reversed(turns):
        for _, text, _ in reversed(t.says):
            if not any(m in text for m in _ERROR_MARKS):
                return text.strip()[-160:]
    return ""


def describe(turns: list[Turn], tail: Tail, title: str, now: float, *,
             origin: list[Turn] | None = None, chain: int = 0, self_session: bool = False,
             elsewhere=None) -> list[str]:
    """把依据会话（turns，最新的那个）渲染成简报行；origin = 400 续接链上找到指令的来源会话。

    elsewhere(原话, 时间, 只看运行中) → 之后又在哪个会话里发起过这条指令（会话标题，没有为空串）。
    """
    outcome = outcome_of(turns, tail, now)
    start, cut = 0, []
    if origin is not None:
        oi = main_index(origin)
        instr = origin[oi]
        follow = [t.text for t in origin[oi + 1:] if t.kind != "kickoff"] + \
                 [t.text for t in turns if t.kind != "kickoff"]
        progress, stale_base = span_progress(turns, 0), len(turns)
        if progress is None and (progress := span_progress(origin, oi)) is not None:
            stale_base = len(origin) + len(turns)
        todo = span_todo(turns, 0) or span_todo(origin, oi)
        cut = superseded(origin, oi)
    else:
        mi = main_index(turns)
        if mi is None:
            instr, follow = None, [t.text for t in turns if t.kind != "kickoff"]
        else:
            instr, follow, start = turns[mi], [t.text for t in turns[mi + 1:]], mi
            cut = superseded(turns, mi)
        progress, stale_base = span_progress(turns, start), len(turns)
        todo = span_todo(turns, start)
    leftovers = span_leftovers(turns, start)
    level, reasons = judge(outcome, progress, todo, leftovers)
    taken = ""  # 没做完的指令已在正在运行的会话里重新发起 ⇒ 别接手
    if elsewhere is not None:
        cut = [(ts, x) for ts, x in cut if not elsewhere(x, ts, False)]  # 已在后来的会话重发过的不再算
        if level != "done" and instr is not None:
            taken = elsewhere(instr.text, instr.ts, True)

    age = now - tail.last_ts
    old = age > MAX_AGE and not self_session
    where = "本会话此前" if self_session else f"会话「{_clip(title or '无标题', 28)}」"
    extra = (f"，经 {chain} 次上下文超限续接" if chain else "") + ("，超过 3 天" if old else "")
    lines = [f"上一条指令完成情况：{LEVEL_HEAD[level]}（{where}，{_ago(age)}结束{extra}）"]
    if instr is not None:
        att = f"（附 {instr.attachments} 个文件）" if instr.attachments else ""
        line = f"- 指令：「{_clip(instr.text, 220)}」{att}"
    else:
        line = "- 指令：（会话记录里没找到用户原话）"
    if follow:
        line += f"；之后又说：{_quotes(follow, 30, 3)}"
    lines.append(line)
    lines.append("- 依据：" + "；".join(reasons))
    if level != "done":
        if progress:
            stale = stale_base - 1 - progress["turn"]
            text = (f"- 进度记录：已完成：{_clip(progress['done'] or '（没写）', 160)}；"
                    f"剩余：{_clip(progress['left'] or '（没写）', 200)}")
            if stale > 0:
                text += f"（这条记录之后又做了 {stale} 轮，剩余项可能已部分完成）"
            lines.append(text)
        if todo and todo["left"]:
            more = f" 等共 {len(todo['left'])} 项" if len(todo["left"]) > 3 else ""
            items = "；".join(_clip(x, 60) for x in todo["left"][:3])
            lines.append(f"- 任务清单「{_clip(todo['desc'] or '无描述', 50)}」未勾：{items}{more}")
        if leftovers and not progress:
            lines.append(f"- 最后回复提到：{_quotes(leftovers, 120, 2)}")
        pending = [q for q in turns[-1].pending.values() if q]
        if pending:
            lines.append(f"- 未答复的提问：「{_clip(pending[-1], 160)}」")
        if outcome in _BROKEN and (said := _stopped_at(turns)):
            lines.append(f"- 停在：「{_clip(said, 160)}」")
    if taken:
        lines.append(f"⇒ 别接手：这条指令已在正在运行的会话「{_clip(taken, 28)}」里重新发起，"
                     "两个会话同时做会改乱同一批文件；用户本条消息另有安排时照常处理。")
    elif old:
        if level != "done":
            lines.append("⇒ 时间较久，仅供参考：用户本条消息提到它时再接着做。")
    elif level in DIRECTIVE:
        lines.append(DIRECTIVE[level])
    if cut:
        lines.append(f"- 同会话更早被打断、后来没再接着做的指令：{_quotes([x for _, x in cut], 120, 2)}")
        if not old:
            lines.append("⇒ 这条如果没被后面的指令改写或取消，也算没做完：处理完上面的事后接着做；拿不准就先问用户。")
    return lines


def briefing_lines(hook: dict | None = None, *, cwd: str = "", sessions_root: Path = SESSIONS_ROOT,
                   consumed_dir: Path = HANDOFF_CONSUMED, hook_dirs=None, now: float | None = None) -> list[str]:
    """开场简报里「上一条指令完成情况」那几行；找不到会话记录就返回空列表。"""
    hook = hook or {}
    now = time.time() if now is None else now
    cwd = str(hook.get("cwd") or cwd or os.getcwd())
    current = str(hook.get("session_id") or "")
    ws = workspace_dir(sessions_root, current, cwd)
    if ws is None:
        return []
    if hook_dirs is None:
        hook_dirs = [Path(cwd) / ".kiro" / "hooks", USER_HOOK_DIR]
    stop_hooks = StopHooks(hook_dirs)

    tails: dict[str, tuple[Path, Tail]] = {}
    for sd in sorted(_session_dirs(ws), key=_mtime, reverse=True)[:MAX_SCAN]:
        t = read_tail(sd / "messages.jsonl")
        if t is not None:
            tails[sd.name] = (sd, t)
    if not current:  # 没拿到会话 id：刚开、正在跑的那个就是自己
        fresh = [(t.mtime, name) for name, (_, t) in tails.items() if t.open_turn and now - t.mtime < 120]
        current = max(fresh)[1] if fresh else ""
    running = {name for name, (_, t) in tails.items()
               if name != current and t.open_turn and now - t.mtime < RUNNING_WINDOW}
    firsts: dict[str, tuple[float, str] | None] = {}

    def elsewhere_of(skip: str):
        def elsewhere(text: str, after: float, only_running: bool) -> str:
            # 只比各会话的第一条用户消息：重发指令一般是新开一个会话把原话再粘一遍
            for name, (sd, t) in tails.items():
                if name in (current, skip) or t.last_ts <= after or (only_running and name not in running):
                    continue
                if name not in firsts:
                    firsts[name] = first_user(sd / "messages.jsonl")
                hit = firsts[name]
                if hit and hit[0] > after and _same_start(text, hit[1]):
                    return str(_meta(sd).get("title") or name)
            return ""
        return elsewhere

    lines: list[str] = []
    own = parse_turns(tails[current][0] / "messages.jsonl", stop_hooks) if current in tails else []
    if len(own) >= 2:  # 本会话被重新打开过：上一条指令就在本会话里（最后一轮是用户刚发的这条）
        prev = own[:-1]
        tail = Tail(False, prev[-1].last_ts, 0.0, prev[-1].end or "")
        lines = describe(prev, tail, "", now, self_session=True, elsewhere=elsewhere_of(current))
    else:
        cands = sorted(((t.last_ts, name) for name, (_, t) in tails.items()
                        if name != current and name not in running), reverse=True)
        for _, name in cands:
            sd, tail = tails[name]
            turns = parse_turns(sd / "messages.jsonl", stop_hooks)
            if not turns:
                continue
            title = str(_meta(sd).get("title") or "")
            origin, chain = None, 0
            if main_index(turns) is None:
                origin, chain = resolve_origin(turns, name, ws, tails, consumed_dir, workspace_key(cwd), stop_hooks)
            lines = describe(turns, tail, title, now, origin=origin, chain=chain, elsewhere=elsewhere_of(name))
            break
    if running:
        titles = [str(_meta(tails[n][0]).get("title") or n) for n in sorted(running)]
        lines.append(f"另有 {len(running)} 个会话正在运行（不计入，别接手它们手上的任务）：{_quotes(titles, 24, 3)}")
    return lines


def read_stdin_json(timeout: float = 2.0) -> dict:
    """钩子 stdin 的 JSON；交互终端 / 空 / 非 JSON / 超时 ⇒ {}。"""
    import threading

    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
    except (OSError, ValueError):
        return {}
    box: list[str] = []

    def reader() -> None:
        try:
            box.append(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
        except Exception:
            box.append("")

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    th.join(timeout)
    raw = box[0] if box else ""
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def main(argv: list[str]) -> int:
    """调试入口：模拟某个会话开场时的判定结果。"""
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", default="", help="当作「当前会话」的会话 id（被排除在外）")
    ap.add_argument("--cwd", default=os.getcwd(), help="工作区路径")
    args = ap.parse_args(argv)
    hook = {"session_id": args.session, "cwd": args.cwd} if args.session else {"cwd": args.cwd}
    sys.stdout.write("\n".join(briefing_lines(hook)) + "\n")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
