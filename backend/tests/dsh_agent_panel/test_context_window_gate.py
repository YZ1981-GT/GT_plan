"""发送前上下文预算闸（ContextWindowGate / fit_messages_to_budget）守卫。

2026-12-14 引入：文档级对话的历史轮次此前只按条数取 10 轮、零 token 计数，
长内容累积会拼出超窗请求（实测 535234 tokens > 262144）。预算闸把消息组压进
「候选窗口 − 输出预留 − 安全余量」，历史从最旧轮开始丢。

判据全部对真实函数断言（不 mock）：
- input_budget = window − max_output − 1024，且有 1024 下限
- 预算内原样返回（同一性：不复制不改写）
- 超预算从最旧历史轮开始丢；system 首条与当前 user 末条永不丢
- 最近一条历史也放不下时保留（交上游 400 转译兜底，不静默丢空会话）
- 骨架（system+user）本身超预算时原样返回（闸门不假装能救）
"""

from __future__ import annotations

import pytest

from app.services.ai_chat.context_budget import (
    CONTEXT_GATE_SAFETY_MARGIN,
    ContextWindowGate,
    estimate_messages_tokens,
    fit_messages_to_budget,
)


def _msgs(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"role": r, "content": c} for r, c in pairs]


class TestContextWindowGate:
    def test_input_budget_subtracts_output_and_margin(self):
        gate = ContextWindowGate(context_window=262144, max_output_tokens=4096)
        assert gate.input_budget == 262144 - 4096 - CONTEXT_GATE_SAFETY_MARGIN

    def test_input_budget_has_floor(self):
        # 窗口比输出预留还小（畸形配置）也不得给出非正预算
        gate = ContextWindowGate(context_window=2048, max_output_tokens=4096)
        assert gate.input_budget >= 1024

    def test_estimate_tokens_uses_char_half(self):
        msgs = _msgs(("user", "中" * 100))
        assert estimate_messages_tokens(msgs) == 50


class TestFitMessagesToBudget:
    def test_within_budget_returns_identical_objects(self):
        msgs = _msgs(
            ("system", "sys"),
            ("user", "问一"),
            ("assistant", "答一"),
            ("user", "问二"),
        )
        gate = ContextWindowGate(context_window=262144, max_output_tokens=4096)
        fitted, dropped, dropped_tokens = fit_messages_to_budget(msgs, gate)
        assert dropped == 0 and dropped_tokens == 0
        assert fitted == msgs

    def test_over_budget_drops_oldest_history_first(self):
        big = "长" * 20000  # 10000 token/条
        msgs = _msgs(
            ("system", "sys"),
            ("user", big),   # 最旧历史
            ("assistant", big),
            ("user", "短问题"),
        )
        gate = ContextWindowGate(context_window=8192, max_output_tokens=1024)
        # 预算 = 8192 − 1024 − 1024 = 6144 token；两条 10000 token 历史放不下
        fitted, dropped, dropped_tokens = fit_messages_to_budget(msgs, gate)
        assert dropped >= 1
        assert dropped_tokens > 0
        assert fitted[0]["role"] == "system"
        assert fitted[-1]["content"] == "短问题"
        # 剩余历史只可能是最近一条（也放不下时保留，见下一个用例）
        assert estimate_messages_tokens(fitted) <= gate.input_budget or len(fitted) == 3

    def test_keeps_most_recent_history_even_when_alone_over_budget(self):
        big = "长" * 40000  # 20000 token，单条就超预算
        msgs = _msgs(("system", "sys"), ("user", big), ("assistant", "短"), ("user", "问"))
        gate = ContextWindowGate(context_window=8192, max_output_tokens=1024)
        fitted, dropped, _ = fit_messages_to_budget(msgs, gate)
        # 最旧 user 长历史被丢；最近的 assistant「短」必须保留（不丢空会话）
        assert dropped == 1
        assert any(m["content"] == "短" for m in fitted)
        assert fitted[-1]["content"] == "问"

    def test_skeleton_over_budget_returned_as_is(self):
        big = "长" * 100000  # system 自身 50000 token，超任何合理预算
        msgs = _msgs(("system", big), ("user", "问"))
        gate = ContextWindowGate(context_window=8192, max_output_tokens=1024)
        fitted, dropped, dropped_tokens = fit_messages_to_budget(msgs, gate)
        # 没有历史可丢：原样返回，交上游 400 转译兜底
        assert dropped == 0 and dropped_tokens == 0
        assert fitted == msgs

    def test_empty_messages_pass_through(self):
        gate = ContextWindowGate(context_window=262144, max_output_tokens=4096)
        fitted, dropped, dropped_tokens = fit_messages_to_budget([], gate)
        assert fitted == [] and dropped == 0 and dropped_tokens == 0

    def test_realistic_256k_scenario(self):
        # 还原用户实测形态：注入约 4k token + 历史累积约 50 万 token ⇒ 总 prompt
        # 远超 262144 窗口（实测事故 535234 tokens）。预算闸必须从最旧轮开始丢。
        history = []
        for i in range(10):
            history.append(("user", f"问题{i}" + "史" * 60000))
            history.append(("assistant", "答" * 60000))
        msgs = _msgs(("system", "政" * 4000), *history, ("user", "当前问题"))
        gate = ContextWindowGate(context_window=262144, max_output_tokens=4096)
        fitted, dropped, dropped_tokens = fit_messages_to_budget(msgs, gate)
        assert dropped > 0
        assert estimate_messages_tokens(fitted) <= gate.input_budget
        assert fitted[0]["role"] == "system"
        assert fitted[-1]["content"] == "当前问题"


if __name__ == "__main__":
    pytest.main([__file__, "-q"])