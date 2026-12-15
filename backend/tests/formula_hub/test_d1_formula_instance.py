"""D1 公式中心实例展开（spec d1-formula-center-instance-driven 任务 3，R3.1–R3.5）。

- 对拍：``fixtures/d1_formula_instance_note_types.json`` 由临时 vitest 调前端真函数（readD1Categories /
  deriveD1NoteTypeRows / d1CategorySlug）生成，本文件断言实例展开用的种类事实逐值相等；
- 场景：隐藏表 / 新增种类 / 无明细 / 5 年段 / 自定义段 / 值来源缺失 / 失败降级；
- 同构：未展开条目与开关关时的「元数据原样」清单（``static_entries``）逐字段一致（手写目录 ``D1_CATALOG``
  已于任务 9 退役，原对照对象换成回退清单）。
"""
from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import aging_config_service as acs
from app.services.formula_hub import d1_formula_instance as fi

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "d1_formula_instance_note_types.json"
CASES = json.loads(FIXTURE.read_text("utf-8"))["cases"]
META = fi.load_meta()
WP = "11111111-2222-3333-4444-555555555555"
ALL_SHEETS = frozenset({"directory", "D1", "D1A", *(f"D1-{i}" for i in range(1, 17)), "附注上市", "附注国企"})
NOTE_TYPE_META = sorted(e["id"] for e in META if e.get("expand") == "noteType")
AGING_SEG_META = sorted(e["id"] for e in META if e.get("expand") == "agingSegment")
#: 项目没配账龄时 D1 的生效段（get_effective_segments 的默认段）
D1_DEFAULT_SEGS = tuple((s.key, s.label) for s in acs.PRESET_SEGMENTS[
    acs.DEFAULT_SUBJECT_PRESETS.get("D1", acs.AgingPreset.FIVE_YEAR)])


def _codes(target: str) -> list[str]:
    return [target]


def _snap(responses=None, *, sheets=ALL_SHEETS, values=None, segments=()) -> fi.InstanceSnapshot:
    return fi.InstanceSnapshot(wp_id=WP, sheets=frozenset(sheets), aging_segments=tuple(segments),
                               values=values or {}, **fi.note_type_facts(responses or {}))


def _build(responses=None, **kw) -> list[dict]:
    return fi.build_entries(META, _snap(responses, **kw), sheet_codes_of=_codes)


def _case(name: str) -> dict:
    return next(c for c in CASES if c["name"] == name)["responses"]


# ── 对拍 ────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_note_type_facts_match_frontend(case):
    facts = fi.note_type_facts(case["responses"])
    exp = case["expected"]
    assert [(k.slug, k.label) for k in facts["note_kinds"]] == [(c["slug"], c["label"]) for c in exp["categories"]]
    assert [k.slug for k in facts["d14_note_kinds"]] == [r["slug"] for r in exp["d14Rows"]]
    assert facts["unclassified"]["D1-4"] == (exp["unclassified"]["count"], tuple(exp["unclassified"]["labels"]))


# ── 全表 / 同构 / 稳定 id ───────────────────────────────────────────────────────


def test_full_instance_expands_every_meta_entry():
    out = _build(segments=D1_DEFAULT_SEGS)
    assert len(META) == 84
    assert AGING_SEG_META == ["note.soe-portfolio-aging"]
    # 3 条按票据种类：固定两类 + 未识别 = 3 条，各多出 2 条；按账龄段的每段一条
    assert len(out) == (len(META) + 2 * len(NOTE_TYPE_META)
                        + (len(D1_DEFAULT_SEGS) - 1) * len(AGING_SEG_META)) >= len(META)
    ids = [e["id"] for e in out]
    assert len(ids) == len(set(ids))
    assert {i.split(":")[2] for i in ids} == {e["id"] for e in META}
    assert not any(e.get("degraded") for e in out)


