"""Wave 5 / Task 6 —— D4/D5/D7 render 四表库接入（宁缺勿造）+ Tier A 预设集成测试.

spec: .kiro/specs/d-cycle-four-table-extraction-formulas/
      (Requirements 1.1, 1.2, 2.3, 3.1, 3.4, 7.1, 7.2, 7.4 / Property 8, 9, 11)

三循环 KEY BOUNDARY（宁缺勿造 R3.4）：
  * D4 营业收入（6001/6051，收入类 occurrence）：D4-1 审定表主营/其他明细行**按产品/项目**，
    由 D4-2/D4-3 明细（序时账 6001 贷方按产品×月归集）SUMIF 派生。TB 6001/6051 只有科目
    总额、无产品维度 → render **不返回 adjudication_prefill**。Tier A = D4-1-adj-tb-6001 /
    D4-1-adj-tb-6051（TB('6001','本期发生额') / TB('6051','本期发生额')；损益类取发生额列，
    = audited_amount − opening_balance，73a1c358d 起与 H10 / I6 同口径，守卫见
    test_formula_push_tier_a.TestBannedColumnRewrite）。
  * D5 应收款项融资（1124/balance）：D5-1 审定表两固定分类行（应收票据/应收账款），由 D5-2
    按类别 SUMIF 派生。TB 1124 无类别拆分 → render **不返回 adjudication_prefill**。
    Tier A = D5-1-tb-amount（TB('1124','期末余额')）。
  * D7 合同负债（2205/balance，双区块同 D3）：D7-1 审定表按性质/账龄，由 D7-2 SUMIF 派生。
    TB 2205 无性质/账龄维度 → render **不返回 adjudication_prefill**。
    Tier A = D7-1-adj-aging-trial-balance-currentAudited（TB('2205','期末余额')）。
  * 因此三循环 render 输出在开关开/关时**逐字节等价**（Property 9 天然成立，零回归）。

全部 fake async session（不触发 conftest 真实 SQLite create_all）；直接调 render / router 协程。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import settings
from app.routers import wp_formula as router_mod
from tests.d_cycle_extraction._endpoint_doubles import AuthGateSessionMixin, admin_user, formula_row
from app.routers.wp_render_strategies import _d4_operating_revenue as d4
from app.routers.wp_render_strategies import _d5_receivables_financing as d5
from app.routers.wp_render_strategies import _d7_contract_liabilities as d7
from app.services.d_cycle_extraction import presets as presets_mod
from app.services.d_cycle_extraction.anchor_registry import is_known_anchor
from app.services.d_cycle_extraction.presets import (
    SOURCE_CUSTOM,
    SOURCE_PRESET,
    load_presets,
    resolve_effective,
    tier_b_provenance,
)
from app.services.wp_formula_eval_service import find_unsupported_formula_functions

# 各循环 render characterization 基线顶层键
_D4_BASELINE_KEYS = {"sections", "visible_groups", "project_context", "responses_snapshot"}
_D5_BASELINE_KEYS = {
    "sections",
    "adjudication_config",
    "detail_columns",
    "fv_columns",
    "project_context",
    "disclosure_visibility",
    "responses_snapshot",
}
_D7_BASELINE_KEYS = {
    "sections",
    "adjudication_config",
    "project_context",
    "disclosure_visibility",
    "responses_snapshot",
}

# 每循环 (module, baseline_keys, sheet_name, 分类行前缀集)
_CYCLES = {
    # Task 8：前端新模型键 `D4-1-rows`（initRows 首读）+ per-field `D4-1-{rowId}-{field}`；
    # 旧整行 JSON 键 `D4-1-adj-rows` 仅前端迁移路径命中。两键均纳入「宁缺勿造」防臆造守卫，
    # 但排除 TB↔审定核对标量 `D4-1-adj-tb-6001/6051`（Tier A 可编辑公式，非明细行未审数）。
    "D4": (d4, _D4_BASELINE_KEYS, "营业收入审定表D4-1", ("D4-1-rows", "D4-1-adj-rows")),
    "D5": (d5, _D5_BASELINE_KEYS, "应收款项融资审定表D5-1", ("D5-1-adj-notes-receivable-", "D5-1-adj-accounts-receivable-")),
    "D7": (d7, _D7_BASELINE_KEYS, "合同负债审定表D7-1", ("D7-1-adj-nature-", "D7-1-adj-aging-")),
}


def _run(coro):
    return asyncio.run(coro)


def _reset_presets_cache(monkeypatch):
    monkeypatch.setattr(presets_mod, "_cached_mtime", None, raising=False)


# ---------------------------------------------------------------------------
# Fake async DB —— 按 SQL 文本路由（checklist / projects / trial_balance / related_party）
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, rows=None, one=None):
        self._rows = rows or []
        self._one = one

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._one


class _FakeSession:
    def __init__(self, *, checklist_rows=None, project_row=None):
        self.checklist_rows = checklist_rows or []
        self.project_row = project_row

    async def execute(self, stmt, params=None):
        s = str(stmt).lower()
        if "checklist_responses" in s:
            return _FakeResult(rows=self.checklist_rows)
        if "from projects" in s or "projects where" in s:
            return _FakeResult(one=self.project_row)
        if "trial_balance" in s:
            # D5 fetchone().amount / D7 fetchone().amt —— 返回 0（无数据，不影响 prefill 决策）
            return _FakeResult(one=SimpleNamespace(amount=0, amt=0))
        if "related_party_registry" in s:
            return _FakeResult(rows=[])
        return _FakeResult()

    async def rollback(self):
        return None


def _checklist_row(item_id: str, conclusion: str = "", remark: str = ""):
    return SimpleNamespace(item_id=item_id, conclusion=conclusion, remark=remark)


def _ctx(db, sheet_name):
    return SimpleNamespace(
        db=db,
        wp_id=uuid4(),
        project_id=uuid4(),
        year=2025,
        business_category="general",
        classification=SimpleNamespace(sheet_name=sheet_name),
    )


def _session(*, checklist_rows=None):
    return _FakeSession(
        checklist_rows=checklist_rows or [],
        project_row=SimpleNamespace(
            client_name="测试客户",
            audit_year=2025,
            business_category="general",
            applicable_standards="listed",
        ),
    )


def _enable_flag(monkeypatch, mod):
    monkeypatch.setattr(mod.settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True)


def _disable_flag(monkeypatch, mod):
    monkeypatch.setattr(mod.settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", False)


# ---------------------------------------------------------------------------
# Property 9: 灰度零回归 + 宁缺勿造（开关开/关 render 逐字节等价，无 prefill）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("wp_code", ["D4", "D5", "D7"])
def test_flag_off_baseline_keys_no_prefill(monkeypatch, wp_code):
    """开关关闭（默认）→ 顶层键 == 基线，无 adjudication_prefill。"""
    mod, baseline, sheet_name, _ = _CYCLES[wp_code]
    _disable_flag(monkeypatch, mod)
    result = _run(mod.render(_ctx(_session(), sheet_name)))
    assert set(result.keys()) == baseline
    assert "adjudication_prefill" not in result


@pytest.mark.parametrize("wp_code", ["D5", "D7"])
def test_flag_on_still_no_prefill_ningquewuzao(monkeypatch, wp_code):
    """开关开启 → **仍不返回** adjudication_prefill（宁缺勿造 R3.4，分类/明细行 SUMIF 不可从 TB 拆分）。
    注：D4 已推翻「宁缺勿造」（2026-08 实证：9 项目存在业务板块级子科目 + 源模板 4 行空白可扩行），
    故 D4 不参与本断言。
    """
    mod, baseline, sheet_name, _ = _CYCLES[wp_code]
    _enable_flag(monkeypatch, mod)
    result = _run(mod.render(_ctx(_session(), sheet_name)))
    assert "adjudication_prefill" not in result
    # d-cycle-four-table-extraction-and-disclosure-completion R1 起，灰度开时
    # 额外输出两个 additive 溯源键；`adjudication_prefill` 仍恒不出现。
    assert set(result.keys()) == baseline | {"tb_source_codes", "parent_check"}


@pytest.mark.parametrize("wp_code", ["D5", "D7"])
def test_flag_on_off_byte_equivalent(monkeypatch, wp_code):
    """开关开/关 render 输出等价（剥离灰度开时新增的 additive 溯源键后）。

    🔴 **灰度关必须零回归**（硬断言在下方），这是本用例的立法目的。

    注：D4 已推翻「宁缺勿造」（2026-08），开关开时新增 tb_values/adjudication_prefill/
    segment_prefill + project_context.tb_source_codes → 不参与本断言。

    `project_context.tb_amount` **不在剥离清单**里：D5/D7 的取数在开关外执行
    （与改造前的无条件取数一致），故两侧必须相等 —— 这是「硬编码码换成报表规则映射」
    的零回归保护。
    """
    mod, _baseline, sheet_name, _ = _CYCLES[wp_code]
    checklist = [
        _checklist_row(f"{wp_code}-1-adj-note", remark="123456"),
        _checklist_row(f"{wp_code}-2-rows", remark='[{"itemName":"甲"}]'),
    ]
    _disable_flag(monkeypatch, mod)
    off = _run(mod.render(_ctx(_session(checklist_rows=list(checklist)), sheet_name)))
    _enable_flag(monkeypatch, mod)
    on = _run(mod.render(_ctx(_session(checklist_rows=list(checklist)), sheet_name)))

    # 灰度关：绝不出现新增键（零回归硬断言）
    assert "tb_source_codes" not in off
    assert "parent_check" not in off

    stripped = {
        k: v for k, v in on.items() if k not in {"tb_source_codes", "parent_check"}
    }
    assert off == stripped
    assert "adjudication_prefill" not in on


def test_d4_flag_on_outputs_four_table_keys(monkeypatch):
    """D4 开关开启 → 输出 tb_values / adjudication_prefill / segment_prefill + project_context.tb_source_codes。
    推翻依据：9 项目存在业务板块级子科目 + D4-1 源模板主营/其他各 4 行空白可扩行。
    （fake session 无 tb_balance 数据 → 叶子为空 → 各项返回空/None，但键必须存在）
    """
    mod = _CYCLES["D4"][0]
    sheet_name = _CYCLES["D4"][2]
    _enable_flag(monkeypatch, mod)
    result = _run(mod.render(_ctx(_session(), sheet_name)))
    # 新增三个顶层键
    assert "tb_values" in result
    assert "adjudication_prefill" in result
    assert "segment_prefill" in result
    # tb_source_codes 在 project_context 内（踩坑铁律）
    assert "tb_source_codes" in result["project_context"]
    # fake session 无叶子数据 → 空集合（宁缺勿造：无可映射叶子时返回空）
    assert result["adjudication_prefill"] == []
    assert result["segment_prefill"] == []


@pytest.mark.parametrize("wp_code", ["D4", "D5", "D7"])
def test_no_fabricated_classification_rows(monkeypatch, wp_code):
    """render 不新增任何审定表分类/明细行未审键到 responses_snapshot（宁缺勿造）。"""
    mod, _baseline, sheet_name, prefixes = _CYCLES[wp_code]
    _enable_flag(monkeypatch, mod)
    result = _run(mod.render(_ctx(_session(), sheet_name)))
    snapshot = result["responses_snapshot"]
    fabricated = [k for k in snapshot if any(k.startswith(p) for p in prefixes)]
    assert fabricated == [], f"{wp_code} 宁缺勿造：不得臆造审定表分类/明细行未审数"


# ---------------------------------------------------------------------------
# D4：两 Tier A 标量（6001 主营 / 6051 其他，损益类取「本期发生额」列）
# ---------------------------------------------------------------------------


def test_d4_presets_two_scalars_pass_gates(monkeypatch):
    """D4 预设 = 2 条（6001/6051），均通过锚点合法性 + 受支持函数双门。"""
    _reset_presets_cache(monkeypatch)
    presets = load_presets("D4")
    assert len(presets) == 2, "Task 6.1：D4 应有 2 条 Tier A 预设（6001 主营 + 6051 其他）"
    by_anchor = {p["anchor"]: p for p in presets}
    assert by_anchor["D4-1-adj-tb-6001"]["expression"] == "TB('6001','本期发生额')"
    assert by_anchor["D4-1-adj-tb-6051"]["expression"] == "TB('6051','本期发生额')"
    for p in presets:
        assert is_known_anchor("D4", p["anchor"]) is True
        assert find_unsupported_formula_functions(p["expression"]) == []


def test_d4_resolve_effective_returns_two_presets(monkeypatch):
    """无用户覆盖 → resolve_effective("D4") 返回 2 条预设，source=preset。"""
    _reset_presets_cache(monkeypatch)
    db = _FormulaFakeSession(wp=_wp(), wp_code="D4", user_formulas=[])
    result = _run(resolve_effective(db, uuid4(), "D4", uuid4()))
    assert len(result) == 2
    for b in result:
        assert b["source"] == SOURCE_PRESET
        assert b["tier"] == "A"
        assert b["sheet_name"] == "D4-1"


def test_d4_get_endpoint_surfaces_both_tier_a(monkeypatch):
    """flag ON + wp_code=D4：GET /formulas 的 extraction.tierA 含两个 6001/6051 标量。"""
    _reset_presets_cache(monkeypatch)
    monkeypatch.setattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True)
    wp = _wp()
    db = _FormulaFakeSession(wp=wp, wp_code="D4", user_formulas=[])
    resp = _run(router_mod.list_formulas(wp.id, project_id=None, sheet_uid=None, db=db, user=_user()))
    ext = resp["extraction"]
    assert ext["wp_code"] == "D4"
    assert ext["enabled"] is True
    tier_a = {b["anchor"]: b for b in ext["tierA"]}
    assert "D4-1-adj-tb-6001" in tier_a
    assert "D4-1-adj-tb-6051" in tier_a
    assert tier_a["D4-1-adj-tb-6001"]["value"] is None  # R5.6：GET 不逐条重求值


# ---------------------------------------------------------------------------
# D5 / D7：单 Tier A 标量
# ---------------------------------------------------------------------------


#: D5 / D7 的 Tier A 预设：期末 + 期初两条 TB 标量（各科目总额，分类仍由明细 SUMIF，宁缺勿造）
#: D5：原判定（2026-08-01，Requirement 4）标准科目表无 1124 ⇒ 预设恒 0、已移除；2026-12 标准科目表收入
#: 1124（CAS 码、BS-007 同码），没有该科目的项目由四态 found=False 表达（不靠删预设表达），
#: 预设恢复（spec d5-d6-d7-formula-hub-linkage §9 G4）。D7 补期初（§9 G1）。
_SCALAR_PRESETS = [
    ("D5", "D5-1-tb-amount", "TB('1124','期末余额')", "D5-1"),
    ("D5", "D5-1-adj-trial-balance-priorUnadjusted", "TB('1124','年初余额')", "D5-1"),
    ("D7", "D7-1-adj-aging-trial-balance-currentAudited", "TB('2205','期末余额')", "D7-1"),
    ("D7", "D7-1-adj-aging-trial-balance-priorAudited", "TB('2205','年初余额')", "D7-1"),
]


def test_d5_d7_presets_are_exactly_period_scalars(monkeypatch):
    """D5 / D7 只有期末 / 期初两条 TB 标量预设（多一条 = 有人往预设里塞了分类拆分）。"""
    _reset_presets_cache(monkeypatch)
    for wp_code in ("D5", "D7"):
        got = {(p["anchor"], p["expression"]) for p in load_presets(wp_code)}
        assert got == {(a, e) for w, a, e, _s in _SCALAR_PRESETS if w == wp_code}, wp_code


@pytest.mark.parametrize("wp_code,anchor,expression,sheet", _SCALAR_PRESETS)
def test_single_scalar_preset_passes_gates(monkeypatch, wp_code, anchor, expression, sheet):
    """每条预设 = TB 标量，通过锚点合法性 + 受支持函数双门。"""
    _reset_presets_cache(monkeypatch)
    presets = {p["anchor"]: p for p in load_presets(wp_code)}
    assert anchor in presets, f"{wp_code} 缺 Tier A 预设 {anchor}"
    entry = presets[anchor]
    assert entry["anchor"] == anchor
    assert entry["expression"] == expression
    assert entry["sheet_name"] == sheet
    assert is_known_anchor(wp_code, anchor) is True
    assert find_unsupported_formula_functions(expression) == []


@pytest.mark.parametrize("wp_code,anchor,expression,_sheet", _SCALAR_PRESETS)
def test_single_scalar_resolve_effective(monkeypatch, wp_code, anchor, expression, _sheet):
    """无用户覆盖 → resolve_effective 返回该预设 source=preset；用户同锚点覆盖 → custom（另一条仍是预设）。"""
    _reset_presets_cache(monkeypatch)
    db = _FormulaFakeSession(wp=_wp(), wp_code=wp_code, user_formulas=[])
    result = {r["anchor"]: r for r in _run(resolve_effective(db, uuid4(), wp_code, uuid4()))}
    assert len(result) == 2
    assert result[anchor]["expression"] == expression
    assert result[anchor]["source"] == SOURCE_PRESET

    # 用户覆盖
    _reset_presets_cache(monkeypatch)
    wp = _wp()
    user = _wp_formula(anchor, expression="TB('9999','期初余额')", wp=wp)
    db2 = _FormulaFakeSession(wp=wp, wp_code=wp_code, user_formulas=[user])
    result2 = {r["anchor"]: r for r in _run(resolve_effective(db2, wp.id, wp_code, wp.project_id))}
    assert len(result2) == 2
    assert result2[anchor]["source"] == SOURCE_CUSTOM
    assert result2[anchor]["expression"] == "TB('9999','期初余额')"
    assert {r["source"] for a, r in result2.items() if a != anchor} == {SOURCE_PRESET}


# ---------------------------------------------------------------------------
# Tier B 只读溯源（诚实登记 X-2 归集 + X-1 分类不填声明）+ GET 端点透出
# ---------------------------------------------------------------------------


# 🔴 2026-08-01：D5 从 2 条增至 3 条 —— 新增一条「D5-1-tb-amount 预设已移除」的诚实化
# 说明（Requirement 4，1124 是不存在的科目码，同 D1 假差异缺陷同期修正）。D4/D7 不变。
_EXPECTED_TIER_B_COUNT = {"D4": 2, "D5": 3, "D7": 2}


@pytest.mark.parametrize("wp_code", ["D4", "D5", "D7"])
def test_tier_b_provenance_honest(wp_code):
    """tier_b_provenance 登记 明细归集来源 + 审定表分类不填声明，全部只读。"""
    entries = tier_b_provenance(wp_code)
    assert len(entries) == _EXPECTED_TIER_B_COUNT[wp_code]
    for e in entries:
        assert e["editable"] is False
        assert e["source"] == "prefill"
        assert e["tier"] == "B"
        assert e["value"] is None
    anchors = {e["anchor"] for e in entries}
    # 明细归集条目（X-2 明细表）
    assert any("-2-rows" in a or "-2-" in a for a in anchors)
    # 审定表分类不填声明条目（X-1 审定表）—— 按 sheet_name 识别，不依赖 anchor 字面。
    # Task 8：D4-1 锚点已由旧键 `D4-1-adj-rows` 对齐前端新键 `D4-1-rows`（不再含 "adj"）。
    adj_sheets = {e["sheet_name"] for e in entries if e["sheet_name"].endswith("-1")}
    assert adj_sheets, f"{wp_code} 应有 X-1 审定表宁缺勿造声明条目"


@pytest.mark.parametrize("wp_code", ["D4", "D5", "D7"])
def test_get_endpoint_surfaces_tier_b(monkeypatch, wp_code):
    """flag ON：extraction.tierB 含明细归集溯源（只读）。"""
    _reset_presets_cache(monkeypatch)
    monkeypatch.setattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True)
    wp = _wp()
    db = _FormulaFakeSession(wp=wp, wp_code=wp_code, user_formulas=[])
    resp = _run(router_mod.list_formulas(wp.id, project_id=None, sheet_uid=None, db=db, user=_user()))
    tier_b = resp["extraction"]["tierB"]
    assert len(tier_b) == _EXPECTED_TIER_B_COUNT[wp_code]
    for e in tier_b:
        assert e["editable"] is False
        assert e["tier"] == "B"


@pytest.mark.parametrize("wp_code", ["D4", "D5", "D7"])
def test_flag_off_no_extraction(monkeypatch, wp_code):
    """flag OFF → 无 extraction（零回归 / R7.1）。"""
    _reset_presets_cache(monkeypatch)
    monkeypatch.setattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", False)
    wp = _wp()
    db = _FormulaFakeSession(wp=wp, wp_code=wp_code, user_formulas=[])
    resp = _run(router_mod.list_formulas(wp.id, project_id=None, sheet_uid=None, db=db, user=_user()))
    assert "extraction" not in resp


# ---------------------------------------------------------------------------
# Formula-endpoint fake session（复用 test_d3 同款）
# ---------------------------------------------------------------------------


class _FormulaFakeResult:
    def __init__(self, *, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._scalar

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self._rows))


class _FormulaFakeSession(AuthGateSessionMixin):
    def __init__(self, *, wp, wp_code, user_formulas=None):
        self.wp = wp
        self.wp_code = wp_code
        self.user_formulas = user_formulas or []

    async def execute(self, stmt, params=None):
        s = str(stmt).lower()
        if "from wp_index" in s:
            return _FormulaFakeResult(scalar=self.wp_code)
        if "from wp_formula" in s:
            return _FormulaFakeResult(rows=self.user_formulas)
        if "from working_paper" in s:
            if "is_deleted" in s:
                return _FormulaFakeResult(scalar=self.wp)
            return _FormulaFakeResult(scalar=self.wp.project_id)
        return _FormulaFakeResult()

    async def rollback(self):
        return None


def _wp():
    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        wp_index_id=uuid4(),
        is_deleted=False,
        parsed_data={},
    )


def _wp_formula(target_cell, *, expression, sheet_name="D5-1", wp=None):
    return formula_row(
        id=uuid4(),
        project_id=(wp.project_id if wp else uuid4()),
        wp_id=(wp.id if wp else uuid4()),
        sheet_name=sheet_name,
        target_cell=target_cell,
        expression=expression,
        category=None,
        description="用户覆盖",
        formula_type="auto_calc",
        refs=None,
        issue_description=None,
        hint_text=None,
        last_computed_at=None,
        created_by=None,
        created_at=None,
        updated_at=None,
    )


def _user():
    """管理员身份：端点内项目鉴权门照常执行（管理员分支），见 _auth_gate_double。"""
    return admin_user()


# ---------------------------------------------------------------------------
# Task 8：后端 seed 键对齐（消除前后端不一致）
#   d_cycle_extraction/presets.py D4-1 provenance 锚点 `D4-1-adj-rows` → 前端新键
#   `D4-1-rows`（rowsItemId(D4_ADJ_ROWS_SPEC)，initRows 首读）。旧键仅前端迁移路径命中。
#   `D4-1-adj-tb-6001/6051` Tier A 公式（TB↔审定核对标量）保持不动。
#   _Requirements: 2.1, 3.3
# ---------------------------------------------------------------------------


def test_task8_d4_1_provenance_anchor_aligned_to_new_key():
    """D4-1 Tier B 溯源锚点 = 前端新模型键 `D4-1-rows`；旧键 `D4-1-adj-rows` 不再作后端主键。"""
    entries = tier_b_provenance("D4")
    d4_1 = [e for e in entries if e["sheet_name"] == "D4-1"]
    assert len(d4_1) == 1, "D4-1 应有且仅一条审定表宁缺勿造声明"
    anchor = d4_1[0]["anchor"]
    # 判据①：锚点落新键（前端 initRows 首读的 rowsItemId = `D4-1-rows`）
    assert anchor == "D4-1-rows", f"D4-1 provenance 锚点应对齐前端新键 D4-1-rows，实为 {anchor}"
    # 判据②：旧整行 JSON 键不再作后端主锚点（仅迁移路径命中，描述中可提及但非 anchor 值）
    assert anchor != "D4-1-adj-rows"


def test_task8_provenance_anchor_never_uses_old_write_key():
    """遍历全 D 循环 provenance：任何 anchor 值本身都不得是旧写键 `D4-1-adj-rows`。"""
    for wp_code in ["D1", "D2", "D3", "D4", "D5", "D7"]:
        for e in tier_b_provenance(wp_code):
            assert e["anchor"] != "D4-1-adj-rows", (
                f"{wp_code} 仍以旧写键 D4-1-adj-rows 作 anchor（Task 8 应对齐 D4-1-rows）"
            )


def test_task8_tier_a_tb_scalars_preserved():
    """D4-1-adj-tb-6001/6051 Tier A 公式保持不动（TB↔审定核对标量，非明细行未审数）。

    口径随 73a1c358d 改为损益类「本期发生额」：试算表取数里「审定数」等同期末余额，
    损益类期初非零时会把期初算进本期。本用例原断言旧口径、自那次起一直红，现按现行预设
    更新（spec formula-fetch-and-wp-generation-defect-closure R7.2）。
    """
    presets = load_presets("D4")
    assert len(presets) == 2, "D4 应有 2 条 Tier A 预设（6001 主营 + 6051 其他）"
    by_anchor = {p["anchor"]: p for p in presets}
    assert by_anchor["D4-1-adj-tb-6001"]["expression"] == "TB('6001','本期发生额')"
    assert by_anchor["D4-1-adj-tb-6051"]["expression"] == "TB('6051','本期发生额')"


def test_task8_tb_scalars_not_flagged_by_no_fabrication_guard():
    """新旧锚点前缀均不误伤 Tier A 核对标量键（防守卫把 6001/6051 当臆造明细行）。"""
    prefixes = ("D4-1-rows", "D4-1-adj-rows")
    for scalar_key in ("D4-1-adj-tb-6001", "D4-1-adj-tb-6051"):
        assert not any(scalar_key.startswith(p) for p in prefixes), (
            f"{scalar_key} 不应被明细行防臆造守卫前缀命中"
        )


def test_task8_new_key_matches_frontend_rows_item_id_convention():
    """后端锚点 `D4-1-rows` 与前端 rowsItemId 约定 `{prefix}-rows`（prefix=D4-1）一致。"""
    # 前端 D4_ADJ_PREFIX = 'D4-1'，rowsItemId(spec) = f"{spec.prefix}-rows" = 'D4-1-rows'
    expected = f"{'D4-1'}-rows"
    entries = tier_b_provenance("D4")
    d4_1_anchor = next(e["anchor"] for e in entries if e["sheet_name"] == "D4-1")
    assert d4_1_anchor == expected
