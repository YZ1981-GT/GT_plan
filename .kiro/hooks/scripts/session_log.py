# -*- coding: utf-8 -*-
"""Kiro 会话记录读取层（开场简报「上一条指令完成情况」用，判定与渲染在 last_instruction.py）。

数据源 ~/.kiro/sessions/<工作区哈希>/sess_*/{session.json,messages.jsonl}。messages.jsonl 每行
{"id","timestamp"(UTC),"payload":{"type":...}}，2026-12-16 抽查 40 个会话核实：
- 每条 user 记录（用户原文，不含钩子注入）开启一轮：turn_start、UserPromptSubmit 钩子、assistant
  （operationType=Say 是回复，Reasoning 是思考）、tool_call / tool_result、Stop 钩子（ContextualHookInvoked，
  hookId=<钩子文件>#hook-N）和钩子续跑的回复、turn_end
- turn_end.stopReason：end_turn 正常结束 / cancelled 被打断 / error 出错（多为上下文超限 400）/
  max_tokens 输出超长 / tool_use 停在工具调用上（3 例都是 Stop 钩子触发后模型没再回话就结束，用户随后都说「继续」）
- Stop 钩子只在模型停下时触发 ⇒ 钩子触发之后才 cancelled 的轮次，正文已经做完
- tool_call 和 tool_result 在工具执行完才一起写入；子代理从 sub_agent_start 到 sub_agent_complete 之间
  父会话一条不写（实测 42 分钟）⇒ 判断「还在运行」要看最后一条记录是什么，不能只看多久没写
- id 以 summary_ 开头的 assistant 是上下文压缩摘要；pending_interaction 没等到 interaction_resolved = 在等用户回答
- 重新打开旧会话会追加 session_start（内容是整段系统提示词），不算对话活动
- 钩子 stdin（SessionStart）= {"session_id","hook_event_name","cwd"}（Kiro 扩展 bor()）
"""
from __future__ import annotations

import json
import os
import re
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
TAIL_BYTES = 262_144          # 判断会话状态只读文件尾部（要盖住重新打开会话追加的整段系统提示词）
SUBSTANTIVE_MIN_CHARS = 16    # 去掉标点后短于此的消息（「继续」「推送」）算对上一条指令的跟进
FOLLOWUP_MAX_CHARS = 30       # 带「继续」「按建议」这类说法、又不长的消息也算跟进
#: 最后一轮没结束时，最后一条对话记录之后多久内还算在运行
RUN_WINDOW_MODEL = 900        # 模型在生成（最后一条是工具结果、用户消息或钩子）
RUN_WINDOW_TOOL = 2100        # 工具在执行（最后一条是模型回复或用量记录；命令最长 30 分钟）
RUN_WINDOW_SUBAGENT = 7200    # 子代理在跑（有 sub_agent_start、还没有 sub_agent_complete）
ENDED_BEFORE_WINDOW = 1800    # 400 续接会话兜底找来源：开场前这么久内以出错结束的会话
ENDED_BEFORE_MAX_READS = 80

#: 上游报错原文（400 超限），不是模型的回复
ERROR_MARKS = ("context length", "BadRequestError", "上游返回 400")

_WANTED = {"user", "turn_start", "turn_end", "assistant", "tool_call", "tool_result",
           "ContextualHookInvoked", "pending_interaction", "interaction_resolved"}
_HEAD_RE = re.compile(r'^\{"id":"((?:[^"\\]|\\.)*)","timestamp":"([^"]*)","payload":\{"type":"(\w+)"')
_STOP_RE = re.compile(r'"stopReason":"(\w+)"')
_STRIP_RE = re.compile(r"[\s\u3000，。！？、；：,.!?;:~～…·`*\"'“”‘’()（）\[\]【】<>《》\-]+")
_FOLLOW_CUE_RE = re.compile(r"继续|接着|按建议|按你的建议|按你建议|开干|逐一修|先修|没做的|未做的|剩下的")


def epoch(ts) -> float:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # 多段内容：只要文字段
        parts = [str(c.get("text") or "") if isinstance(c, dict) else str(c) for c in content]
        return "\n".join(p for p in parts if p)
    return ""


