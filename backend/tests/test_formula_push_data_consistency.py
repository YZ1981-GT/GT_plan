"""公式推送规则、元数据与覆盖清单的一致性守卫。"""
from __future__ import annotations

import glob
import json
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"


def _load():
    rules = json.loads((DATA / "formula_push_rules.json").read_text(encoding="utf-8"))["rules"]
    cov = json.loads((DATA / "formula_push_coverage.json").read_text(encoding="utf-8"))
    meta_codes = {Path(p).stem.upper() for p in glob.glob(str(DATA / "formula_meta" / "*.json"))}
    return rules, cov, meta_codes


def test_rule_ids_unique_and_bound_to_known_subjects():
    rules, cov, meta_codes = _load()
    ids = [str(r["rule_id"]) for r in rules]
    assert not [rid for rid, n in Counter(ids).items() if n > 1]
    not_applicable = {e["wp_code"] for e in cov.get("not_applicable", [])}
    unknown = sorted({rid.split(".")[0] for rid in ids} - meta_codes - not_applicable)
    assert unknown == []


def test_coverage_rule_counts_match_rules():
    rules, cov, _ = _load()
    actual = Counter(str(r["rule_id"]).split(".")[0] for r in rules)
    cov_counts = {e["wp_code"]: e.get("rule_count", 0) for e in cov.get("entries", [])}
    for code, count in actual.items():
        assert cov_counts.get(code) == count, f"{code} 覆盖计数与规则数不一致"
    for code, count in cov_counts.items():
        assert actual.get(code, 0) == count, f"{code} 覆盖计数与规则数不一致"

def test_dn_subjects_are_covered_by_coverage_or_not_applicable():
    """D~N 公式科目：每个元数据科目都要在覆盖清单或“不适用”里出现；无规则科目必须显式登记。"""
    rules, cov, meta_codes = _load()
    covered = {str(e["wp_code"]).upper() for e in cov.get("entries", [])}
    covered |= {str(e["wp_code"]).upper() for e in cov.get("not_applicable", [])}
    assert meta_codes <= covered, f"缺少覆盖登记：{sorted(meta_codes - covered)}"
    rule_codes = {str(r["rule_id"]).split(".")[0].upper() for r in rules}
    dn = "DEFGHIJKLMN"
    dn_no_rule = sorted(code for code in meta_codes if code[0] in dn and code not in rule_codes)
    assert set(dn_no_rule) <= {"J3", "L7", "M8"}, f"D~N 无规则科目未登记：{dn_no_rule}"
