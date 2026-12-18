"""科目公式元数据守卫的标准用例集（spec formula-center-subject-rollout）。

非测试模块（pytest 不收集）。各科目守卫只写数据表（``FORMULA_PIN`` / ``PIN_EXEMPT`` / ``SHEET_TAB`` …）再调
:func:`standard_suite`，把返回的 ``test_*`` 函数并进模块命名空间：

    globals().update(standard_suite(SuiteData(cfg=CFG, formula_pin=FORMULA_PIN, ...)))

判据全部调 :mod:`meta_parity_skeleton`（与 D1~D3 守卫同一实现），这里只补「每个科目都一样」的用例外壳与两组
进程内变异（PIN 改代码片段、REALTIME 删一条），不写磁盘。
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from tests.formula_management import meta_parity_skeleton as sk


@dataclass(frozen=True)
class SuiteData:
    cfg: sk.SubjectGuardConfig
    formula_pin: Mapping[str, list[tuple[str, str, Any]]]
    #: 页签清单（公式元数据合法 @sheet，= {code}FormulaSheets.ts 的键）
    roster: frozenset[str]
    #: 值绑定登记（``SubjectBindings``）；科目登记前也能传，不依赖 SUBJECTS
    bindings: Any
    pin_exempt: Mapping[str, str] = field(default_factory=dict)
    pin_min: float = 0.9
    backend_owned: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    declaration_registry: Mapping[str, str] = field(default_factory=dict)
    #: 宿主分发键（宿主 KNOWN_HTML_SHEETS 等，去掉主入口 / 目录）；None = 不比对
    host_sheet_keys: frozenset[str] | None = None
    #: 键清单夹具（``tests/fixtures/value_source_keys/{code}.txt``）；非空 ⇒ 反向断言：
    #: 三集合（+BACKEND_OWNED）必须覆盖全部元数据 id。None = 本科目没有夹具，跳过反向断言
    keys_fixture: Path | None = None
    #: 判据 1 豁免 id 集（透传 ``SubjectGuardConfig.cited_exempt``；跨表数据链条目，l-cycle 波次 5.2）
    cited_exempt: frozenset[str] = frozenset()
    read: Callable[[Path], str] = sk.read_text


def standard_suite(data: SuiteData) -> dict[str, Callable[..., None]]:
    cfg, code = data.cfg, data.cfg.subject
    if data.cited_exempt and not cfg.cited_exempt:
        cfg = dataclasses.replace(cfg, cited_exempt=data.cited_exempt)

    def meta() -> list[dict[str, Any]]:
        return sk.load_meta(code)

    def by_id() -> dict[str, dict[str, Any]]:
        return {e["id"]: e for e in meta()}

    ids = [e["id"] for e in meta()]
    frontend_ids = [i for i in ids if i not in data.backend_owned]

    def test_meta_is_generated_and_nonempty() -> None:
        assert ids, f"{code.lower()}.json 没有条目（读取路径或生成物变了）"
        assert len(set(ids)) == len(ids)

    @pytest.mark.parametrize("meta_id", frontend_ids)
    def test_cited_symbols_are_used_by_that_sheet(meta_id: str) -> None:
        e = by_id()[meta_id]
        problems = sk.cited_symbol_problems(cfg, e, read=data.read, backend_owned=data.backend_owned)
        assert not problems, f"「{e['name']}」({meta_id})：" + "；".join(problems)

    @pytest.mark.parametrize("meta_id", frontend_ids)
    def test_symbol_lives_in_owner_module(meta_id: str) -> None:
        problems = sk.owner_problems(cfg, by_id()[meta_id], read=data.read, backend_owned=data.backend_owned)
        assert not problems, "\n".join(problems)

    def test_source_text_shows_no_identifier_outside_trailing_group() -> None:
        problems = sk.source_identifier_problems(meta())
        assert not problems, "\n".join(problems)

    def test_pinned_formulas_still_match_code() -> None:
        problems = sk.pin_fragment_problems(cfg, by_id(), data.formula_pin, read=data.read)
        assert not problems, "\n".join(problems)

    def test_formula_pin_covers_candidates() -> None:
        problems = sk.pin_coverage_problems(meta(), data.formula_pin, data.pin_exempt, minimum=data.pin_min)
        assert not problems, "\n".join(problems)

    def test_every_sheet_has_entries_or_is_declared_without_computation() -> None:
        assert set(cfg.sheet_tab) == set(data.roster), (
            f"守卫 SHEET_TAB 与页签清单不一致：多 {sorted(set(cfg.sheet_tab) - data.roster)}，"
            f"少 {sorted(data.roster - set(cfg.sheet_tab))}")
        problems = sk.sheet_coverage_problems(cfg, meta(), data.roster)
        assert not problems, "\n".join(problems)

    @pytest.mark.parametrize("sheet", sorted(s for s in cfg.no_computation if s in cfg.sheet_tab))
    def test_no_computation_claim_is_falsifiable(sheet: str) -> None:
        hits = sk.no_computation_hits(cfg, sheet, read=data.read)
        assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"

    def test_every_meta_entry_bound_or_registered_realtime() -> None:
        problems = sk.binding_completeness_problems(code, meta(), data.bindings.realtime, bindings=data.bindings)
        assert problems == [], "\n".join(problems)

    def test_binding_coverage_when_keys_fixture_nonempty() -> None:
        """键清单夹具非空 ⇒ 三集合（+BACKEND_OWNED）必须覆盖全部元数据 id 且无值/勾稽双登记（反向断言）。

        键清单为空（写入方未建）时零产出，保持各守卫 ``if not keys`` 单分支的既有语义。"""
        if data.keys_fixture is None:
            pytest.skip("本科目没有键清单夹具")
        problems = sk.binding_coverage_problems(code, meta(), data.bindings,
                                                 keys_fixture=data.keys_fixture,
                                                 backend_owned=data.backend_owned)
        assert problems == [], "\n".join(problems)

    def test_realtime_reasons_are_for_auditors() -> None:
        """REALTIME 理由会作为「计算值」列的悬浮说明给审计员看：不写函数名 / 设计编号 / 开发备注
        （允许白名单术语与底稿编码如 D4、D7-2）——判据实现在骨架，与 D3 手写守卫共用一份规则。"""
        problems = sk.realtime_reason_problems(data.bindings.realtime)
        assert not problems, "\n".join(problems)

    def test_backend_owned_entries_are_valid() -> None:
        problems = sk.backend_owned_problems(meta(), data.backend_owned)
        assert not problems, "\n".join(problems)

    def test_declaration_registry_matches_file() -> None:
        if not cfg.declaration_file:
            assert not data.declaration_registry
            return
        problems = sk.declaration_problems(cfg, meta(), data.declaration_registry, read=data.read,
                                           backend_owned=data.backend_owned)
        assert not problems, "\n".join(problems)

    def test_roster_matches_host_dispatch_keys() -> None:
        if data.host_sheet_keys is None:
            pytest.skip("宿主没有可比对的分发键集合")
        assert data.roster == data.host_sheet_keys, (
            f"页签清单与宿主分发键不一致：清单多 {sorted(data.roster - data.host_sheet_keys)}，"
            f"宿主多 {sorted(data.host_sheet_keys - data.roster)}")

    # ── 进程内变异（不写磁盘）─────────────────────────────────────────────────

    def test_mutation_pin_code_changed_is_detected() -> None:
        """变异：每个钉住的 id 各改一次代码片段（片段后追加 `+ 1`）⇒ 该 id 必须被点名。"""
        missed = []
        meta_by = by_id()
        for meta_id, pins in sorted(data.formula_pin.items()):
            _frag_f, frag_c, target = pins[0]
            sym, file = sk.pin_target(target, meta_by[meta_id])
            path = cfg.repo / file
            text = data.read(path)
            if frag_c not in text:
                continue  # 片段跨行（规范化后才匹配），跳过该条变异
            half = len(frag_c) // 2
            mutated = text.replace(frag_c, f"{frag_c[:half]}＠{frag_c[half:]}")

            def read(p: Path, _path=path.resolve(), _m=mutated) -> str:
                return _m if Path(p).resolve() == _path else data.read(p)

            try:
                problems = sk.pin_fragment_problems(cfg, {meta_id: meta_by[meta_id]}, {meta_id: pins}, read=read)
            except AssertionError as ex:
                # 变异把「定义块定位」本身弄失效（如往符号名里插字符，正则不再命中）＝代码已改，
                # 断言文本「里找不到 {symbol} 的定义」即打红信号；但只认真正的定义定位断言，
                # 别的 AssertionError（如文件不存在）照旧上抛。
                if f"里找不到 {sym} 的定义" not in str(ex):
                    raise
                continue
            if not any(meta_id in p for p in problems):
                missed.append(meta_id)
        assert not missed, f"代码片段被改却没打红：{missed}"

    def test_mutation_realtime_removed_or_colliding_is_detected() -> None:
        rt = dict(data.bindings.realtime)
        if not rt:
            pytest.skip("本科目没有 REALTIME 登记")
        victim = sorted(rt)[0]
        thin = {k: v for k, v in rt.items() if k != victim}
        bindings = type(data.bindings)(data.bindings.bindings, data.bindings.check_bindings, thin)
        assert sk.binding_completeness_problems(code, meta(), thin, bindings=bindings), "删掉一条 REALTIME 没报未覆盖"
        bound = sorted({b.meta_id for b in data.bindings.bindings})
        if bound:
            colliding = {**rt, bound[0]: "已绑定却重复登记"}
            assert sk.binding_completeness_problems(code, meta(), colliding, bindings=data.bindings), \
                "已绑定 id 进 REALTIME 没报重叠"

    return {name: fn for name, fn in locals().items() if name.startswith("test_")}


_MAP_KEY_RE = re.compile(r"^\s*(?:'([^']+)'|\"([^\"]+)\"|([^\s:'\"]+))\s*:", re.M)


def roster_keys(text: str, map_name: str) -> frozenset[str]:
    """页签清单（``{CODE}_FORMULA_SHEET_MAP`` 对象字面量）的键；与生成器 ``parse_known_sheets`` 同规则。"""
    start = text.index("{", text.index(map_name))
    end = text.index("\n}", start)
    return frozenset(next(g for g in m.groups() if g) for m in _MAP_KEY_RE.finditer(text[start + 1:end]))


_KNOWN_SET_RE = re.compile(r"KNOWN_HTML_SHEETS\s*=\s*new Set\(\[(.*?)\]\)", re.S)


def host_known_sheets(host_text: str, exclude: frozenset[str] = frozenset()) -> frozenset[str] | None:
    """宿主 ``KNOWN_HTML_SHEETS`` 字面量集合（去掉 ``exclude``）；宿主改为派生写法或没有该集合 ⇒ None。"""
    m = _KNOWN_SET_RE.search(host_text)
    if not m or "..." in m.group(1):
        return None
    return frozenset(re.findall(r"'([^']+)'", m.group(1))) - exclude
