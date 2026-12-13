"""性质测试：展开插件契约（spec formula-center-generalization-and-coverage 任务 4.3，Property 4）。

Feature: formula-center-generalization-and-coverage, Property 4: 展开插件契约

两组性质：

* **通用实例服务**（:mod:`formula_instance` 的 ``_plan`` / ``build_entries``）：随机科目代号、随机登记的插件子集、
  随机共用页签声明与元数据（含 ``expand`` 未登记、插件按事实抛错、插件恒抛错的条目）。断言：每条 id 符合
  ``{科目}:{表}:{元数据 id}[:{实例键}]`` 且两两不同；未登记或抛错的条目在每张表上恰为一条 ``degraded: true`` 的
  原样条目、各记一条 warning；其余条目与「去掉这些元数据后单独组装」的输出逐条相同（不受影响）。
* **D1 门面插件**（``NOTE_TYPE_PLUGIN`` / ``AGING_PLUGIN``）：真实 ``d1.json`` 子集 × 随机种类 / 同名种类 / 未识别 /
  账龄段事实。断言：id 同上且两两不同；票据种类实例键 = 本表种类 slug + 「未识别种类」；账龄段实例键 = 生效段 key，
  无生效段 ⇒ 每张表一条 degraded；插件输出只依赖元数据、表与 ``facts``（换底稿 id / 可见表 / 值 / 勾稽不变）。

参考判定在本文件内独立写成（可见表过滤、共用归并、期望 id 集合），不调用被测模块的 ``_canonical_sheets`` /
``stable_id`` / ``_expand_one``。末尾的变异用例在进程内改源码文本、exec 成新模块再跑同一判定，证明判定非恒绿。

**Validates: Requirements 2.3, 2.4**
"""
from __future__ import annotations

import dataclasses
import logging
import re
import sys
import types
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_formula_instance as d1
from app.services.formula_hub import formula_instance as fi
from app.services.formula_hub import formula_subjects
from app.services.formula_hub.formula_instance import Instance, Snapshot
from app.services.formula_hub.formula_subjects import SUBJECTS, SubjectSpec

PBT = settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
WP = "11111111-2222-3333-4444-555555555555"
OTHER_WP = "99999999-8888-7777-6666-555555555555"
UNCLASSIFIED = "unclassified"  # 与被测常量独立写一份，下方单测断言两者一致


def _identity(target: str) -> list[str]:
    return [target]


# ── 测试插件（输出只依赖 facts） ──────────────────────────────────────────────────


@dataclass(frozen=True)
class _FactsPlugin:
    name: str
    #: facts 里该键为真 ⇒ 抛错
    fail_flag: str | None = None
    #: 恒抛错
    always_fail: bool = False

    def instances(self, meta: Mapping[str, Any], sheet: str, snap: Snapshot) -> list[Instance]:
        if self.always_fail:
            raise RuntimeError("插件故障")
        if self.fail_flag and snap.facts.get(self.fail_flag):
            raise ValueError("事实不全")
        return [Instance(k, f"后缀{k}") for k in snap.facts.get(self.name, ())]


PLUGIN_ALPHA = _FactsPlugin("alpha")
PLUGIN_BETA = _FactsPlugin("beta", fail_flag="beta_fail")
PLUGIN_BOOM = _FactsPlugin("boom", always_fail=True)
PLUGIN_ATTRS = {"alpha": "PLUGIN_ALPHA", "beta": "PLUGIN_BETA", "boom": "PLUGIN_BOOM"}
#: 共用页签声明（「附注乙」并到「附注甲」）
SHARED = {"附注乙": "附注甲"}

CODES = ("ZX", "Q7", "AB")
EXPANDS = (None, "alpha", "beta", "boom", "ghost")  # ghost 永不登记
KEYS = ("k1", "k2", "bank", "c-x9", "seg-0")


@pytest.fixture(autouse=True)
def _clear_resolve_cache():
    """本文件登记的插件路径经 ``resolve`` 缓存；变异模块换名登记，前后都清。"""
    formula_subjects.resolve.cache_clear()
    yield
    formula_subjects.resolve.cache_clear()


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


# ── 通用实例服务：场景与参考判定 ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Scenario:
    code: str
    registered: tuple[str, ...]
    shared: bool
    metas: tuple[dict[str, Any], ...]
    present: frozenset[str]
    facts: Mapping[str, Any]