def json_obj(content):
    if isinstance(content, dict):
        return content
    if isinstance(content, str) and content.lstrip().startswith("{"):
        try:
            return json.loads(content)
        except ValueError:
            return None
    return None


def strip_marks(text: str) -> str:
    return _STRIP_RE.sub("", text or "")


def same_start(a: str, b: str) -> bool:
    """去掉标点后开头 30 个字相同（短的一方不足 30 字就比它的全长，至少 12 字）= 同一条指令重发。"""
    na, nb = strip_marks(a), strip_marks(b)
    n = min(30, len(na), len(nb))
    return n >= 12 and na[:n] == nb[:n]


def classify(text: str) -> str:
    """instruction 实质指令 / followup 跟进（继续、推送、按建议…）/ kickoff 400 续接开场白 / ignore。"""
    t = (text or "").strip()
    if not t or t.startswith("<HOOK_INSTRUCTION>"):
        return "ignore"
    if t.startswith(KICKOFF_PREFIX):
        return "kickoff"
    n = len(strip_marks(t))
    if n < SUBSTANTIVE_MIN_CHARS or (n <= FOLLOWUP_MAX_CHARS and _FOLLOW_CUE_RE.search(t)):
        return "followup"
    return "instruction"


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

    @property
    def finished(self) -> bool:
        """模型正常停下过：end_turn，或 Stop 钩子触发之后才被打断（tool_use 不算：那是停在工具调用上）。"""
        return self.end == "end_turn" or (self.end == "cancelled" and self.stop_hooked)

    def replies(self) -> list:
        """去掉上游报错原文后的回复。"""
        return [s for s in self.says if not any(m in s[1] for m in ERROR_MARKS)]

    def final_reply(self) -> str:
        """正文的最后一条回复（Stop 钩子续跑之前）；正文没说话就取钩子续跑的最后一条。"""
        said = self.replies()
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
            yield str(obj.get("id") or ""), epoch(obj.get("timestamp")), ptype, p


def parse_turns(mj: Path, stop_hooks: StopHooks) -> list[Turn]:
    turns: list[Turn] = []
    todo_ids: set[str] = set()
    cur: Turn | None = None
    try:
        for rid, ts, ptype, p in _iter_records(mj, todo_ids):
            if ptype == "user":
                text = text_of(p.get("content")).strip()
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
                data = json_obj(p.get("content"))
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

    open_turn: bool        # 最后一个 turn_start 之后还没有 turn_end
    last_ts: float         # 最后一条对话活动的时间（重新打开会话追加的 session_start 不算）
    mtime: float
    last_stop: str = ""    # 最后一个 turn_end 的 stopReason
    last_type: str = ""    # 最后一条记录的类型
    open_subagents: int = 0  # 没结束的这一轮里还没完成的子代理数

    def running(self, now: float) -> bool:
        """最后一轮没结束、且按最后一条记录看还可能在跑（工具 / 子代理执行期间不写记录）。"""
        if not self.open_turn or self.last_type == "session_start":
            return False  # 会话被重新打开后停在那里，没有在跑的一轮
        age = now - self.mtime
        if self.open_subagents > 0:
            return age < RUN_WINDOW_SUBAGENT
        if self.last_type in ("session_metadata", "assistant"):
            return age < RUN_WINDOW_TOOL
        return age < RUN_WINDOW_MODEL


