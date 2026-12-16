# -*- coding: utf-8 -*-
"""开场简报「上一条指令完成情况」：找出上一会话里用户交代的指令，判断做完没有、还剩什么。

会话记录的读取与格式说明在 session_log.py。判定依据按优先级：
1. Stop 钩子「记录指令进度」（.kiro/hooks/instruction-progress.json）让模型每轮写的
   「【指令进度】已完成：…；剩余：…」（必须单独成行、以这个标记开头，正文里引用格式的不算）
2. 最后一轮怎么结束的（被打断 / 400 / 没正常结束 = 没做完；在等你回答提问 = 等你决定）
3. 任务清单（todo_list 最后一次结果）还有没勾的
4. 最后回复里提到剩余、遗留、要你决定的事
只报最近结束的那个会话不够：并发会话常见，没做完的会话后面再有别的会话结束就被盖住了，
所以另列近 24 小时内其他没做完、也没被后来的会话接着做的指令（只提醒，不要求接手）。另列只收硬证据
（进度记录、任务清单、中断、未答复的提问），只凭回复字样判出来的不收，免得同一批旧会话天天被翻出来。

调试：python last_instruction.py [--session <当前会话 id>] [--cwd <工作区>]
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_log import (  # noqa: E402
    HANDOFF_CONSUMED, KICKOFF_PREFIX, SESSIONS_ROOT, USER_HOOK_DIR,
    SessionIndex, StopHooks, Tail, Turn, meta_of, parse_turns, same_start, workspace_dir, workspace_key,
)

__all__ = ["KICKOFF_PREFIX", "PROGRESS_MARK", "briefing_lines", "read_stdin_json", "workspace_key"]

PROGRESS_MARK = "【指令进度】"
MAX_AGE = 72 * 3600          # 超过 3 天的会话只提示、不要求续做
MAX_SCAN = 40                # 选上一会话最多往回看几个会话
OTHERS_WINDOW = 24 * 3600    # 另列「其他没做完的指令」只看这么久以内结束的
OTHERS_MAX = 2
OTHERS_SCAN = 20             # 另列时最多解析几个会话（「推送」这类短会话多，太少会漏掉更早那个没做完的）
CHAIN_MAX_DEPTH = 4          # 400 续接链最多往回追几层

#: 回复里「还有事没做完」的说法。「还没」「下一步」误报多（「PR 还没开」「下一步可以开 PR」多是建议），不收
_LEFT_RE = re.compile(
    r"剩余|还剩|未完成|没完成|没做完|尚未|仍未|待办|遗留|下个会话|新会话|新开会话|未核实"
    r"|待你|需要你(?!知道)|等你|待确认|拍板|授权|由你定|你来定|没做[：:]|未做[：:]"
)
#: 剩余事项里「要用户决定」的说法（「需要你知道的」是结尾惯用的提示标题，不算）
_WAIT_RE = re.compile(r"待你|等你|需你|需要你(?!知道)|请你|待用户|等用户|待确认|拍板|授权|由你定|你来定|你决定")
_NONE_LEFT = {"无", "没有", "暂无", "无剩余", "-", "—", "none"}
_PLACEHOLDER_RE = re.compile(r"^[…\.\s<>＜＞]*$|^<[^>]*>$")
_BROKEN = ("interrupted", "overflow", "error", "truncated", "abandoned", "stalled")


def clip(text, n: int) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= n else one[: n - 1] + "…"


def ago(seconds: float) -> str:
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} 分钟前"
    if seconds < 86400:
        return f"{int(seconds // 3600)} 小时前"
    return f"{int(seconds // 86400)} 天前"


def quotes(items: list[str], each: int, limit: int) -> str:
    return "".join(f"「{clip(x, each)}」" for x in items[-limit:])


OUTCOME_TEXT = {
    "interrupted": "最后一轮做到一半被打断",
    "overflow": "上下文超限（400）中断",
    "error": "最后一轮出错中断",
    "truncated": "最后一轮输出超长被截断",
    "abandoned": "最后一轮没有正常结束（窗口被关 / Kiro 重启，或仍在别处运行）",
    "stalled": "最后一轮停在工具调用上没做完（要说「继续」才会往下做）",
    "waiting": "停在等你回答提问",
}


def outcome_of(turns: list[Turn], tail: Tail, now: float) -> str:
    """最后一轮怎么结束的：normal / running / waiting / 以及 OUTCOME_TEXT 里的各种中断。"""
    last = turns[-1]
    if last.end is None:
        if tail.running(now):
            return "running"
        return "waiting" if last.pending else "abandoned"
    if last.finished:
        return "waiting" if last.pending else "normal"
    if last.end == "error":
        said = last.says[-1][1] if last.says else ""
        return "overflow" if ("context length" in said or "input_tokens" in said) else "error"
    if last.end == "max_tokens":
        return "truncated"
    if last.pending:
        return "waiting"
    return "stalled" if last.end == "tool_use" else "interrupted"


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


def parse_progress(line: str) -> tuple[str, str] | None:
    """解析一行进度记录；不以标记开头（正文里引用格式）或内容是占位符 ⇒ None。"""
    head = line.strip().lstrip("-*>#•·` ").strip()
    if not head.startswith(PROGRESS_MARK):
        return None
    body = head[len(PROGRESS_MARK):].strip().lstrip("*`：: ").strip()
    m = re.search(r"剩余\s*[:：]", body)
    done, left = (body[: m.start()], body[m.end():]) if m else (body, "")
    done = re.sub(r"^已完成\s*[:：]\s*", "", done.strip()).strip(" ；;，,。*`")
    left = left.strip(" ；;，,。*`")
    if _PLACEHOLDER_RE.match(done) and _PLACEHOLDER_RE.match(left):
        return None
    return done, left


def span_progress(turns: list[Turn], start: int) -> dict | None:
    """从指令那一轮起最后一行【指令进度】。"""
    for ti in range(len(turns) - 1, start - 1, -1):
        for ts, text, _ in reversed(turns[ti].says):
            for line in reversed(text.splitlines()):
                if PROGRESS_MARK in line and (got := parse_progress(line)) is not None:
                    return {"turn": ti, "ts": ts, "done": got[0], "left": got[1]}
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
            out.append(clip(line, 140))
    return out


def span_leftovers(turns: list[Turn], start: int) -> list[str]:
    """最近一条提到剩余事项的正文回复里的句子（只看正文，不看 Stop 钩子续跑的编排器输出）。"""
    for t in reversed(turns[start:]):
        hits = leftover_lines(t.final_reply())
        if hits:
            return hits[-2:]
    return []


def superseded(turns: list[Turn], upto: int) -> list[tuple[float, str]]:
    """同一会话里更早的指令：做到一半被打断，下一条又是别的实质指令（不是原样重发）。返回 (时间, 原话)。"""
    idx = [i for i, t in enumerate(turns[: upto + 1]) if t.kind == "instruction"]
    out = []
    for a, b in zip(idx, idx[1:]):
        last = turns[b - 1]  # a 这条指令的最后一轮（含其后的跟进）
        if not last.finished and not same_start(turns[a].text, turns[b].text):
            out.append((turns[a].ts, turns[a].text))
    return out[-2:]


def judge(outcome: str, progress: dict | None, todo: dict | None, leftovers: list[str]) -> tuple[str, list[str]]:
    """done 已完成 / unfinished 未完成 / waiting 等你决定 / unknown 不确定，附判定依据。"""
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
        if any(_WAIT_RE.search(x) for x in leftovers):
            reasons.append(WEAK_WAITING)
            return "waiting", reasons
        reasons.append(WEAK_LEFT)
        return "unknown", reasons
    reasons.append("最后一轮正常结束，回复里没提剩余事项")
    return "done", reasons


#: 只凭回复里的字样判出来的依据（弱证据）：上一会话照常报，另列「其他没做完的」不收，免得旧会话天天被翻出来
WEAK_WAITING = "最后回复里有要你决定的事"
WEAK_LEFT = "最后回复提到还有没做的事"


#: 后一条指令以这些说法开头 = 在改前一条（「你只生成建议文档…」「不用直接干」），前一条不算被丢下
_REFINE_RE = re.compile(r"^(你)?(只|不用|不要|别|先别|先不|改成|换成|其他|另外|同时|还有|再|按)")


class Assessment:
    """一个会话「上一条指令」的判定结果。"""

    def __init__(self, sd: Path, turns: list[Turn], tail: Tail, now: float, *,
                 origin: list[Turn] | None = None, chain: list[str] | None = None):
        self.sd, self.name, self.turns, self.tail = sd, sd.name, turns, tail
        self.title = str(meta_of(sd).get("title") or "")
        self.chain = chain or []
        self.outcome = outcome_of(turns, tail, now)
        self.age = now - tail.last_ts
        start = 0
        self.instr_turns = origin if origin is not None else turns  # 指令所在会话的各轮
        if origin is not None:
            oi = main_index(origin)
            self.instr = origin[oi]
            self.follow = [t.text for t in origin[oi + 1:] + turns if t.kind != "kickoff"]
            self.progress, base = span_progress(turns, 0), len(turns)
            if self.progress is None:  # 续接会话里没写进度：看来源会话（轮次编号按来源会话算）
                self.progress = span_progress(origin, oi)
                base = len(origin) + len(turns)
            self.todo = span_todo(turns, 0) or span_todo(origin, oi)
            self.cut = superseded(origin, oi)
        else:
            mi = main_index(turns)
            self.instr = turns[mi] if mi is not None else None
            rest = turns[mi + 1:] if mi is not None else turns
            self.follow = [t.text for t in rest if t.kind != "kickoff"]
            start = mi if mi is not None else 0
            self.progress, base = span_progress(turns, start), len(turns)
            self.todo = span_todo(turns, start)
            self.cut = superseded(turns, mi) if mi is not None else []
        self.stale = base - 1 - self.progress["turn"] if self.progress else 0
        self.leftovers = span_leftovers(turns, start)
        self.level, self.reasons = judge(self.outcome, self.progress, self.todo, self.leftovers)
        self.pending = next((q for q in reversed(turns[-1].pending.values()) if q), "")
        self.stopped_at = ""
        if self.outcome in _BROKEN:
            said = [s for t in turns for s in t.replies()]
            self.stopped_at = said[-1][1].strip()[-160:] if said else ""

    @property
    def text(self) -> str:
        return self.instr.text if self.instr is not None else ""

    @property
    def ts(self) -> float:
        return self.instr.ts if self.instr is not None else 0.0


def superseded_filtered(a: Assessment) -> list[tuple[float, str]]:
    """去掉「后一条指令其实是在改它」的情况。"""
    if not a.cut:
        return []
    texts = [t.text for t in a.instr_turns if t.kind == "instruction"]
    out = []
    for ts, x in a.cut:
        nxt = next((texts[i + 1] for i, t in enumerate(texts[:-1]) if t == x), "")
        if not _REFINE_RE.match(nxt.strip()):
            out.append((ts, x))
    return out


def resolve_origin(turns: list[Turn], sd: Path, idx: SessionIndex, consumed_dir: Path, ws_key: str,
                   stop_hooks: StopHooks) -> tuple[list[Turn] | None, list[str]]:
    """400 续接会话里没有实质指令：沿交接摘要的来源会话往回找，直到找到有指令的会话。"""
    seen, cur, chain = {sd.name}, turns, []
    while len(chain) < CHAIN_MAX_DEPTH:
        src = idx.source_of(cur[0].ts if cur else 0.0, seen, consumed_dir, ws_key)
        if src is None:
            return None, chain
        seen.add(src.name)
        chain.append(src.name)
        cur = parse_turns(src / "messages.jsonl", stop_hooks)
        if cur and main_index(cur) is not None:
            return cur, chain
    return None, chain


def assess(sd: Path, idx: SessionIndex, now: float, consumed_dir: Path, ws_key: str,
           stop_hooks: StopHooks) -> Assessment | None:
    turns = parse_turns(sd / "messages.jsonl", stop_hooks)
    tail = idx.tail(sd)
    if not turns or tail is None:
        return None
    origin, chain = None, []
    if turns[0].kind == "kickoff":
        origin, chain = resolve_origin(turns, sd, idx, consumed_dir, ws_key, stop_hooks)
        if main_index(turns) is not None:
            origin = None  # 续接后用户又给了新指令：以新指令为准，来源会话只记成「已被接着做」
    return Assessment(sd, turns, tail, now, origin=origin, chain=chain)


LEVEL_HEAD = {"done": "✅ 已完成", "unfinished": "⚠️ 未完成", "waiting": "⏸ 等你决定", "unknown": "❓ 不确定是否做完"}
DIRECTIVE = {
    "unfinished": ("⇒ 上一条指令没做完：本次会话先接着做剩余部分（以进度记录 / 任务清单为准；动手前用 git 状态、"
                   "tasks.md、文件现状核实，别重做已完成的）。用户本条消息若明确改派了别的任务，以本条消息为准，"
                   "并在回复里说明上一条还剩什么。"),
    "waiting": "⇒ 上一条指令停在等你决定：先把待决事项摆给用户；用户本条消息已经给了答复，就按答复接着做完。",
    "unknown": "⇒ 不确定上一条指令做完没有：先核实上面提到的剩余事项（读文件、查 git / tasks.md），确有没做的就接着做完。",
}


def _where(a: Assessment, self_session: bool) -> str:
    return "本会话此前" if self_session else f"会话「{clip(a.title or '无标题', 24)}」{a.name[5:13]}"


def render_primary(a: Assessment, *, self_session: bool, taken: str, cut: list[tuple[float, str]]) -> list[str]:
    old = a.age > MAX_AGE and not self_session
    extra = (f"，经 {len(a.chain)} 次上下文超限续接" if a.chain else "") + ("，超过 3 天" if old else "")
    head = f"（{_where(a, self_session)}，{ago(a.age)}结束{extra}"
    instr = f"「{clip(a.text, 220)}」" if a.instr is not None else "（会话记录里没找到用户原话）"
    if a.instr is not None and a.instr.attachments:
        instr += f"（附 {a.instr.attachments} 个文件）"
    if a.level == "done":
        lines = [f"上一条指令完成情况：✅ 已完成——{clip(instr, 120)}{head}；依据：{'；'.join(a.reasons)}）"]
    else:
        lines = [f"上一条指令完成情况：{LEVEL_HEAD[a.level]}{head}）"]
        lines.append(f"- 指令：{instr}" + (f"；之后又说：{quotes(a.follow, 30, 3)}" if a.follow else ""))
        lines.append("- 依据：" + "；".join(a.reasons))
        if a.progress:
            text = (f"- 进度记录：已完成：{clip(a.progress['done'] or '（没写）', 160)}；"
                    f"剩余：{clip(a.progress['left'] or '（没写）', 200)}")
            if a.stale > 0:
                text += f"（这条记录之后又做了 {a.stale} 轮，剩余项可能已部分完成）"
            lines.append(text)
        if a.todo and a.todo["left"]:
            more = f" 等共 {len(a.todo['left'])} 项" if len(a.todo["left"]) > 3 else ""
            items = "；".join(clip(x, 60) for x in a.todo["left"][:3])
            lines.append(f"- 任务清单「{clip(a.todo['desc'] or '无描述', 50)}」未勾：{items}{more}")
        if a.leftovers and not a.progress:
            lines.append(f"- 最后回复提到：{quotes(a.leftovers, 120, 2)}")
        if a.pending:
            lines.append(f"- 未答复的提问：「{clip(a.pending, 160)}」")
        if a.stopped_at:
            lines.append(f"- 停在：「{clip(a.stopped_at, 160)}」")
        if taken:
            lines.append(f"⇒ 别接手：这条指令正由运行中的会话「{clip(taken, 28)}」接着做，"
                         "两个会话同时做会改乱同一批文件；用户本条消息另有安排时照常处理。")
        elif old:
            lines.append("⇒ 时间较久，仅供参考：用户本条消息提到它时再接着做。")
        else:
            if a.outcome == "abandoned":
                lines.append("- 注意：最后一轮没有结束标记，动手前先确认那个会话没在别的窗口里还在跑。")
            lines.append(DIRECTIVE[a.level])
    if cut:
        lines.append(f"- 同会话更早被打断、后来没再发起的指令：{quotes([x for _, x in cut], 120, 2)}")
        if not old:
            lines.append("⇒ 它可能已被后面的指令改写或取消：对照后面的指令判断，确实还要做就接着做，拿不准先问用户。")
    return lines


def render_others(items: list[Assessment]) -> list[str]:
    if not items:
        return []
    lines = ["其他近 24 小时没做完的指令（只提醒，不自动接手）："]
    for a in items:
        if a.progress and a.progress["left"]:
            detail = f"剩余：{clip(a.progress['left'], 70)}"
        elif a.todo and a.todo["left"]:
            detail = f"任务清单未勾 {len(a.todo['left'])} 项：{clip(a.todo['left'][0], 40)}"
        elif a.pending:
            detail = f"待答复：{clip(a.pending, 60)}"
        else:
            detail = a.reasons[0] if a.reasons else LEVEL_HEAD[a.level]
        lines.append(f"- {LEVEL_HEAD[a.level]}「{clip(a.text, 60)}」（会话「{clip(a.title or '无标题', 18)}」"
                     f"{a.name[5:13]}，{ago(a.age)}；{detail}）")
    lines.append("⇒ 用户本条消息涉及它们时接着做；否则在回复末尾提一句还剩这些。")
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
    stop_hooks, ws_key, idx = StopHooks(hook_dirs), workspace_key(cwd), SessionIndex(ws)
    recent = [sd for sd in idx.recent(MAX_SCAN) if idx.tail(sd) is not None]
    if not current:  # 没拿到会话 id：刚开、正在跑的那个就是自己
        fresh = [(idx.tail(sd).mtime, sd.name) for sd in recent if idx.tail(sd).open_turn and now - idx.tail(sd).mtime < 120]
        current = max(fresh)[1] if fresh else ""
    running = [sd for sd in recent if sd.name != current and idx.tail(sd).running(now)]
    running_names = {sd.name for sd in running}

    def kickoff_source(sd: Path) -> str:
        fu = idx.first(sd)
        if fu and fu[1].startswith(KICKOFF_PREFIX):
            src = idx.source_of(fu[0], {sd.name}, consumed_dir, ws_key)
            return src.name if src is not None else ""
        return ""

    # 正在运行的 400 续接会话在接着做哪个会话（那个会话的指令别再接手）
    run_continues = {s: str(meta_of(sd).get("title") or sd.name) for sd in running if (s := kickoff_source(sd))}
    cur_dir = ws / current if current else None
    cur_continues = kickoff_source(cur_dir) if cur_dir is not None and cur_dir.is_dir() else ""

    def resent(text: str, after: float, *, only_running: bool) -> str:
        """这条指令之后有没有在别的会话里作为第一条消息重新发起；有就返回那个会话的标题。"""
        for sd in recent:
            if only_running and sd.name not in running_names:
                continue
            if idx.tail(sd).last_ts <= after:
                continue
            fu = idx.first(sd)
            if fu and fu[0] > after and same_start(text, fu[1]):
                return str(meta_of(sd).get("title") or sd.name)
        return ""

    cands = sorted((sd for sd in recent if sd.name != current and sd.name not in running_names),
                   key=lambda sd: idx.tail(sd).last_ts, reverse=True)
    primary, self_session, pos = None, False, 0
    own = parse_turns(cur_dir / "messages.jsonl", stop_hooks) if cur_dir is not None and cur_dir.is_dir() else []
    if len(own) >= 2:  # 本会话被重新打开过：上一条指令就在本会话里（最后一轮是用户刚发的这条）
        prev = own[:-1]
        primary = Assessment(cur_dir, prev, Tail(False, prev[-1].last_ts, 0.0, prev[-1].end or ""), now)
        self_session = True
    else:
        while primary is None and pos < len(cands):  # 跳过没有用户消息的会话
            primary = assess(cands[pos], idx, now, consumed_dir, ws_key, stop_hooks)
            pos += 1

    lines: list[str] = []
    continued = set(run_continues) | {cur_continues}
    later: list[str] = []
    if primary is not None:
        cut = [(ts, x) for ts, x in superseded_filtered(primary) if not resent(x, ts, only_running=False)]
        taken = ""
        if primary.level != "done" and primary.instr is not None:
            taken = run_continues.get(primary.name) or resent(primary.text, primary.ts, only_running=True)
        lines = render_primary(primary, self_session=self_session, taken=taken, cut=cut)
        continued |= set(primary.chain)
        later.append(primary.text)

    others: list[Assessment] = []
    for n, sd in enumerate(cands[pos:]):
        if n >= OTHERS_SCAN or len(others) >= OTHERS_MAX or now - idx.tail(sd).last_ts > OTHERS_WINDOW:
            break
        a = assess(sd, idx, now, consumed_dir, ws_key, stop_hooks)
        if a is None:
            continue
        keep = (a.level in ("unfinished", "waiting") and a.reasons[-1:] != [WEAK_WAITING]
                and a.instr is not None and a.name not in continued
                and not any(same_start(a.text, x) for x in later if x)
                and not resent(a.text, a.ts, only_running=False))
        continued |= set(a.chain)
        later.append(a.text)
        if keep:
            others.append(a)
    lines.extend(render_others(others))

    if running:
        titles = [str(meta_of(sd).get("title") or sd.name) for sd in running]
        lines.append(f"另有 {len(running)} 个会话正在运行（不计入，别接手它们手上的任务）：{quotes(titles, 24, 3)}")
    return lines


def read_stdin_json(timeout: float = 2.0) -> dict:
    """钩子 stdin 的 JSON；交互终端 / 空 / 非 JSON / 超时 ⇒ {}。"""
    import json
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