def test_unexpanded_entries_isomorphic_to_static_fallback():
    """未展开条目 ≡ 开关关时的元数据原样清单（同 id 逐字段相等）；落位（row_code）规则同 wp_formula 静态分支。"""
    static = {e["id"]: e for e in fi.static_entries(META, sheet_codes_of=_codes)}
    assert len(static) == len(META)
    keys = {"id", "readonly", "sheet_codes", "row_code", "row_name", "formula", "formula_category",
            "formula_description", "formula_source"}
    unexpanded = [e for e in _build(segments=D1_DEFAULT_SEGS) if "instance_key" not in e]
    assert len(unexpanded) == len(META) - len(NOTE_TYPE_META) - len(AGING_SEG_META)
    for e in unexpanded:
        assert keys <= set(e) and e["readonly"] is True and e["sheet_codes"] == [e["row_code"]]
        assert e["row_code"] == (e["id"].split(":")[1] if fi._CODED_SHEET.match(e["id"].split(":")[1]) else "D1-1")
        # value_hint（2026-12-15）只在读了实例之后才有：开关关时不读实例、不说明为什么没有值
        assert static[e["id"]] == {k: v for k, v in e.items() if k != "value_hint"}, e["id"]
    for meta_id in NOTE_TYPE_META + AGING_SEG_META:  # 展开的条目在回退清单里原样一条（不带实例后缀）
        hit = [e for e in static.values() if e["id"].split(":")[2] == meta_id]
        assert len(hit) == 1 and "instance_key" not in hit[0] and " · " not in hit[0]["row_name"]


def test_stable_id_independent_of_order():
    forward = {e["id"]: e for e in fi.build_entries(META, _snap(), sheet_codes_of=_codes)}
    backward = {e["id"]: e for e in fi.build_entries(list(reversed(META)), _snap(), sheet_codes_of=_codes)}
    assert forward == backward
    e = forward["D1:D1-2:d1-2.current-unadjusted"]
    assert e["row_name"] == "期末未审数" and e["row_code"] == "D1-2"
    assert "D1:附注上市:note.category-summary" in forward  # 两版附注共用一份，id 用登记的主表
    assert forward["D1:附注上市:note.category-summary"]["row_code"] == "D1-1"


# ── 表过滤（隐藏表） ────────────────────────────────────────────────────────────


def test_hidden_sheet_entries_dropped():
    out = _build(sheets=ALL_SHEETS - {"D1-9", "附注上市"})
    assert not [e for e in out if ":D1-9:" in e["id"]]
    notes = [e for e in out if e["id"].startswith("D1:附注上市:")]
    assert len(notes) == 7  # 只剩国企版也出一份（两版共用 5 条 + 国企独有 2 条，账龄段无段时回退为 1 条）
    listed_only = _build(sheets=ALL_SHEETS - {"附注国企"})
    assert len([e for e in listed_only if e["id"].startswith("D1:附注上市:")]) == 5, "上市项目不出国企独有条目"
    out = _build(sheets=ALL_SHEETS - {"附注上市", "附注国企", "D1-15"})
    assert not [e for e in out if e["id"].startswith(("D1:附注", "D1:D1-15:"))]
    assert len(out) == len(_build()) - 7 - sum(1 for m in META if m["sheets"] == ["D1-15"])


# ── 票据种类展开 ────────────────────────────────────────────────────────────────


def _kinds(out, meta_id):
    return [e["instance_key"] for e in out if e["id"].split(":")[2] == meta_id]


def test_new_note_type_expands():
    out = _build(_case("new_type_from_d1_2"))
    assert _kinds(out, "d1-1.gross-from-d1-2") == ["bank", "commercial", "c-lc1", "c-sc", "unclassified"]
    assert _kinds(out, "d1-1.bad-debt-from-d1-4") == ["bank", "commercial", "c-lc1", "c-sc", "unclassified"]
    assert _kinds(out, "d1-4.note-type-subtotal") == ["bank", "commercial", "c-lc1", "unclassified"]
    lc = next(e for e in out if e["id"] == "D1:D1-1:d1-1.gross-from-d1-2:c-lc1")
    assert lc["row_name"] == "从 D1-2 带入原值 · 信用证" and lc["row_code"] == "D1-1"
    unknown = next(e for e in out if e["id"] == "D1:D1-4:d1-4.note-type-subtotal:unclassified")
    assert "1 行明细认不出票据种类（应收乙公司）" in unknown["formula_description"]
    assert unknown["row_name"] == "按票据种类小计 · 未识别种类" and unknown["template_ref"] == "R23 / R24"