def _spec(sc: Scenario, module: str = __name__) -> SubjectSpec:
    return SubjectSpec(
        code=sc.code, sheet_resolver="", shared_sheets=f"{module}:SHARED" if sc.shared else "",
        expand_plugins=tuple(f"{module}:{PLUGIN_ATTRS[n]}" for n in sc.registered),
    )


def _snap(sc: Scenario) -> Snapshot:
    return Snapshot(subject=sc.code, wp_id=WP, sheets=sc.present, facts=sc.facts)


@st.composite
def scenarios(draw) -> Scenario:
    code = draw(st.sampled_from(CODES))
    pool = [f"{code}-1", f"{code}-2", f"{code}-10", "附注甲", "附注乙"]
    metas = []
    for i in range(draw(st.integers(1, 6))):
        meta = {"id": f"{code.lower()}-m{i}", "name": f"公式{i}", "formula": f"A{i}+B{i}", "category": "核对",
                "source": f"来源{i}", "owner": "", "order": draw(st.one_of(st.none(), st.integers(0, 3))),
                "sheets": draw(st.lists(st.sampled_from(pool), min_size=1, max_size=4, unique=True))}
        expand = draw(st.sampled_from(EXPANDS))
        if expand:
            meta["expand"] = expand
        metas.append(meta)
    keys = st.lists(st.sampled_from(KEYS), unique=True, max_size=4)
    return Scenario(
        code=code, registered=tuple(draw(st.lists(st.sampled_from(tuple(PLUGIN_ATTRS)), unique=True))),
        shared=draw(st.booleans()), metas=tuple(metas),
        present=frozenset(draw(st.lists(st.sampled_from(pool), unique=True))),
        facts={"alpha": tuple(draw(keys)), "beta": tuple(draw(keys)), "beta_fail": draw(st.booleans())},
    )


def _ref_sheets(sheets: Iterable[str], present: frozenset[str], shared: Mapping[str, str]) -> list[str]:
    out: list[str] = []
    for s in sheets:
        if s in present and shared.get(s, s) not in out:
            out.append(shared.get(s, s))
    return out


def _fails(sc: Scenario, expand: str | None) -> bool:
    if not expand:
        return False
    return expand not in sc.registered or expand == "boom" or (expand == "beta" and bool(sc.facts["beta_fail"]))


def _expected(sc: Scenario) -> Counter:
    """期望 ``(id, degraded, 实例键)`` 多重集。"""
    shared = SHARED if sc.shared else {}
    out: Counter = Counter()
    for meta in sc.metas:
        expand = meta.get("expand")
        for sheet in _ref_sheets(meta["sheets"], sc.present, shared):
            base = f"{sc.code}:{sheet}:{meta['id']}"
            if not expand:
                out[(base, False, None)] += 1
            elif _fails(sc, expand):
                out[(base, True, None)] += 1
            else:
                for k in sc.facts[expand]:
                    out[(f"{base}:{k}", False, k)] += 1
    return out


def check_generic(mod: types.ModuleType, sc: Scenario, *, plugin_module: str = __name__) -> None:
    spec = _spec(sc, plugin_module)
    cap = _Capture()
    mod.logger.addHandler(cap)
    try:
        entries = mod.build_entries(spec, list(sc.metas), _snap(sc), sheet_codes_of=_identity)
    finally:
        mod.logger.removeHandler(cap)
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)), f"id 重复: {[i for i, n in Counter(ids).items() if n > 1]}"
    metas = {m["id"]: m for m in sc.metas}
    shape = re.compile(rf"^{re.escape(sc.code)}:([^:]+):([^:]+)(?::([^:]+))?$")
    for e in entries:
        hit = shape.match(e["id"])
        assert hit, f"id 形状不符: {e['id']}"
        sheet, meta_id, key = hit.groups()
        assert meta_id in metas and sheet in metas[meta_id]["sheets"] + list(SHARED.values()), e["id"]
        assert key == e.get("instance_key"), e
    got = Counter((e["id"], bool(e.get("degraded")), e.get("instance_key")) for e in entries)
    assert got == _expected(sc)
    degraded = [e for e in entries if e.get("degraded")]
    for e in degraded:  # 原样条目：元数据名、说明，不带实例键与值
        meta = metas[e["id"].split(":")[2]]
        assert e["row_name"] == meta["name"] and e["formula_description"] == meta["source"], e
        assert not {"instance_key", "current_value", "current_values", "value_summary", "check_status"} & set(e)
    assert len(cap.records) == len(degraded), [r.getMessage() for r in cap.records]
    # 不受影响：去掉回退元数据后单独组装，其余条目逐条相同（含顺序）
    kept = [m for m in sc.metas if not _fails(sc, m.get("expand"))]
    alone = mod.build_entries(spec, kept, _snap(sc), sheet_codes_of=_identity)
    assert [e for e in entries if not e.get("degraded")] == alone


