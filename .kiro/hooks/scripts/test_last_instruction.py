# -*- coding: utf-8 -*-
"""last_instruction.py 自测：用合成的会话记录覆盖各种结束方式（python test_last_instruction.py 或 pytest）。

记录格式照真实 messages.jsonl（紧凑 JSON，键序 id / timestamp / payload）；夹具写在仓库根
tmp_last_instruction_selftest/（tmp_* 已 gitignore），跑完删除。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import last_instruction as li  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
BASE = REPO / "tmp_last_instruction_selftest"
NOW = 1_797_400_000.0  # 固定的「现在」
LONG = "你分析下项目中的公式管理功能，比照 D1 继续修复 D2~D7、E1、F1~F4 以及到 N 的所有科目底稿的公式管理"
ERR_400 = '{"error":{"message":"maximum context length is 262144 tokens","param":"input_tokens","code":400}}'


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class World:
    """一套隔离的会话记录根目录 + 钩子目录 + 交接归档目录。"""

    def __init__(self, name: str):
        self.root = BASE / name
        shutil.rmtree(self.root, ignore_errors=True)
        self.ws = self.root / "ws"
        self.sessions = self.root / "sessions" / "wshash"
        self.hooks = self.root / "hooks"
        self.consumed = self.root / "consumed"
        for d in (self.ws, self.sessions, self.hooks, self.consumed):
            d.mkdir(parents=True)
        self.stop_id = self._hook("auto-save-memory.json", "Stop")
        self.ask_id = self._hook("restate.json", "UserPromptSubmit")

    def _hook(self, name: str, trigger: str) -> str:
        f = self.hooks / name
        hook = {"name": name, "trigger": trigger, "action": {"type": "agent", "prompt": "x"}}
        f.write_text(json.dumps({"version": "v1", "hooks": [hook]}), encoding="utf-8")
        return f"{f}#hook-0"

    def session(self, sid: str, title: str = "会话", start: float = NOW - 3600) -> "Sess":
        return Sess(self, sid, title, start)

    def run(self, current: str = "sess_current") -> str:
        lines = li.briefing_lines({"session_id": current, "cwd": str(self.ws)},
                                  sessions_root=self.root / "sessions", consumed_dir=self.consumed,
                                  hook_dirs=[self.hooks], now=NOW)
        return "\n".join(lines)


class Sess:
    """按真实顺序逐条追加记录，每条记录比上一条晚 5 秒。"""

    def __init__(self, world: World, sid: str, title: str, start: float):
        self.w, self.sid, self.t, self.n = world, sid, start, 0
        self.dir = world.sessions / sid
        self.dir.mkdir()
        meta = {"id": sid, "title": title, "workspacePaths": [str(world.ws)]}
        (self.dir / "session.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        self.lines: list[str] = []
        self.user_ts = 0.0

    def at(self, t: float) -> "Sess":
        """把时钟拨到 t（模拟两轮之间隔了很久）。"""
        self.t = t
        return self

    def rec(self, ptype: str, rid: str = "", spaced: bool = False, **payload) -> "Sess":
        self.t += 5
        self.n += 1
        obj = {"id": rid or f"r{self.n}", "timestamp": iso(self.t), "payload": {"type": ptype, **payload}}
        self.lines.append(json.dumps(obj, ensure_ascii=False, separators=None if spaced else (",", ":")))
        return self

    def user(self, text: str, images: int = 0) -> "Sess":
        self.rec("user", content=text, images=[{}] * images, documents=[])
        self.user_ts = self.t
        return self.rec("turn_start")

    def say(self, text: str) -> "Sess":
        return self.rec("assistant", content=text, operationType="Say")

    def ask_hook(self) -> "Sess":
        return self.rec("ContextualHookInvoked", hookId=self.w.ask_id, hookActionType="askAgent")

    def stop_hook(self) -> "Sess":
        return self.rec("ContextualHookInvoked", hookId=self.w.stop_id, hookActionType="askAgent")

    def end(self, reason: str = "end_turn") -> "Sess":
        return self.rec("turn_end", stopReason=reason)

    def todo(self, desc: str, tasks: list[tuple[str, bool]]) -> "Sess":
        cid = f"todo{self.n}"
        self.rec("tool_call", rid=f"{cid}-call", toolCallId=cid, toolName="todo_list", args={})
        items = [{"id": str(i), "task_description": d, "completed": c} for i, (d, c) in enumerate(tasks, 1)]
        content = json.dumps({"tasks": items, "description": desc}, ensure_ascii=False)
        return self.rec("tool_result", rid=f"{cid}-result", toolCallId=cid, content=content)

    def write(self, age: float | None = None) -> "Sess":
        mj = self.dir / "messages.jsonl"
        mj.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        m = self.t if age is None else NOW - age
        os.utime(mj, (m, m))
        return self


def test_done_by_progress():
    w = World("done")
    (w.session("sess_a", "公式管理").user(LONG).ask_hook().say("我的理解：……").say("全部改完并验证")
     .stop_hook().say("【指令进度】已完成：D2~N 全部；剩余：无").end().write())
    out = w.run()
    assert "✅ 已完成" in out and "进度记录写明没有剩余" in out and "⇒" not in out, out


def test_unfinished_progress_then_followup():
    w = World("left")
    s = w.session("sess_a", "公式管理")
    s.user(LONG).say("D 类改完").stop_hook().say("【指令进度】已完成：D2~D7；剩余：E1、F1~F4、G~N").end()
    s.user("推送").say("推送完成 v1.0.9").stop_hook().end().write()
    out = w.run()
    assert "⚠️ 未完成" in out and "剩余：E1、F1~F4、G~N" in out, out
    assert "之后又说：「推送」" in out and "之后又做了 1 轮" in out and "本次会话先接着做剩余部分" in out, out


def test_cancelled_mid_work_vs_during_stop_hooks():
    w = World("cancel")
    w.session("sess_a").user(LONG).say("开始改 D2").end("cancelled").write()
    out = w.run()
    assert "⚠️ 未完成" in out and "做到一半被打断" in out and "停在：「开始改 D2」" in out, out
    w = World("cancel_in_hook")  # Stop 钩子触发后才被打断：正文已经做完
    w.session("sess_a").user(LONG).say("全部改完并验证").stop_hook().say("编排器扫描中").end("cancelled").write()
    out = w.run()
    assert "✅ 已完成" in out, out


def test_overflow():
    w = World("overflow")
    w.session("sess_a").user(LONG).say("改到 D5").say(ERR_400).end("error").write()
    out = w.run()
    assert "上下文超限（400）中断" in out and "停在：「改到 D5」" in out, out


def test_running_and_current_excluded():
    w = World("running")
    (w.session("sess_old", "旧任务", start=NOW - 7200).user(LONG).say("做完").stop_hook()
     .say("【指令进度】已完成：全部；剩余：无").end().write())
    w.session("sess_busy", "并发任务", start=NOW - 300).user("另一个会话正在做的一项很长的任务描述").say("进行中").write(age=20)
    w.session("sess_current", "本会话", start=NOW - 10).user("新会话里的第一条消息，内容足够长").write(age=1)
    out = w.run(current="sess_current")
    assert "会话「旧任务」" in out and "✅ 已完成" in out, out
    assert "另有 1 个会话正在运行" in out and "「并发任务」" in out and "「本会话」" not in out, out


def test_resumed_current_session_reports_itself():
    w = World("resumed")
    s = w.session("sess_current", "本会话", start=NOW - 600)
    s.user(LONG).say("开始").end("cancelled")
    s.user("你需要先给开场简报钩子加上一条指令完成情况的判断").write(age=1)
    out = w.run(current="sess_current")
    assert "本会话此前" in out and "做到一半被打断" in out and "公式管理" in out, out


def test_todo_left_without_progress():
    w = World("todo")
    (w.session("sess_a").user(LONG).todo("公式推广", [("D 类", True), ("E1", False), ("F 类", False)])
     .say("先做到这").stop_hook().end().write())
    out = w.run()
    assert "⚠️ 未完成" in out and "任务清单 1/3 项完成" in out and "未勾：E1；F 类" in out, out


def test_superseded_and_resent():
    w = World("superseded")
    s = w.session("sess_a")
    s.user(LONG).say("开始").end("cancelled")
    s.user("给会话开场简报钩子加上一条指令是否完成的判断").say("改好了").stop_hook()
    s.say("【指令进度】已完成：钩子；剩余：无").end().write()
    out = w.run()
    assert "✅ 已完成" in out and "更早被打断" in out and "公式管理" in out, out
    w = World("resent")  # 原样重发不算被接替
    s = w.session("sess_a")
    s.user(LONG).say("开始").end("cancelled")
    s.user(LONG).say("改好了").stop_hook().say("【指令进度】已完成：全部；剩余：无").end().write()
    out = w.run()
    assert "更早被打断" not in out, out


def test_kickoff_chain():
    for via_handoff in (True, False):  # 按交接归档找来源 / 兜底按时间找 400 结束的会话
        w = World(f"chain_{via_handoff}")
        o = w.session("sess_origin", "原会话", start=NOW - 3000)
        o.user(LONG).say("D 类做完").say(ERR_400).end("error").write()
        k = w.session("sess_kick", "续接会话", start=o.t + 30)
        k.user(li.KICKOFF_PREFIX + "（上一会话超过上下文上限，交接摘要已由上下文守卫自动附上）")
        if via_handoff:
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(k.user_ts + 1))
            note = w.consumed / f"{li.workspace_key(str(w.ws))}-{stamp}.md"
            note.write_text("<!-- source_session: sess_origin -->\n# 会话交接摘要", encoding="utf-8")
        k.say("E1 做完").stop_hook().say("【指令进度】已完成：D 类、E1；剩余：F1~F4、G~N").end().write()
        out = w.run()
        assert "经 1 次上下文超限续接" in out and "公式管理" in out and "剩余：F1~F4、G~N" in out, out


def test_waiting():
    w = World("wait_pending")
    (w.session("sess_a").user(LONG).say("要不要清理旧值？")
     .rec("pending_interaction", rid="q1-pending", toolCallId="q1", question="残留旧值要清理吗？").write(age=3600))
    out = w.run()
    assert "⏸ 等你决定" in out and "未答复的提问：「残留旧值要清理吗？」" in out, out
    w = World("wait_progress")
    (w.session("sess_a").user(LONG).say("做完能做的").stop_hook()
     .say("【指令进度】已完成：任务 1~13；剩余：待你决定：要不要清理残留旧值").end().write())
    out = w.run()
    assert "⏸ 等你决定" in out and "先把待决事项摆给用户" in out, out


def test_short_instruction_with_attachment():
    w = World("short")
    w.session("sess_a").user("修复这个问题", images=1).say("修好了").stop_hook().end().write()
    out = w.run()
    assert "「修复这个问题」（附 1 个文件）" in out and "✅ 已完成" in out, out


def test_spaced_json_missing_root_and_old_session():
    w = World("spaced")  # 记录不是紧凑 JSON：走完整解析
    s = w.session("sess_a")
    s.rec("user", spaced=True, content=LONG, images=[], documents=[]).rec("turn_start", spaced=True)
    s.rec("assistant", spaced=True, content="做完了", operationType="Say")
    s.rec("turn_end", spaced=True, stopReason="end_turn").write()
    out = w.run()
    assert "✅ 已完成" in out, out
    assert li.briefing_lines({"cwd": str(w.ws)}, sessions_root=w.root / "nope", consumed_dir=w.consumed,
                             hook_dirs=[w.hooks], now=NOW) == []
    w = World("old")
    w.session("sess_a", start=NOW - 5 * 86400).user(LONG).say("开始").end("cancelled").write()
    out = w.run()
    assert "超过 3 天" in out and "仅供参考" in out and "本次会话先接着做" not in out, out


def test_resent_elsewhere():
    """被打断的指令已在后来的会话里重发 ⇒ 不再列为遗留；没做完的指令正在别的会话里跑 ⇒ 别接手。"""
    w = World("resent_later")
    s = w.session("sess_a", "钩子会话", start=NOW - 7200)
    s.user(LONG).say("开始").end("cancelled")
    s.at(NOW - 1000).user("给会话开场简报钩子加上一条指令是否完成的判断").say("改好了").stop_hook()
    s.say("【指令进度】已完成：钩子；剩余：无").end().write()
    w.session("sess_b", "重发的会话", start=NOW - 5000).user(LONG).say("做完").stop_hook().end().write()
    out = w.run()
    assert "会话「钩子会话」" in out and "✅ 已完成" in out and "更早被打断" not in out, out
    w = World("taken")
    w.session("sess_a", "做了一半", start=NOW - 7200).user(LONG).say("开始改 D2").end("cancelled").write()
    w.session("sess_busy", "并发会话", start=NOW - 300).user(LONG).say("正在改").write(age=10)
    out = w.run()
    assert "⚠️ 未完成" in out and "别接手" in out and "「并发会话」" in out, out
    assert "本次会话先接着做剩余部分" not in out, out


def test_table_rows_and_error_text_not_leftovers():
    w = World("table")
    w.session("sess_a").user(LONG).say("| spec | 进度 | 剩余 |\n|---|---|---|\n| a | 3/3 | 无 |").stop_hook().end().write()
    out = w.run()
    assert "✅ 已完成" in out, out
    w = World("err_text")
    plugin_err = "❌ 上游返回 400：对话内容超过了模型的上下文上限。请新开会话，或换一个上下文更大的模型。\n" + ERR_400
    w.session("sess_a").user(LONG).say("改到 D5").say(plugin_err).end("error").write()
    out = w.run()
    assert "最后回复提到" not in out and "停在：「改到 D5」" in out, out

def test_progress_quote_not_parsed():
    """正文里引用进度行格式不算进度记录；以标记开头的真进度行（带加粗）照常解析。"""
    w = World("quote")
    (w.session("sess_a").user(LONG).say("钩子会让模型写一行「【指令进度】已完成：…；剩余：…」，下个会话据此判断")
     .stop_hook().end().write())
    out = w.run()
    assert "✅ 已完成" in out and "进度记录" not in out, out
    w = World("quote_then_real")
    (w.session("sess_a").user(LONG).say("说明：格式是「【指令进度】已完成：…；剩余：…」")
     .stop_hook().say("**【指令进度】** 已完成：D 类；剩余：E1、F 类").end().write())
    out = w.run()
    assert "⚠️ 未完成" in out and "剩余：E1、F 类" in out, out


def test_waiting_from_reply_and_heading_not_counted():
    w = World("wait_reply")
    w.session("sess_a").user(LONG).say("能做的都做完了。\n需要你决定：残留旧值要不要清理").stop_hook().end().write()
    out = w.run()
    assert "⏸ 等你决定" in out and "要你决定的事" in out, out
    w = World("heading")  # 「需要你知道的」是回复结尾的提示标题，不是待决事项
    w.session("sess_a").user(LONG).say("全部改完。\n需要你知道的：重载窗口后才生效").stop_hook().end().write()
    out = w.run()
    assert "✅ 已完成" in out, out


def test_other_unfinished_listed():
    """没做完的会话后面又有别的会话结束，也要列出来（并发会话的常态）。"""
    w = World("others")
    (w.session("sess_old", "公式推广", start=NOW - 9000).user(LONG).say("D 类做完").stop_hook()
     .say("【指令进度】已完成：D2~D7；剩余：E1、F1~F4、G~N").end().write())
    (w.session("sess_new", "推送", start=NOW - 3000).user("看下 dev1.0 分支有没有红的测试问题").say("没有红")
     .stop_hook().say("【指令进度】已完成：检查；剩余：无").end().write())
    out = w.run()
    assert "✅ 已完成" in out and "其他近 24 小时没做完的指令" in out, out
    assert "剩余：E1、F1~F4、G~N" in out and "会话「公式推广」" in out, out
    w = World("others_weak")  # 只凭回复字样判出的「等你决定」不另列（那个会话的事多半已在后来处理过）
    (w.session("sess_old", "旧评估", start=NOW - 9000).user(LONG).say("分析完了。\n需要你决定：先做哪一项")
     .stop_hook().end().write())
    (w.session("sess_new", "推送", start=NOW - 3000).user("看下 dev1.0 分支有没有红的测试问题").say("没有红")
     .stop_hook().say("【指令进度】已完成：检查；剩余：无").end().write())
    out = w.run()
    assert "✅ 已完成" in out and "其他近 24 小时没做完的指令" not in out, out


def test_continued_sessions_not_listed():
    """400 后已由续接会话做完的来源会话，不再算没做完。"""
    w = World("continued")
    o = w.session("sess_origin", "原会话", start=NOW - 9000)
    o.user(LONG).say("D 类做完").say(ERR_400).end("error").write()
    k = w.session("sess_kick", "续接会话", start=o.t + 30)
    k.user(li.KICKOFF_PREFIX + "（上一会话超过上下文上限）").say("全部做完").stop_hook()
    k.say("【指令进度】已完成：全部；剩余：无").end().write()
    other = "另一件和公式无关的很长的事情要做完"
    w.session("sess_new", "别的", start=NOW - 600).user(other).say("好了").stop_hook().end().write()
    out = w.run()
    assert "上一条指令完成情况：✅ 已完成" in out and "其他近 24 小时没做完的指令" not in out, out
    # 续接会话后来换了新指令 / 续接会话还在运行：文本对不上，只能靠续接链认出来源会话已被接着做
    for running in (False, True):
        w = World(f"continued_{running}")
        o = w.session("sess_origin", "原会话", start=NOW - 9000)
        o.user(LONG).say("D 类做完").say(ERR_400).end("error").write()
        k = w.session("sess_kick", "续接会话", start=o.t + 30)
        k.user(li.KICKOFF_PREFIX + "（上一会话超过上下文上限）").say("接着做了 E1")
        if running:
            k.write(age=30)
        else:
            k.stop_hook().end().user("顺便把开场简报的输出再精简一点，别太长").say("精简好了").stop_hook().end().write()
        w.session("sess_new", "别的", start=NOW - 600).user(other).say("好了").stop_hook().end().write()
        out = w.run()
        assert "上一条指令完成情况：✅ 已完成" in out and "其他近 24 小时没做完的指令" not in out, (running, out)


def test_running_by_last_record():
    """工具、子代理执行期间父会话不写记录：按最后一条记录放宽「还在运行」的时限。"""
    w = World("run_sub")
    (w.session("sess_busy", "子代理会话", start=NOW - 3000).user("子代理在跑的那条很长的指令内容甲")
     .say("交给子代理").rec("sub_agent_start", subSessionId="x").write(age=40 * 60))
    (w.session("sess_tool", "长命令会话", start=NOW - 3000).user("长命令在跑的那条很长的指令内容乙")
     .say("跑全量测试").rec("session_metadata").write(age=20 * 60))
    (w.session("sess_dead", "断掉的会话", start=NOW - 4000).user("已经断掉的那条很长的指令内容丙丙")
     .say("开始").rec("tool_result", rid="y-result", toolCallId="y", content="ok").write(age=20 * 60))
    out = w.run()
    assert "另有 2 个会话正在运行" in out and "子代理会话" in out and "长命令会话" in out, out
    assert "会话「断掉的会话」" in out and "动手前先确认那个会话没在别的窗口里还在跑" in out, out


def test_refinement_not_superseded_and_followup_cue():
    w = World("refine")  # 打断后补一句「你只…」是在改原指令，原指令不算被丢下
    s = w.session("sess_a")
    s.user(LONG).say("开始").end("cancelled")
    s.user("你只生成建议文档和三件套，不用直接干").say("写好了").stop_hook()
    s.say("【指令进度】已完成：建议文档；剩余：无").end().write()
    out = w.run()
    assert "✅ 已完成" in out and "更早被打断" not in out, out
    w = World("cue")  # 带「继续」的短消息是跟进，指令仍是原来那条
    s = w.session("sess_a")
    s.user(LONG).say("D 类做完").stop_hook().say("【指令进度】已完成：D 类；剩余：E~N").end()
    s.user("未做到位的你继续修复，仍注意的也完成。").say("又做了一部分").stop_hook().end().write()
    out = w.run()
    assert "公式管理" in out and "之后又说：「未做到位的你继续修复" in out and "剩余：E~N" in out, out


def test_stalled_tool_use():
    w = World("stalled")
    w.session("sess_a").user(LONG).say("改到一半").stop_hook().end("tool_use").write()
    out = w.run()
    assert "⚠️ 未完成" in out and "停在工具调用上" in out, out


def test_malformed_records_do_not_crash():
    w = World("garbage")
    s = w.session("sess_a")
    s.user(LONG).say("做完").stop_hook().end()
    s.lines.insert(1, "{not json")
    s.lines.append('{"id":"x","timestamp":"bad","payload":{"type":"assistant","content":123}}')
    s.write()
    (s.dir / "session.json").write_text("{broken", encoding="utf-8")
    w.session("sess_b").write()  # 只有空记录的会话
    out = w.run()
    assert "上一条指令完成情况：✅ 已完成" in out, out


def teardown_module(module=None):
    shutil.rmtree(BASE, ignore_errors=True)


def run_all() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}\n{e}\n")
    teardown_module()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(run_all())