_DIALOG = ("user", "turn_start", "turn_end", "assistant", "tool_call", "tool_result")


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
    open_turn, seen_marker = False, False
    last_ts, last_stop, last_type, subs = 0.0, "", "", 0
    for line in data.splitlines():
        m = _HEAD_RE.match(line)
        if m:
            ts, ptype = m.group(2), m.group(3)
        else:
            try:
                obj = json.loads(line)
                ts, ptype = obj.get("timestamp"), (obj.get("payload") or {}).get("type")
            except (ValueError, AttributeError):
                continue
        if not ptype:
            continue
        last_type = ptype
        if ptype == "turn_start":
            open_turn, seen_marker, subs = True, True, 0
        elif ptype == "turn_end":
            open_turn, seen_marker, subs = False, True, 0
            sm = _STOP_RE.search(line)
            last_stop = sm.group(1) if sm else ""
        elif ptype == "sub_agent_start":
            subs += 1
        elif ptype == "sub_agent_complete":
            subs = max(0, subs - 1)
        if ptype in _DIALOG:
            last_ts = max(last_ts, epoch(ts))
    if not seen_marker:  # 尾部整段都在一轮里（大段工具输出）：这一轮还没结束
        open_turn = bool(last_type)
    return Tail(open_turn, last_ts or st.st_mtime, st.st_mtime, last_stop, last_type, subs)


def mtime_of(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def session_dirs(ws: Path) -> list[Path]:
    try:
        return [d for d in ws.iterdir() if d.is_dir() and d.name.startswith("sess_")]
    except OSError:
        return []


def meta_of(sd: Path) -> dict:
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
        for sd in sorted(session_dirs(ws), key=mtime_of, reverse=True)[:3]:
            paths = meta_of(sd).get("workspacePaths") or []
            if any(_norm_path(str(p)) == want for p in paths if p):
                if best is None or mtime_of(sd) > best[0]:
                    best = (mtime_of(sd), ws)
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
                    return epoch(obj.get("timestamp")), text_of(p.get("content")).strip()
    except OSError:
        pass
    return None


class SessionIndex:
    """工作区下全部会话，按最后活动时间倒序；尾部概况、第一条用户消息按需读取并缓存。"""

    def __init__(self, ws: Path):
        self.ws = ws
        # 活动时间取 messages.jsonl 的修改时间：目录本身会因 snapshots 等写入而变，不代表对话活动
        items = [(mtime_of(sd / "messages.jsonl") or mtime_of(sd), sd) for sd in session_dirs(ws)]
        items.sort(key=lambda x: x[0], reverse=True)
        self.items = items
        self._tails: dict[str, Tail | None] = {}
        self._firsts: dict[str, tuple[float, str] | None] = {}

    def recent(self, n: int) -> list[Path]:
        return [sd for _, sd in self.items[:n]]

    def tail(self, sd: Path) -> Tail | None:
        if sd.name not in self._tails:
            self._tails[sd.name] = read_tail(sd / "messages.jsonl")
        return self._tails[sd.name]

    def first(self, sd: Path) -> tuple[float, str] | None:
        if sd.name not in self._firsts:
            self._firsts[sd.name] = first_user(sd / "messages.jsonl")
        return self._firsts[sd.name]

    def errored_before(self, first_ts: float, skip: set) -> Path | None:
        """续接来源兜底：开场前 30 分钟内以 400 出错结束的会话里最近的一个。

        不能只在最近 40 个会话里找：续接会话本身可能已经比较旧，那时它的来源早排到 40 个以外了。
        """
        best, reads = None, 0
        for act, sd in self.items:
            if not first_ts - ENDED_BEFORE_WINDOW <= act <= first_ts + 6 * 3600:
                continue  # 最后活动不在窗口附近：不会是这次续接的来源（留 6 小时给事后重新打开过的会话）
            if sd.name in skip:
                continue
            reads += 1
            if reads > ENDED_BEFORE_MAX_READS:
                break
            t = self.tail(sd)
            if t is None or t.open_turn or t.last_stop != "error":
                continue
            if first_ts - ENDED_BEFORE_WINDOW <= t.last_ts <= first_ts + 5 and (best is None or t.last_ts > best[0]):
                best = (t.last_ts, sd)
        return best[1] if best else None

    def source_of(self, first_ts: float, seen: set, consumed_dir: Path, ws_key: str) -> Path | None:
        """400 续接会话的来源：交接归档里记的来源会话 id，没有就用 errored_before 兜底。"""
        src = handoff_source(consumed_dir, ws_key, first_ts) if first_ts else ""
        if src and src not in seen and (self.ws / src).is_dir():
            return self.ws / src
        return self.errored_before(first_ts, seen) if first_ts else None