@PBT
@given(scenarios())
def test_generic_expand_contract(sc: Scenario) -> None:
    """Feature: formula-center-generalization-and-coverage, Property 4: 展开插件契约（通用实例服务）"""
    check_generic(fi, sc)


# ── D1 门面插件 ───────────────────────────────────────────────────────────────────

SLUGS = ("bank", "commercial", "c-a1", "c-b2", "c-x")
LABELS = ("银行承兑汇票", "商业承兑汇票", "信用证", "财务公司承兑汇票")
SEGMENTS = (("y0_1", "1年以内"), ("y1_2", "1-2年"), ("y2_3", "2-3年"), ("y3_up", "3年以上"))


def _d1_meta() -> list[dict[str, Any]]:
    return d1.load_meta()


@dataclass(frozen=True)
class D1Scenario:
    metas: tuple[dict[str, Any], ...]
    present: frozenset[str]
    facts: Mapping[str, Any]
    checks: Mapping[str, Any] | None


@st.composite
def d1_scenarios(draw) -> D1Scenario:
    meta = _d1_meta()
    forced = [next(i for i, m in enumerate(meta) if m.get("expand") == e) for e in (d1.EXPAND_NOTE_TYPE, d1.EXPAND_AGING)]
    picked = sorted(set(forced) | set(draw(st.lists(st.integers(0, len(meta) - 1), max_size=20))))
    pool = sorted({s for m in meta for s in m.get("sheets") or ()})
    slugs = draw(st.lists(st.sampled_from(SLUGS), unique=True, max_size=5))
    kinds = d1._disambiguate(d1.NoteKind(s, draw(st.sampled_from(LABELS))) for s in slugs)
    d14 = tuple(k for k in kinds if draw(st.booleans()))
    segs = tuple(draw(st.lists(st.sampled_from(SEGMENTS), unique=True)))
    n2, n4 = draw(st.integers(0, 3)), draw(st.integers(0, 3))
    return D1Scenario(
        metas=tuple(meta[i] for i in picked),
        present=frozenset(draw(st.lists(st.sampled_from(pool), min_size=1, unique=True))),
        facts={"note_kinds": kinds, "d14_note_kinds": d14, "aging_segments": segs,
               "unclassified": {"D1-2": (n2, tuple(f"行{i}" for i in range(n2))),
                                "D1-4": (n4, tuple(f"小计{i}" for i in range(n4)))}},
        checks=draw(st.one_of(st.none(), st.just({}))),
    )


def _d1_spec(plugin_module: str) -> SubjectSpec:
    return dataclasses.replace(SUBJECTS["D1"], expand_plugins=(
        f"{plugin_module}:NOTE_TYPE_PLUGIN", f"{plugin_module}:AGING_PLUGIN"))


def _d1_expected(sc: D1Scenario) -> Counter:
    shared = formula_subjects.resolve(SUBJECTS["D1"].shared_sheets)
    segs = sc.facts["aging_segments"]
    out: Counter = Counter()
    for meta in sc.metas:
        expand = meta.get("expand")
        for sheet in _ref_sheets(meta.get("sheets") or (), sc.present, shared):
            base = f"D1:{sheet}:{meta['id']}"
            if not expand:
                out[(base, False, None)] += 1
            elif expand == d1.EXPAND_NOTE_TYPE:
                kinds = sc.facts["d14_note_kinds"] if sheet == "D1-4" else sc.facts["note_kinds"]
                for key in (*(k.slug for k in kinds), UNCLASSIFIED):
                    out[(f"{base}:{key}", False, key)] += 1
            elif expand == d1.EXPAND_AGING and segs:
                for key, _label in segs:
                    out[(f"{base}:{key}", False, key)] += 1
            else:
                out[(base, True, None)] += 1
    return out


