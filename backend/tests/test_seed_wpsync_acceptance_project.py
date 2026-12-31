"""`seed_wpsync_acceptance_project` 的纯函数：入口定码顺序、模板路径前缀、幂等计划、对照报告。

不连库：全部用内存数据（脚本只在 `run()` 里才连库）。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_SEED_PATH = Path(__file__).resolve().parents[1] / "scripts" / "seed" / "seed_wpsync_acceptance_project.py"
_SPEC = importlib.util.spec_from_file_location("test_seed_wpsync_acceptance_project_script", _SEED_PATH)
assert _SPEC is not None and _SPEC.loader is not None
seed = importlib.util.module_from_spec(_SPEC)
# dataclass 解析字符串注解要从 sys.modules 取模块，先登记再执行
sys.modules[_SPEC.name] = seed
_SPEC.loader.exec_module(seed)


ADJUDICATION = {
    "xlsx/gt-d2-inspection": {"entry_id": "xlsx/gt-d2-inspection", "wp_codes": ["D2"],
                              "resolvable_for_provisioning": True},
    "xlsx/gt-g4-bond-investment-main": {"wp_codes": ["G4"], "resolvable_for_provisioning": True},
    "xlsx/gt-g4-bond-investment-ecl": {"wp_codes": ["G4", "G4"], "resolvable_for_provisioning": True},
    "xlsx/blocked": {"wp_codes": ["X1"], "resolvable_for_provisioning": False,
                     "not_provisionable_reason": "码域冲突"},
}
MANIFEST = {
    "xlsx/gt-d2-inspection": ("D2-6", "D2-7"),
    "xlsx/gt-k4-other-current-liabilities": ("K4O",),
    "xlsx/only-manifest": ("Q9",),
}
TEMPLATE_PATHS = {
    "xlsx/gt-k4-other-current-liabilities": "K/K4 其他流动负债.xlsx",
    # 与裁决不同的模板前缀：裁决必须优先（B60 曾因模板路径反查选错码）
    "xlsx/gt-g4-bond-investment-main": "G/G4B 另一个码.xlsx",
}


def _resolve(entry_id: str, group: str = "g"):
    return seed.resolve_entry_codes(entry_id, group, adjudication=ADJUDICATION,
                                    template_paths=TEMPLATE_PATHS, manifest_patterns=MANIFEST)


# ── 定码顺序 ────────────────────────────────────────────────────────────────


def test_adjudication_wins_over_manifest_patterns():
    got = _resolve("xlsx/gt-d2-inspection")
    assert got.wp_codes == ("D2",)
    assert got.source == "adjudication"


def test_adjudication_wins_over_contract_template_prefix():
    got = _resolve("xlsx/gt-g4-bond-investment-main")
    assert got.wp_codes == ("G4",)
    assert got.source == "adjudication"


def test_adjudication_codes_are_deduplicated():
    assert _resolve("xlsx/gt-g4-bond-investment-ecl").wp_codes == ("G4",)


def test_missing_adjudication_uses_contract_template_prefix_not_phantom_manifest_code():
    got = _resolve("xlsx/gt-k4-other-current-liabilities")
    assert got.wp_codes == ("K4",)
    assert got.source == "contract_template_path"


def test_manifest_heuristic_is_last_resort():
    got = _resolve("xlsx/only-manifest")
    assert got.wp_codes == ("Q9",)
    assert got.source == "manifest_heuristic"


def test_not_provisionable_adjudication_yields_no_codes_and_does_not_fall_back():
    got = _resolve("xlsx/blocked")
    assert got.wp_codes == ()
    assert got.source == "adjudication"
    assert "码域冲突" in (got.note or "")


def test_unknown_entry_is_unresolved():
    got = _resolve("xlsx/nobody")
    assert got.wp_codes == ()
    assert got.source == "unresolved"


@pytest.mark.parametrize(("path", "code"), [
    ("K/K4 其他流动负债.xlsx", "K4"),
    ("B/B60-1 审计项目工时预算与控制表.xlsx", "B60-1"),
    ("M\\M10 其他权益工具.xlsx", "M10"),
    ("F/F3A 存货计价测试.xlsx", "F3A"),
    ("D/D2-6至D2-13  应收账款 -检查（Leap应对措施-检查）.xlsx", None),
    ("E/E1-1至E1-11 货币资金- 审定表明细表（Leap-常规程序）.xlsx", None),
    ("", None),
    (None, None),
])
def test_template_path_code(path, code):
    assert seed.template_path_code(path) == code


# ── 入口清单与项目名 ──────────────────────────────────────────────────────────


def test_entry_list_keeps_file_order_and_first_group():
    doc = {"groups": {"a": ["e1", "e2", " "], "b": ["e2", "e3"]}}
    assert seed.load_entry_list(doc) == [("a", "e1"), ("a", "e2"), ("b", "e3")]


def test_entry_list_rejects_empty():
    with pytest.raises(ValueError):
        seed.load_entry_list({"groups": {"a": []}})


def test_split_project_name():
    assert seed.split_project_name("【测试】底稿双向同步验收有限公司_2025") == ("【测试】底稿双向同步验收有限公司", 2025)
    with pytest.raises(ValueError):
        seed.split_project_name("重庆和平药房连锁有限责任公司_2025")  # 不是测试项目
    with pytest.raises(ValueError):
        seed.split_project_name("【测试】没有年度")


def test_company_code_passes_platform_validator():
    from app.services.uscc_validator import validate_uscc

    code = seed.company_code_with_check_digit(seed.COMPANY_CODE_BASE17)
    assert len(code) == 18 and code.startswith(seed.COMPANY_CODE_BASE17)
    assert validate_uscc(code) == (True, None)


# ── 计划（幂等） ─────────────────────────────────────────────────────────────


def _entries():
    return [_resolve("xlsx/gt-d2-inspection"), _resolve("xlsx/gt-g4-bond-investment-main"),
            _resolve("xlsx/gt-g4-bond-investment-ecl"), _resolve("xlsx/gt-k4-other-current-liabilities")]


def test_plan_on_empty_project_creates_union_once():
    plan = seed.build_generation_plan(
        _entries(), index_states={}, template_set_codes=["D2", "G4", "K4"], has_template=lambda c: True)
    assert plan.needed_codes == ["D2", "G4", "K4"]
    assert plan.to_create == ["D2", "G4", "K4"]
    assert plan.existing_codes == [] and plan.missing == {}


def test_plan_when_everything_exists_has_nothing_to_create():
    plan = seed.build_generation_plan(
        _entries(), index_states={"D2": False, "G4": False, "K4": False},
        template_set_codes=["D2", "G4", "K4"], has_template=lambda c: True)
    assert plan.nothing_to_create
    assert plan.existing_codes == ["D2", "G4", "K4"]
    assert plan.missing == {}


def test_plan_reports_uncreatable_codes_instead_of_creating_them():
    entries = _entries() + [_resolve("xlsx/only-manifest")]
    plan = seed.build_generation_plan(
        entries, index_states={"D2": True}, trimmed_codes=["G4"],
        template_set_codes=["D2", "G4", "K4"], has_template=lambda c: c != "K4")
    assert plan.to_create == []
    assert set(plan.missing) == {"D2", "G4", "K4", "Q9"}
    assert "回收站" in plan.missing["D2"]
    assert "裁剪" in plan.missing["G4"]
    assert "模板" in plan.missing["K4"]
    assert "模板集" in plan.missing["Q9"]


# ── 对照报告 ─────────────────────────────────────────────────────────────────


def test_entry_report_maps_shared_code_to_both_entries_and_lists_missing():
    entries = _entries()
    visible = {"G4": ["wp-g4"], "D2": ["wp-d2"]}
    report = seed.build_entry_report(entries, visible, {"K4": "模板目录里找不到"})
    by_id = {r["entry_id"]: r for r in report}
    assert by_id["xlsx/gt-g4-bond-investment-main"]["workpapers"] == [{"wp_code": "G4", "wp_id": "wp-g4"}]
    assert by_id["xlsx/gt-g4-bond-investment-ecl"]["workpapers"] == [{"wp_code": "G4", "wp_id": "wp-g4"}]
    assert by_id["xlsx/gt-d2-inspection"]["missing"] == []
    k4 = by_id["xlsx/gt-k4-other-current-liabilities"]
    assert k4["missing"] == ["K4"] and k4["missing_reasons"] == {"K4": "模板目录里找不到"}
    assert k4["wp_code_source"] == "contract_template_path"
