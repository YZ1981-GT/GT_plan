"""D1 值来源标签全中文守卫（UI 全中文：来源面板「项目 / 口径 / 取数明细」不露英文字段名）。

产出 = ``checklist_value_sources.records(…, "D1")``（检查表逐行 spec + 聚合器）+ ``d1_value_sources.adjudication_records``
（审定表段写入方），夹具与 ``test_d1_value_bindings`` 同一份。逐条查记录标签、口径说明和每个输入原子的 ``key``，
不得含 ASCII 驼峰标识符（``[a-z]+[A-Z][A-Za-z]*``，如 ``beginningBalance``）。

标签每次关联刷新都重写（``d2_value_sources.save`` → ``build_record`` → ``advance_final_value`` 以本次成功尝试为
applied_attempt，``upsert_values`` 整列覆盖 provenance），所以真库里旧的英文标签下次刷新即更新。
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Any

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_aggregates  # noqa: F401,I001
from app.services.formula_hub import d1_value_sources as dvs
from tests.formula_hub.test_d1_value_bindings import _D1_RESPONSES

CAMEL = re.compile(r"[a-z]+[A-Z][A-Za-z]*")


def camel_identifiers(records: Iterable[tuple[str, Any, list[dict[str, Any]], str, str]]) -> list[str]:
    """记录里带驼峰标识符的标签 / 口径 / 输入原子名，返回「值键 · 位置：原文」列表（空 = 通过）。"""
    out: list[str] = []
    for key, _value, inputs, label, rule in records:
        texts = [("标签", label), ("口径", rule)]
        texts += [(f"输入[{i}]", str(atom.get("key") or "")) for i, atom in enumerate(inputs or [])]
        out += [f"{key} · {where}：{text}" for where, text in texts if CAMEL.search(text or "")]
    return out


def _d1_records() -> list:
    wp_id = uuid.UUID(int=1)
    return list(cvs.records(wp_id, _D1_RESPONSES, "D1")) + list(dvs.adjudication_records(wp_id, _D1_RESPONSES, []))


def test_fixture_produces_checklist_and_adjudication_records():
    items = {r[0].split(":")[2] for r in _d1_records()}
    assert {"D1-memo-rows", "D1-interest-rows", "D1-pledge-rows", "D1-entry-rows", "D1-adj-rows"} <= items


def test_d1_value_source_labels_have_no_camel_identifiers():
    assert camel_identifiers(_d1_records()) == []


def test_mutation_camel_label_turns_guard_red():
    """变异：给一条记录的输入原子名带回英文字段名 / 标签带回字段名 ⇒ 判据打红。"""
    recs = _d1_records()
    key, value, inputs, label, rule = recs[0]
    bad_input = [{**inputs[0], "key": "年初余额 beginningBalance"}, *inputs[1:]] if inputs else [
        {"kind": "WP_ROW", "key": "年初余额 beginningBalance", "value": 0, "source_ref": None}]
    assert camel_identifiers([(key, value, bad_input, label, rule)])
    assert camel_identifiers([(key, value, inputs, f"{label} · priorProvisionAmount", rule)])
    assert camel_identifiers([(key, value, inputs, label, "Σ debitAmount")])