def check_d1(mod: types.ModuleType, sc: D1Scenario, plugin_module: str) -> None:
    snap = Snapshot(subject="D1", wp_id=WP, sheets=sc.present, facts=sc.facts, checks=sc.checks)
    entries = mod.build_entries(_d1_spec(plugin_module), list(sc.metas), snap, sheet_codes_of=_identity)
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)), f"id 重复: {[i for i, n in Counter(ids).items() if n > 1]}"
    for e in entries:
        assert re.fullmatch(r"D1:[^:]+:[^:]+(?::[^:]+)?", e["id"]), e["id"]
    got = Counter((e["id"], bool(e.get("degraded")), e.get("instance_key")) for e in entries)
    assert got == _d1_expected(sc)
    # 插件输出只依赖元数据、表与 facts：换底稿 id / 可见表 / 值 / 勾稽，输出不变（抛错也同样抛）
    other = Snapshot(subject="D1", wp_id=OTHER_WP, sheets=frozenset({"D1-1"}), facts=sc.facts,
                     values={f"wp:{OTHER_WP}:D1-x:r:f": 1}, checks={} if sc.checks is None else None,
                     checks_at="2026-12-13T00:00:00")
    plugins = sys.modules[plugin_module]
    for plugin in (plugins.NOTE_TYPE_PLUGIN, plugins.AGING_PLUGIN):
        for meta in sc.metas:
            if meta.get("expand") != plugin.name:
                continue
            for sheet in meta.get("sheets") or ():
                outs = []
                for s in (snap, other):
                    try:
                        outs.append(plugin.instances(meta, sheet, s))
                    except Exception as exc:  # noqa: BLE001 — 抛错本身也是输出
                        outs.append(type(exc))
                assert outs[0] == outs[1], (plugin.name, meta["id"], sheet)


@PBT
@given(d1_scenarios())
def test_d1_plugins_expand_contract(sc: D1Scenario) -> None:
    """Feature: formula-center-generalization-and-coverage, Property 4: 展开插件契约（D1 门面插件）"""
    check_d1(fi, sc, d1.__name__)
    # 门面 build_entries 走登记的插件，与通用入口同一结果
    snap = d1.InstanceSnapshot(wp_id=WP, sheets=sc.present, note_kinds=sc.facts["note_kinds"],
                               d14_note_kinds=sc.facts["d14_note_kinds"], unclassified=sc.facts["unclassified"],
                               aging_segments=sc.facts["aging_segments"], checks=sc.checks)
    assert d1.build_entries(list(sc.metas), snap, sheet_codes_of=_identity) == fi.build_entries(
        _d1_spec(d1.__name__), list(sc.metas), snap, sheet_codes_of=_identity)


def test_d1_plugin_registration_matches_meta() -> None:
    """D1 元数据里出现的每个 ``expand`` 都有登记插件，插件名与常量一致；本文件的未识别键与被测常量一致。"""
    plugins = {formula_subjects.resolve(p).name for p in SUBJECTS["D1"].expand_plugins}
    assert plugins == {d1.EXPAND_NOTE_TYPE, d1.EXPAND_AGING}
    assert {m["expand"] for m in _d1_meta() if m.get("expand")} <= plugins
    assert d1.NOTE_TYPE_PLUGIN.name == d1.EXPAND_NOTE_TYPE and d1.AGING_PLUGIN.name == d1.EXPAND_AGING
    assert UNCLASSIFIED == d1.UNCLASSIFIED_KEY


# ── 固定场景与进程内变异（不写磁盘） ───────────────────────────────────────────────

