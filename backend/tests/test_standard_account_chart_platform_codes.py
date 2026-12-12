"""标准科目表与平台公式同一套编码（2026-11-29 端到端链路验证抓到）。

``standard_account_chart.json`` 原来把权益编在 3xxx（3001 实收资本 / 3201 利润分配）、成本编在 4xxx
（4001 生产成本），而报表公式、公式推送规则与客户科目表都用 2006 国标（4001 实收资本 / 4104 利润分配 /
5001 生产成本 / 1416 存货跌价准备）。新项目入库后自动映射按编码先匹配：客户「4001.01 实收资本_国有资本」
被映射到「400101 直接材料」、「4104 利润分配」被映射到 3201 ⇒ 报表取 TB('4001') / TB('4104') 恒 0；
调整分录用 1416 时报「科目编码不存在于标准科目表中」。

判据：
1. 报表公式种子与推送规则里出现的每个科目码都在标准科目表里（按一级码，区间端点除外）；
2. 关键码的名称钉死（防再被改回旧制口径）；
3. 不得出现同一码两个名称，也不得残留旧制 3xxx 权益 / 5xxx 损益段。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data"
CHART = DATA / "standard_account_chart.json"
_TB_CODE = re.compile(r"""(?:SUM_)?TB\(\s*['"]([0-9]{4}(?:[-.]?[0-9]{2})*)(?:~[0-9]{4})?['"]""")


def _chart() -> dict[str, str]:
    accounts = json.loads(CHART.read_text(encoding="utf-8-sig"))["accounts"]
    out: dict[str, str] = {}
    for a in accounts:
        assert a["code"] not in out, f"标准科目表重复编码 {a['code']}"
        out[a["code"]] = a["name"]
    return out


_FORMULA_KEYS = {"formula", "expression"}


def _formula_strings(node):
    """只取公式字段（``formula`` / ``expression``）：说明文字里引用的旧错码不算引用。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _FORMULA_KEYS and isinstance(value, str):
                yield value
            else:
                yield from _formula_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _formula_strings(item)


def _referenced_codes(path: Path) -> set[str]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return {m.group(1)[:4] for text in _formula_strings(data) for m in _TB_CODE.finditer(text)}


@pytest.mark.parametrize("source", ["report_config_seed.json", "formula_push_rules.json"])
def test_every_referenced_level1_code_exists_in_chart(source):
    level1 = {code[:4] for code in _chart()}
    referenced = _referenced_codes(DATA / source)
    assert referenced, f"{source} 没抽到任何 TB 科目码（正则失效会让本用例空转）"
    missing = sorted(referenced - level1 - _KNOWN_ABSENT.get(source, set()))
    assert not missing, f"{source} 引用了标准科目表没有的一级码：{missing}"


#: 公式引用、但平台标准科目表有意不收的码（每条写明理由；码收进科目表后必须删掉这一条）
_KNOWN_ABSENT: dict[str, set[str]] = {
    "report_config_seed.json": set(),
    "formula_push_rules.json": set(),
}


def test_known_absent_entries_are_still_absent():
    level1 = {code[:4] for code in _chart()}
    stale = {src: sorted(codes & level1) for src, codes in _KNOWN_ABSENT.items() if codes & level1}
    assert not stale, f"豁免清单里的码已经在科目表里了，删掉豁免：{stale}"


@pytest.mark.parametrize(("code", "name"), [
    ("4001", "实收资本"), ("4002", "资本公积"), ("4003", "其他综合收益"), ("4101", "盈余公积"),
    ("4103", "本年利润"), ("4104", "利润分配"), ("4201", "库存股"), ("4301", "专项储备"), ("4401", "其他权益工具"),
    ("5001", "生产成本"), ("5101", "制造费用"), ("5301", "研发支出"),
    ("1124", "应收款项融资"), ("1416", "存货跌价准备"), ("1651", "使用权资产"), ("2651", "租赁负债"), ("1704", "开发支出"),
    ("6001", "主营业务收入"), ("6401", "主营业务成本"),
])
def test_platform_codes_have_platform_names(code, name):
    assert _chart().get(code) == name


def test_no_legacy_equity_or_duplicate_pl_segment():
    chart = _chart()
    legacy = {c: n for c, n in chart.items() if c[:1] == "3"}
    assert not legacy, f"残留旧制 3xxx 权益段：{legacy}"
    duplicate_pl = {c: n for c, n in chart.items() if c[:1] == "5" and n in {"主营业务收入", "主营业务成本", "管理费用"}}
    assert not duplicate_pl, f"残留与 6xxx 重复的旧制 5xxx 损益段：{duplicate_pl}"


def test_children_point_to_existing_parents():
    accounts = json.loads(CHART.read_text(encoding="utf-8-sig"))["accounts"]
    codes = {a["code"] for a in accounts}
    orphans = [a["code"] for a in accounts if a.get("parent_code") and a["parent_code"] not in codes]
    assert not orphans, f"下级科目的上级不存在：{orphans}"