def test_no_detail_keeps_fixed_types_and_unclassified():
    out = _build({})
    for meta_id in NOTE_TYPE_META:
        assert _kinds(out, meta_id) == ["bank", "commercial", "unclassified"]
    unknown = next(e for e in out if e["id"] == "D1:D1-4:d1-4.note-type-subtotal:unclassified")
    assert "当前没有认不出票据种类的明细行" in unknown["formula_description"]


def test_d1_2_rows_without_type_reported():
    out = _build(_case("dirty_rows"))
    unknown = next(e for e in out if e["id"] == "D1:D1-1:d1-1.gross-from-d1-2:unclassified")
    assert "D1-2 有 1 行明细认不出票据种类（中文）" in unknown["formula_description"]


# ── 账龄段展开（元数据里暂无该类条目，用构造的条目） ───────────────────────────────────


AGING_META = {"id": "test.aging", "sheets": ["D1-4"], "name": "账龄", "formula": "Σ 各段", "category": "计算",
              "source": "测试", "template_ref": None, "expand": "agingSegment", "symbol": "x", "owner": "t",
              "file": "x.ts"}


def test_five_year_segments():
    segs = [(s.key, s.label) for s in acs.PRESET_SEGMENTS[acs.AgingPreset.FIVE_YEAR]]
    out = fi.build_entries([AGING_META], _snap(segments=segs), sheet_codes_of=_codes)
    assert len(segs) == 6
    assert [e["id"] for e in out] == [f"D1:D1-4:test.aging:{k}" for k, _ in segs]
    assert out[-1]["row_name"] == f"账龄 · {segs[-1][1]}"


def test_custom_segments():
    segs = [("s1", "180天以内"), ("s2", "180天至2年"), ("s3", "2年以上")]
    out = fi.build_entries([AGING_META], _snap(segments=segs), sheet_codes_of=_codes)
    assert [e["instance_key"] for e in out] == ["s1", "s2", "s3"]


def test_aging_without_segments_degrades_that_entry():
    plain_d11 = next(e for e in META if e["sheets"] == ["D1-1"] and not e.get("expand"))  # 不展开的 D1-1 条目
    out = fi.build_entries([AGING_META, plain_d11], _snap(), sheet_codes_of=_codes)
    assert [e.get("degraded", False) for e in out] == [False, True]  # D1-1 在前；账龄条回退为原样
    assert out[1]["id"] == "D1:D1-4:test.aging" and "instance_key" not in out[1]


# ── 当前值 / 值来源键 ───────────────────────────────────────────────────────────


def test_value_source_missing_leaves_empty():
    out = _build(_case("new_type_from_d1_2"))
    assert not any("current_value" in e or "value_key" in e for e in out)


def test_value_source_present_attached():
    key = f"wp:{WP}:D1-adj-rows:gross-c-lc1:current-unadj"
    ratio = f"wp:{WP}:D1-pledge-rows:_aggregate:pledgeRatio"
    snap = _snap(_case("new_type_from_d1_2"), values={key: 30.0, ratio: 0.25})
    assert {key, ratio} <= fi.candidate_value_keys(META, snap)
    out = {e["id"]: e for e in fi.build_entries(META, snap, sheet_codes_of=_codes)}
    assert out["D1:D1-1:d1-1.gross-from-d1-2:c-lc1"]["current_value"] == 30.0
    assert out["D1:D1-1:d1-1.gross-from-d1-2:c-lc1"]["value_key"] == key
    assert out["D1:D1-12:d1-12.pledge-ratio"]["current_value"] == 0.25
    assert "value_key" not in out["D1:D1-1:d1-1.gross-from-d1-2:unclassified"]
    assert "value_key" not in out["D1:D1-1:d1-1.gross-from-d1-2:bank"]  # 无记录不造值