FIXED = Scenario(
    code="ZX", registered=("alpha", "beta", "boom"), shared=True,
    metas=(
        {"id": "zx-plain", "name": "合计", "formula": "A+B", "category": "核对", "source": "来源甲", "owner": "",
         "sheets": ["ZX-1", "附注乙"]},
        {"id": "zx-alpha", "name": "分项", "formula": "C", "category": "核对", "source": "来源乙", "owner": "",
         "sheets": ["ZX-2", "ZX-10"], "expand": "alpha"},
        {"id": "zx-beta", "name": "缺事实", "formula": "D", "category": "核对", "source": "来源丙", "owner": "",
         "sheets": ["ZX-1"], "expand": "beta"},
        {"id": "zx-boom", "name": "故障", "formula": "E", "category": "核对", "source": "来源丁", "owner": "",
         "sheets": ["ZX-2"], "expand": "boom"},
        {"id": "zx-ghost", "name": "未登记", "formula": "F", "category": "核对", "source": "来源戊", "owner": "",
         "sheets": ["附注甲", "ZX-1"], "expand": "ghost"},
    ),
    present=frozenset({"ZX-1", "ZX-2", "ZX-10", "附注甲", "附注乙"}),
    facts={"alpha": ("k1", "k2"), "beta": ("bank",), "beta_fail": True},
)


def _fixed_d1() -> D1Scenario:
    meta = _d1_meta()
    kinds = d1._disambiguate((d1.NoteKind("bank", "银行承兑汇票"), d1.NoteKind("c-a1", "信用证"),
                              d1.NoteKind("c-b2", "信用证")))
    return D1Scenario(
        metas=tuple(meta), present=frozenset(s for m in meta for s in m.get("sheets") or ()),
        facts={"note_kinds": kinds, "d14_note_kinds": kinds[:1], "aging_segments": (),
               "unclassified": {"D1-2": (1, ("行1",)), "D1-4": (0, ())}},
        checks=None,
    )


def test_fixed_scenarios_pass_on_real_modules() -> None:
    check_generic(fi, FIXED)
    check_d1(fi, _fixed_d1(), d1.__name__)


def _mutant(module: types.ModuleType, old: str, new: str, name: str) -> types.ModuleType:
    src = Path(module.__file__).read_text("utf-8")
    assert src.count(old) == 1, f"变异靶点须恰好一处: {old!r}"
    mod = types.ModuleType(name)
    mod.__file__ = module.__file__
    sys.modules[name] = mod
    exec(compile(src.replace(old, new), f"<{name}>", "exec"), mod.__dict__)  # noqa: S102 — 进程内变异
    return mod


_DEGRADED = '[({**_entry(spec.code, meta, sheet, sheet_codes_of), "degraded": True}, None)]'
GENERIC_MUTANTS = {
    "回退条目不带 degraded": (_DEGRADED, "[(_entry(spec.code, meta, sheet, sheet_codes_of), None)]"),
    "稳定 id 丢实例键": ('return f"{base}:{instance_key}" if instance_key else base', "return base"),
    "未登记 expand 当作不展开": ('raise ValueError(f"未知的展开方式 expand={expand!r}")',
                          "return [(_entry(code, meta, sheet, sheet_codes_of), None)]"),
    "回退不记 warning": ('logger.warning("%s 公式实例展开失败', '(lambda *a: None)("%s 公式实例展开失败'),
    "回退波及其他条目": ('logger.warning("%s 公式实例展开失败', 'planned.clear(); logger.warning("%s 公式实例展开失败'),
}
PLUGIN_MUTANTS = {
    "账龄无生效段不抛错": ('raise ValueError("项目账龄配置没有生效段")', "return []"),
    "种类实例键改用名称": ("out = [Instance(k.slug, k.label,", "out = [Instance(k.label, k.label,"),
    "插件输出依赖勾稽": ("        facts = snap.facts\n", "        facts = snap.facts if snap.checks is None else {}\n"),
}


@pytest.mark.parametrize("label", list(GENERIC_MUTANTS))
def test_generic_mutants_are_caught(label: str) -> None:
    name = f"_p4_mut_fi_{abs(hash(label))}"
    try:
        mod = _mutant(fi, *GENERIC_MUTANTS[label], name)
        with pytest.raises(AssertionError):
            check_generic(mod, FIXED)
    finally:
        sys.modules.pop(name, None)


@pytest.mark.parametrize("label", list(PLUGIN_MUTANTS))
def test_plugin_mutants_are_caught(label: str) -> None:
    name = f"_p4_mut_d1_{abs(hash(label))}"
    try:
        _mutant(d1, *PLUGIN_MUTANTS[label], name)
        with pytest.raises(AssertionError):
            check_d1(fi, _fixed_d1(), name)
    finally:
        sys.modules.pop(name, None)
