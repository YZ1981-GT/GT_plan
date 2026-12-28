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