# ── 读库路径 / 失败降级 ────────────────────────────────────────────────────────


class _Result:
    def __init__(self, rows=None, scalar=None):
        self._rows, self._scalar = rows or [], scalar

    def all(self):
        return self._rows

    def scalar_one_or_none(self):
        return self._scalar


class _FakeDb:
    """只够 load_snapshot 用的只读替身：checklist_responses / projects.audit_year / formula_value_provenance。"""

    def __init__(self, responses, values, year=2025):
        self.responses, self.values, self.year, self.writes = responses, values, year, 0

    @asynccontextmanager
    async def begin_nested(self):
        yield

    async def execute(self, stmt, params=None):
        text = str(stmt)
        if "checklist_responses" in text:
            return _Result([(k, v.get("remark"), v.get("conclusion"), None) for k, v in self.responses.items()])
        if "formula_value_provenance" in text:
            return _Result([(k, v) for k, v in self.values.items()])
        if "formula_push_run" in text:  # 勾稽状态读最近运行记录（任务 8.2）；这里没有运行
            return _Result([])
        if "projects.wizard_state" in text:  # 账龄配置读整行项目：未配置 ⇒ D1 默认段
            return _Result(scalar=SimpleNamespace(wizard_state=None))
        if "projects" in text:
            return _Result(scalar=self.year)
        self.writes += 1
        raise AssertionError(f"意外的语句: {text[:80]}")


def test_build_for_wp_reads_instance():
    key = f"wp:{WP}:D1-adj-rows:bd-bank:current-unadj"

    async def sheets(_db, _wp):
        return ALL_SHEETS - {"D1-9"}

    db = _FakeDb(_case("new_type_from_d1_2"), {key: 3.0})
    out = asyncio.run(fi.build_for_wp(db, WP, uuid.uuid4(), sheet_loader=sheets))
    by_id = {e["id"]: e for e in out}
    assert not any(":D1-9:" in i for i in by_id) and "D1:D1-1:d1-1.gross-from-d1-2:c-sc" in by_id
    assert by_id["D1:D1-1:d1-1.bad-debt-from-d1-4:bank"]["current_value"] == 3.0
    assert not any(e.get("degraded") for e in out) and db.writes == 0
    aging = [e for e in out if e["id"].startswith("D1:附注上市:note.soe-portfolio-aging:")]
    assert [e["instance_key"] for e in aging] == [k for k, _ in D1_DEFAULT_SEGS]
    assert aging[0]["row_name"] == f"附注（国企）· ④组合计提明细账龄行 · {D1_DEFAULT_SEGS[0][1]}"
    assert not any("current_value" in e for e in aging), "账龄行没有值绑定，不造值"


def test_read_failure_degrades_to_meta_as_is():
    async def broken(_db, _wp):
        raise RuntimeError("清册读取失败")

    out = asyncio.run(fi.build_for_wp(_FakeDb({}, {}), WP, uuid.uuid4(), sheet_loader=broken))
    assert len(out) == len(META) and all(e["degraded"] is True for e in out)
    assert not any("instance_key" in e or "current_value" in e for e in out)
    assert len({e["id"] for e in out}) == len(out)


# ── sheet 名归一（前端 resolveD1SheetCode 的移植）──────────────────────────────────


@pytest.mark.parametrize(("name", "code"), [
    ("底稿目录", "directory"), ("应收票据审计程序表D1A", "D1A"), ("审定表D1-1", "D1-1"),
    ("附注披露信息（上市公司）", "附注上市"), ("附注披露信息（国企）", "附注国企"),
    ("调整分录汇总表D1-5", "D1-5"), ("应收票据业务模式分析提示", "analysis-hint"),
    ("原值明细表（按类别）D1-2", "D1-2"), ("坏账准备转回、核销检查表D1-16", "D1-16"),
    ("应收票据贴现、票据已背书未到期明细表D1-8", "D1-8"), ("GT_Custom", "skip"), ("", ""),
])
def test_resolve_d1_sheet_code(name, code):
    assert fi.resolve_d1_sheet_code(name) == code
