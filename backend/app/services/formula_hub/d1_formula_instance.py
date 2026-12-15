"""D1 应收票据：公式中心「实例公式清单」的科目定义与门面（spec d1-formula-center-instance-driven R3 / design §4；
spec formula-center-generalization-and-coverage C3 起通用部分在 :mod:`formula_instance`）。

本模块只放 D1 专有的部分：

* **页签名 → 编码**：:func:`resolve_d1_sheet_code`（前端 ``resolveD1SheetCode`` 的移植）；
* **票据种类展开**（``expand=noteType``，:data:`NOTE_TYPE_PLUGIN`）：D1-1 等表按 D1-2 的种类
  （``linkage_d1.read_categories``），D1-4 按「按票据种类小计」实际出的行（``linkage_d1.derive_note_type_rows``），
  每个种类一条，另出一条「未识别种类」（不挂值）；D1-2 多行同名的种类名称后加「（第 N 行）」（:func:`_disambiguate`）；
* **账龄段展开**（``expand=agingSegment``，:data:`AGING_PLUGIN`）：按项目账龄配置的 D1 生效段；无生效段 ⇒ 该条回退；
* **实例事实读取** :func:`facts_loader`：checklist（保存点内）→ 种类事实；有账龄条目时读账龄配置（保存点内，读不到
  不造默认段）。

稳定范围（spec d1-formula-center-value-and-binding-closure R9）：银行承兑（``bank``）与商业承兑（``commercial``）
两类实例键固定；动态种类的实例键由 D1-2 行 rowId 派生（``c-{rowId 去前缀后的 ASCII 部分}``），删行重建与整键导入
会换 rowId，实例键随之改变；派生不出实例键的有数行不展开，计入「未识别种类」条目并点名行名。

门面：既有调用方与测试用的旧名、旧签名在这里保留（``InstanceSnapshot`` / ``build_entries(meta, snap)`` /
``load_snapshot`` / ``build_for_wp`` / ``surfaced_for_wp(db, wp, *, instance)`` 等）。各步骤经 :func:`instance_ops`
按本模块属性现取，所以对本模块属性的 monkeypatch（``manifest_sheet_codes`` / ``_read_wp_values`` / ``load_snapshot``
/ ``build_entries`` / ``build_for_wp`` / ``load_meta`` / ``_canonical_sheets``）在公式中心接线路径上照样生效。
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.formula_hub import formula_instance as _fi
from app.services.formula_hub import linkage_d1 as m
from app.services.formula_hub.d1_formula_values import UNCLASSIFIED_KEY
from app.services.formula_hub.formula_instance import _CODED_SHEET, Instance, SheetLoader, Snapshot
from app.services.formula_hub.formula_subjects import SUBJECTS, SubjectSpec
from app.services.formula_hub.formula_subjects import meta_path as _meta_path

logger = logging.getLogger(__name__)

WP_CODE = "D1"
META_PATH = _meta_path(WP_CODE)
UNCLASSIFIED_LABEL = "未识别种类"
EXPAND_NOTE_TYPE = "noteType"
EXPAND_AGING = "agingSegment"

__all__ = [
    "AGING_PLUGIN", "EXPAND_AGING", "EXPAND_NOTE_TYPE", "META_PATH", "NOTE_TYPE_PLUGIN", "UNCLASSIFIED_KEY",
    "UNCLASSIFIED_LABEL", "WP_CODE", "InstanceSnapshot", "NoteKind", "build_entries", "build_for_wp",
    "candidate_value_keys", "degraded_entries", "facts_loader", "instance_ops", "load_meta", "load_snapshot",
    "manifest_sheet_codes", "note_type_facts", "resolve_d1_sheet_code", "stable_id", "static_entries",
    "surfaced_for_wp", "_CODED_SHEET",
]


def _spec() -> SubjectSpec:
    return SUBJECTS[WP_CODE]


# ── sheet 名 → 编码（前端 useD1SheetRouting.resolveD1SheetCode 的移植） ──────────────────────

_SHEET_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("政策检查", "D1-14"), "D1-14"),
    (("测算表", "D1-15"), "D1-15"),
    (("分析提示",), "analysis-hint"),
    (("业务模式", "D1-6"), "D1-6"),
    (("备查簿", "D1-7"), "D1-7"),
    (("背书", "贴现明细", "D1-8"), "D1-8"),
    (("贴息", "D1-9"), "D1-9"),
    (("监盘", "D1-10"), "D1-10"),
    (("关联方", "D1-11"), "D1-11"),
    (("质押", "D1-12"), "D1-12"),
    (("转回", "核销", "D1-16"), "D1-16"),
    (("检查表", "D1-13"), "D1-13"),
    (("审定表", "D1-1"), "D1-1"),
    (("按类别", "D1-2"), "D1-2"),
    (("按客户", "D1-3"), "D1-3"),
    (("坏账准备", "D1-4"), "D1-4"),
    (("调整分录", "D1-5"), "D1-5"),
)


def resolve_d1_sheet_code(name: Any) -> str:
    """页签名 → D1 子表编码；判不出返回 ``''``（与前端同一顺序，先尾部编码、再附注、再关键词）。"""
    text = str(name or "")
    trimmed = text.strip()
    if not trimmed or trimmed.upper() == "GT_CUSTOM":
        return "skip" if trimmed else ""
    if "目录" in text:
        return "directory"
    if text == "D1" or re.match(r"^D1\s", trimmed):
        return "D1"
    tail = re.search(r"(D1(?:A|-\d+))\s*$", text)
    if tail:
        return tail.group(1)
    if "附注" in text and "国企" in text:
        return "附注国企"
    if "附注" in text and "上市" in text:
        return "附注上市"
    for words, code in _SHEET_KEYWORDS:
        if any(w in text for w in words):
            return code
    return ""


# ── 元数据 ──────────────────────────────────────────────────────────────────────


def load_meta(path: Path = META_PATH) -> list[dict[str, Any]]:
    """生成物条目（按文件 mtime 缓存；生成物重写后自动重读）。"""
    return _fi.load_meta(path)


# ── 实例事实 ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class NoteKind:
    slug: str
    #: 展开名称（同名种类已追加「（第 N 行）」）
    label: str
    #: 同名种类在 D1-2 的实际明细行数 M（名称唯一 = 1）与原名称；由 :func:`_disambiguate` 填
    dup_total: int = 1
    dup_name: str = ""


def InstanceSnapshot(*, wp_id: str, sheets: Iterable[str], note_kinds: tuple[NoteKind, ...] = (),  # noqa: N802
                     d14_note_kinds: tuple[NoteKind, ...] = (),
                     unclassified: Mapping[str, tuple[int, tuple[str, ...]]] | None = None,
                     aging_segments: tuple[tuple[str, str], ...] = (), values: Mapping[str, Any] | None = None,
                     checks: Mapping[str, Any] | None = None, checks_at: str | None = None) -> Snapshot:
    """旧快照构造（兼容工厂）：D1 的种类 / 未识别 / 账龄段事实转成通用 :class:`Snapshot` 的 ``facts``。"""
    return Snapshot(subject=WP_CODE, wp_id=wp_id, sheets=frozenset(sheets),
                    facts={"note_kinds": tuple(note_kinds), "d14_note_kinds": tuple(d14_note_kinds),
                           "unclassified": dict(unclassified or {}), "aging_segments": tuple(aging_segments)},
                    values=values if values is not None else {}, checks=checks, checks_at=checks_at)


def _kinds_of(categories: Iterable[Mapping[str, Any]]) -> tuple[NoteKind, ...]:
    out: list[NoteKind] = []
    for c in categories:
        if c["slug"] and all(k.slug != c["slug"] for k in out):
            out.append(NoteKind(c["slug"], m._js_str(c["label"]).strip() or c["slug"]))
    return tuple(out)


def _disambiguate(kinds: Iterable[NoteKind], row_counts: Mapping[str, int] | None = None) -> tuple[NoteKind, ...]:
    """同名种类消歧（R9.2 / 决策 D6）：名称出现 ≥ 2 次的，每一个（含第 1 个）名称追加「（第 N 行）」，
    N 为同名中的出现序号（从 1 起），并带 ``dup_total=M``、``dup_name=原名称``；名称唯一的原样返回。不合并、不改 slug。

    展开名称两两不同：原名本身就是「信用证（第 1 行）」时，同名「信用证」跳过这个序号继续递增。
    ``row_counts``：名称 → D1-2 实际同名明细行数（固定类没有 D1-2 行时不计）；不给则按同名条目数。"""
    kinds = tuple(kinds)
    totals = Counter(k.label for k in kinds)
    used = {k.label for k in kinds if totals[k.label] < 2}
    seen: Counter[str] = Counter()
    out: list[NoteKind] = []
    for k in kinds:
        if totals[k.label] < 2:
            out.append(k)
            continue
        while True:
            seen[k.label] += 1
            label = f"{k.label}（第 {seen[k.label]} 行）"
            if label not in used:
                break
        used.add(label)
        dup_total = totals[k.label] if row_counts is None else row_counts.get(k.label, 0)
        out.append(NoteKind(k.slug, label, dup_total, k.label))
    return tuple(out)


def _d12_row_counts(responses: m.Responses, categories: Iterable[Mapping[str, Any]]) -> Counter[str]:
    """每个展开名称在 D1-2 的实际明细行数：与 ``read_categories`` 同一过滤，按行落到的种类名称计；
    固定两类恒在种类清单里，但 D1-2 没有这一行时计 0（「D1-2 有 M 行同为 …」的 M 不多算）。"""
    label_of = {c["slug"]: m._js_str(c["label"]).strip() or c["slug"] for c in categories}
    counts: Counter[str] = Counter()
    for raw in m._json_array(responses, m.CAT_ROWS_KEY):
        row_id = m._js_str(m._get(raw, "rowId")).strip()
        slug = m.category_slug(row_id, m._js_str(m._get(raw, "category")).strip())
        if not slug or (m._is_template_preset_row(row_id) and not m._has_category_amount(raw)):
            continue
        if slug in label_of:
            counts[label_of[slug]] += 1
    return counts


def note_type_facts(responses: m.Responses) -> dict[str, Any]:
    """票据种类事实：``{note_kinds, d14_note_kinds, unclassified}``（与前端同一推导，夹具对拍）。"""
    categories = m.read_categories(responses)
    derived = m.derive_note_type_rows(responses)
    d14 = [{"slug": m.category_slug(r["rowId"], r["noteType"]),
            "label": next((c["label"] for c in categories if c["rowId"] == r["rowId"]), r["noteType"])}
           for r in derived["rows"]]
    d12_labels: list[str] = []
    for raw in m._json_array(responses, m.CAT_ROWS_KEY):
        if m.category_slug(m._js_str(m._get(raw, "rowId")), m._js_str(m._get(raw, "category"))):
            continue
        if m._has_category_amount(raw):  # 有数却落不到 D1-1 任何一行
            d12_labels.append(m._js_str(m._get(raw, "category")).strip() or "未命名行")
    unknown = derived["unclassified"]
    note_kinds = _disambiguate(_kinds_of(categories), _d12_row_counts(responses, categories))
    # D1-4 小计行是 D1-2 种类的子集：按 slug 取 D1-2 的消歧结果，同一种类两张表编号一致，M 按 D1-2 计
    by_slug = {k.slug: k for k in note_kinds}
    return {
        "note_kinds": note_kinds,
        "d14_note_kinds": tuple(by_slug.get(k.slug, k) for k in _kinds_of(d14)),
        "unclassified": {"D1-2": (len(d12_labels), tuple(d12_labels)),
                         "D1-4": (int(unknown["count"]), tuple(unknown["labels"]))},
    }


def _note_type_upstream(meta_id: str) -> str:
    return "D1-4" if "d1-4" in meta_id else "D1-2"


# ── 展开插件 ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _NoteTypePlugin:
    """票据种类：D1-4 用小计行种类、其余用 D1-2 种类；末尾追加「未识别种类」（不挂值）。"""

    name: str = EXPAND_NOTE_TYPE

    def instances(self, meta: Mapping[str, Any], sheet: str, snap: Snapshot) -> list[Instance]:
        facts = snap.facts
        kinds = facts.get("d14_note_kinds", ()) if sheet == "D1-4" else facts.get("note_kinds", ())
        out = [Instance(k.slug, k.label,
                        (_fi.append_note(meta["source"], f"D1-2 有 {k.dup_total} 行同为 {k.dup_name}")
                         if k.dup_name else None)) for k in kinds]
        upstream = _note_type_upstream(meta["id"])
        count, labels = (facts.get("unclassified") or {}).get(upstream, (0, ()))
        note = (f"{upstream} 有 {count} 行明细认不出票据种类（{'、'.join(labels[:5])}），未计入按种类取数"
                if count else f"{upstream} 当前没有认不出票据种类的明细行")
        out.append(Instance(UNCLASSIFIED_KEY, UNCLASSIFIED_LABEL, _fi.append_note(meta["source"], note),
                            has_value=False, hint=unclassified_hint(upstream, count, labels)))
        return out


#: 认不出种类的行去哪改（D1-4 与前端 useD1BadDebt.noteTypeCheck 同口径；D1-2 是行号派生不出种类键，改名称没用）
_UNCLASSIFIED_FIX = {
    "D1-4": "请在 D1-4 坏账准备明细对应行的「票据种类」列选择种类（只能选 D1-2 已有的种类）",
    "D1-2": "这些行缺少可识别的行号（多来自导入或旧数据），请在 D1-2 按类别明细删除后重新新增",
}


def unclassified_hint(upstream: str, count: int, labels: tuple[str, ...] | list[str]) -> dict[str, Any]:
    """「未识别种类」实例的「计算值」列说明：有认不出的行 ⇒ 行数 + 行名 + 去哪改（warn）；没有 ⇒ 说明只是占位。"""
    if not count:
        return {"text": "无未识别行", "title": f"{upstream} 没有认不出票据种类的明细行，这一行只是占位，不需要处理"}
    shown = "、".join(labels[:5]) + ("等" if len(labels) > 5 else "")
    return {"text": f"{count} 行未识别", "warn": True,
            "title": f"{upstream} 有 {count} 行明细认不出票据种类（{shown}），这些行的金额没有计入按种类取数。"
                     f"{_UNCLASSIFIED_FIX[upstream]}"}


@dataclass(frozen=True)
class _AgingPlugin:
    """账龄段：按项目生效段每段一条；无生效段抛错 ⇒ 该条回退 degraded。"""

    name: str = EXPAND_AGING

    def instances(self, meta: Mapping[str, Any], sheet: str, snap: Snapshot) -> list[Instance]:
        segments = snap.facts.get("aging_segments") or ()
        if not segments:
            raise ValueError("项目账龄配置没有生效段")
        return [Instance(key, label) for key, label in segments]


NOTE_TYPE_PLUGIN = _NoteTypePlugin()
AGING_PLUGIN = _AgingPlugin()


async def facts_loader(db, wp_id: Any, project_id: Any, meta_entries: list[dict[str, Any]]) -> dict[str, Any]:
    """checklist（保存点内）→ 票据种类事实；有按账龄段展开的条目时读账龄配置（保存点内）。"""
    async with db.begin_nested():
        responses = await m._read_responses(db, wp_id)
    facts = note_type_facts(responses)
    segments: tuple[tuple[str, str], ...] = ()
    if any(e.get("expand") == EXPAND_AGING for e in meta_entries):
        from app.services import aging_config_service as acs

        # 同清册读取进保存点：读失败只回滚保存点，不造默认段 ⇒ 按账龄段展开的条目各自回退 degraded
        try:
            async with db.begin_nested():
                segs = await acs.get_effective_segments(project_id, WP_CODE, db)
            segments = tuple((s.key, s.label) for s in segs)
        except Exception as exc:  # noqa: BLE001 — 只读展示：账龄配置读不到就让账龄条目回退
            logger.warning("D1 账龄配置读取失败，按账龄段展开的条目回退 wp=%s: %s", wp_id, exc)
    return {**facts, "aging_segments": segments}


# ── 门面：旧名 / 旧签名 ─────────────────────────────────────────────────────────────


def instance_ops() -> _fi.Ops:
    """各步骤按本模块属性现取（lambda 调用时才查全局名），对本模块的 monkeypatch 即生效。"""
    return _fi.Ops(
        canonical_sheets=lambda sheets, present: _canonical_sheets(sheets, present),
        load_meta=lambda: load_meta(),
        load_snapshot=lambda *a, **k: load_snapshot(*a, **k),
        build_entries=lambda meta, snap: build_entries(meta, snap),
        static_entries=lambda meta: static_entries(meta),
        degraded_entries=lambda meta: degraded_entries(meta),
        build_for_wp=lambda *a, **k: build_for_wp(*a, **k),
        read_sheets=lambda db, wp_id, loader: _read_sheets(db, wp_id, loader),
        load_facts=lambda *a: facts_loader(*a),
        project_year=lambda db, project_id: _project_year(db, project_id),
        read_values=lambda db, project_id, year, wp_id: _read_wp_values(db, project_id, year, wp_id),
        latest_checks=lambda db, project_id, year: _latest_d1_checks(db, project_id, year),
    )


def stable_id(sheet: str, meta_id: str, instance_key: str | None = None) -> str:
    return _fi.stable_id(WP_CODE, sheet, meta_id, instance_key)


def _canonical_sheets(sheets: Iterable[str], present: frozenset[str] | None) -> list[str]:
    return _fi._canonical_sheets(_spec(), sheets, present)


def _plan(meta_entries: Iterable[Mapping[str, Any]], snap: Snapshot,
          sheet_codes_of: Callable[[str], list[str]]) -> list[tuple[str, dict[str, Any], str | None, Mapping]]:
    return _fi._plan(_spec(), meta_entries, snap, sheet_codes_of, ops=instance_ops())


def candidate_value_keys(meta_entries: Iterable[Mapping[str, Any]], snap: Snapshot) -> set[str]:
    """single 形状条目的候选值来源键（多段 / 逐行不在其中）。"""
    return _fi.candidate_value_keys(_spec(), meta_entries, snap, ops=instance_ops())


def build_entries(meta_entries: Iterable[Mapping[str, Any]], snap: Snapshot, *,
                  sheet_codes_of: Callable[[str], list[str]] | None = None) -> list[dict[str, Any]]:
    return _fi.build_entries(_spec(), meta_entries, snap, sheet_codes_of=sheet_codes_of, ops=instance_ops())


def static_entries(meta_entries: Iterable[Mapping[str, Any]], *,
                   sheet_codes_of: Callable[[str], list[str]] | None = None) -> list[dict[str, Any]]:
    return _fi.static_entries(_spec(), meta_entries, sheet_codes_of=sheet_codes_of, ops=instance_ops())


def degraded_entries(meta_entries: Iterable[Mapping[str, Any]], *,
                     sheet_codes_of: Callable[[str], list[str]] | None = None) -> list[dict[str, Any]]:
    return _fi.degraded_entries(_spec(), meta_entries, sheet_codes_of=sheet_codes_of, ops=instance_ops())


async def manifest_sheet_codes(db, wp_id: Any) -> frozenset[str]:
    return await _fi.manifest_sheet_codes(db, wp_id, _spec())


async def _read_sheets(db, wp_id: Any, sheet_loader: SheetLoader | None):
    async with db.begin_nested():
        sheets = await (sheet_loader or manifest_sheet_codes)(db, wp_id)
    return sheets


async def _read_wp_values(db, project_id: Any, year: int | None, wp_id: Any) -> dict[str, Any]:
    """这张底稿的全部值来源（保存点内）；读取失败 ⇒ ``{}`` + warning。"""
    return await _fi._read_wp_values(db, project_id, year, wp_id, code=WP_CODE)


async def _latest_d1_checks(db, project_id: Any, year: int | None) -> tuple[dict[str, Any], str | None] | None:
    """最近一次含 D1 的已完成推送运行里的勾稽结果（:func:`formula_instance._latest_checks`）。"""
    return await _fi._latest_checks(db, project_id, year, WP_CODE)


async def _project_year(db, project_id: Any) -> int | None:
    return await _fi._project_year(db, project_id)


async def load_snapshot(db, wp_id: Any, project_id: Any, meta_entries: list[dict[str, Any]], *,
                        sheet_loader: SheetLoader | None = None) -> Snapshot:
    return await _fi.load_snapshot(db, _spec(), wp_id, project_id, meta_entries, sheet_loader=sheet_loader,
                                   ops=instance_ops())


async def build_for_wp(db, wp_id: Any, project_id: Any, *, meta_entries: list[dict[str, Any]] | None = None,
                       sheet_loader: SheetLoader | None = None) -> list[dict[str, Any]]:
    """读这张 D1 底稿实例，返回实例公式清单；读取失败 ⇒ :func:`degraded_entries`（不抛错）。"""
    return await _fi.build_for_wp(db, _spec(), wp_id, project_id, meta=meta_entries, sheet_loader=sheet_loader,
                                  ops=instance_ops())


async def surfaced_for_wp(db, wp, *, instance: bool) -> list[dict[str, Any]]:
    """旧接线入口：``instance`` 即开关；三级回退见 :func:`formula_instance.surfaced`。"""
    return await _fi.surfaced(db, wp, _spec(), instance=instance, ops=instance_ops())
