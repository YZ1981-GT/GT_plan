# -*- coding: utf-8 -*-
"""国企附注模板的无括号编制指引不进入交付正文。

spec note-deliverable-content-and-template-quality R1：生成分流与交付过滤共用窄判据；
合法业务「注：」必须保留，八、89 两条连续说明必须整组移出正文。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.disclosure_engine import classify_template_content, identify_guidance, is_guidance_paragraph
from app.services.note_deliverable_filter import deliverable_text_blocks
from app.services.note_text_word_render import _Para

DATA = Path(__file__).resolve().parents[2] / "data" / "note_template_soe.json"

DIRECT_GUIDANCE = (
    "注：企业应说明本期已到期未支付的应付票据总金额。",
    "注：包括重要的超过1 年未支付的应付股利，应披露未支付原因。",
    "注：企业应详细披露各项调整原因。",
    "注：1.应披露终止经营的资产（或处置组）确认的减值损失及其转回金额。",
    "2.终止经营的项目或资产应逐一在报告中披露。",
    "注：关联交易约定以净额结算的，应收关联方款项可以抵销后金额填列。",
    "注：关联交易约定以净额结算的，应付关联方款项可以抵销后金额填列。",
)
LEGITIMATE_NOTE = "注：期末余额中无持本公司5%以上表决权股份的股东单位欠款。"


def _lines(text: str) -> list[str]:
    note = SimpleNamespace(note_section="八、99", section_title="测试", text_content=text, table_data=None)
    out: list[str] = []
    for block in deliverable_text_blocks(note):
        if isinstance(block, _Para):
            out.extend((block.prefix + "".join(run.text for run in block.runs)).split("\n"))
    return [line for line in out if line.strip()]


@pytest.mark.parametrize("line", DIRECT_GUIDANCE)
def test_plain_template_requirements_are_guidance_in_generation_and_delivery(line: str) -> None:
    assert is_guidance_paragraph(line)
    substantive, guidance, per_table = classify_template_content([line], None, [])
    assert substantive is None and guidance == line and per_table == {}
    assert identify_guidance(line) == (line, "")
    assert _lines(f"本公司执行企业会计准则。\n{line}\n期末金额为 100 元。") == [
        "本公司执行企业会计准则。", "期末金额为 100 元。",
    ]


def test_legitimate_business_note_is_not_filtered() -> None:
    assert not is_guidance_paragraph(LEGITIMATE_NOTE)
    assert identify_guidance(LEGITIMATE_NOTE) is None
    assert _lines(LEGITIMATE_NOTE) == [LEGITIMATE_NOTE]


def test_termination_guidance_is_removed_as_a_complete_pair() -> None:
    text = "\n".join(DIRECT_GUIDANCE[3:5])
    assert _lines(text) == []
    substantive, guidance, _ = classify_template_content(list(DIRECT_GUIDANCE[3:5]), None, [])
    assert substantive is None and guidance == "\n\n".join(DIRECT_GUIDANCE[3:5])


def test_soe_seed_keeps_requirements_out_of_text_sections_and_in_guidance() -> None:
    sections = {s["section_number"]: s for s in json.loads(DATA.read_text(encoding="utf-8"))["sections"]}
    for code in ("八、36", "八、42", "八、63", "八、89", "十一、关联方应收应付款项"):
        text = "\n".join(sections[code].get("text_sections") or [])
        assert not any(line in text for line in DIRECT_GUIDANCE), (code, text)
    guidance = "\n".join(
        str(table.get("guidance") or "")
        for code in ("八、36", "八、42", "八、63", "八、89", "十一、关联方应收应付款项")
        for table in sections[code].get("tables") or []
    )
    for phrase in ("已到期未支付", "超过1 年未支付", "详细披露各项调整原因", "终止经营的项目或资产", "净额结算"):
        assert phrase in guidance, phrase


def test_m6_rebuild_script_does_not_restore_guidance_to_text_sections() -> None:
    from scripts.fix.fix_note_m_equity_structure import TEXT_M6_SOE

    assert TEXT_M6_SOE == []
