# 参考副本：原样取自基准提交 3dabfe846 的 backend/app/services/formula_hub/d1_formula_instance.py
# （git show 3dabfe846:backend/app/services/formula_hub/d1_formula_instance.py，改动前实现）。只用于 test_d1_instance_equivalence_properties.py 的
# Property 3 对照，不得被生产代码引用、不得随实现同步修改；除本段注释与下文一处内部 import 改指参考副本外与该提交逐字节一致。
# 原文 sha256 = aa3dcc6d4ba44d8da311ad1d1707e7f195f8d17c91f8c864d71eb204801b80c5
# ---- 以下为原文 ----
"""D1 应收票据：公式中心的「实例公式清单」（spec d1-formula-center-instance-driven R3 / design §4）。

公式元数据（``backend/data/formula_meta/d1.json``，由前端 JSDoc 标签扫描生成）× 这一张底稿实例：

* **表过滤**：元数据 ``sheets`` 与实例实际可见的表求交，空交集的条目丢弃。可见表 = render-config 页签清册
  （``_get_render_config_impl(manifest_only=True)``，与页面同一套隐藏 / 跳过规则），sheet 名按前端
  ``resolveD1SheetCode`` 的移植归一成编码；
* **票据种类展开**（``expand=noteType``）：D1-1 等表按 D1-2 的种类（``linkage_d1.read_categories``），
  D1-4 按「按票据种类小计」实际出的行（``linkage_d1.derive_note_type_rows``，``deriveD1NoteTypeRows`` 的移植），
  每个种类一条，另出一条「未识别种类」；
* **账龄段展开**（``expand=agingSegment``）：按项目账龄配置的 D1 生效段（``aging_config_service.get_effective_segments``，
  与前端 ``useAgingConfig`` 同源；项目未配置时用 D1 默认段）。目前只有附注国企「④组合计提明细账龄行」用它；
  读取在保存点内，读不到不造默认段，该条回退 ``degraded``；
* **当前值**：值来源 ``wp:{wp_id}:…`` 前缀一次读出，按值绑定形状由 :mod:`d1_formula_values` 附 ``current_value`` /
  ``current_values`` / ``value_summary``，没有记录就留空，不造值；
* **勾稽状态**：读最近一次含 D1 的推送运行记录 ``detail.checks``，勾稽绑定登记的条目附 ``check_status``
  （:func:`_latest_d1_checks`，只读已有记录，不触发刷新）；
* **稳定 id**：``D1:{sheet}:{meta.id}[:{实例键}]``（实例键 = 种类 slug / 段 key），不依赖数组下标。
  稳定范围（spec d1-formula-center-value-and-binding-closure R9）：银行承兑（``bank``）与商业承兑（``commercial``）
  两类实例键固定；动态种类的实例键由 D1-2 行 rowId 派生（``c-{rowId 去前缀后的 ASCII 部分}``），删行重建与整键导入
  会换 rowId，实例键随之改变。rowId 派生不出实例键（如全中文）的有数行不展开，计入「未识别种类」条目并点名行名；
  D1-2 多行同名的种类全部在名称后加「（第 N 行）」区分，实例键不变（值来源按实例键分开记，决策 D6）。

全部只读。条目契约与 ``wp_formula._build_surfaced_formulas`` 的静态目录分支相同（原手写目录 ``D1_CATALOG``
已退役，任务 9），落位规则相同：非编码表（附注两版）归到审定表 ``D1-1`` 节点；两版附注共用一组条目，只出一份
（``D1_SHARED_SHEETS``）。开关关 ⇒ :func:`static_entries`（元数据原样，不读实例）。开关开时任一步失败：读取失败
⇒ 整份清单回退为「元数据原样不展开」；单条展开失败 ⇒ 该条回退。回退条目带 ``degraded: true``，不抛错。
纯函数 :func:`build_entries` 与读库 :func:`build_for_wp` 分开，便于单测。
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.services.formula_hub import linkage_d1 as m
from tests.formula_hub._d1_formula_values_ref import (
    UNCLASSIFIED_KEY,
    attach_check,
    attach_values,
    single_value_key,
)

logger = logging.getLogger(__name__)

WP_CODE = "D1"
META_PATH = Path(__file__).resolve().parents[3] / "data" / "formula_meta" / "d1.json"
UNCLASSIFIED_LABEL = "未识别种类"
EXPAND_NOTE_TYPE = "noteType"
EXPAND_AGING = "agingSegment"
_CODED_SHEET = re.compile(r"^[A-Za-z]+\d+(-\d+)?$")  # 与 wp_formula 静态目录分支同一判定


def _shared_sheets() -> Mapping[str, str]:
    from app.routers.wp_surfaced_d1 import D1_SHARED_SHEETS

    return D1_SHARED_SHEETS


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


@lru_cache(maxsize=4)
def _load_meta_cached(path: str, mtime_ns: int) -> tuple[dict[str, Any], ...]:
    doc = json.loads(Path(path).read_text("utf-8"))
    return tuple(doc["entries"])


def load_meta(path: Path = META_PATH) -> list[dict[str, Any]]:
    """生成物条目（按文件 mtime 缓存；生成物重写后自动重读）。"""
    return list(_load_meta_cached(str(path), path.stat().st_mtime_ns))


# ── 实例快照 ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class NoteKind:
    slug: str
    #: 展开名称（同名种类已追加「（第 N 行）」）
    label: str
    #: 同名种类的行数 M（名称唯一 = 1）与原名称；由 :func:`_disambiguate` 填
    dup_total: int = 1
    dup_name: str = ""


@dataclass(frozen=True)
class InstanceSnapshot:
    """展开所需的实例事实（纯数据；读库在 :func:`load_snapshot`）。"""

    wp_id: str
    sheets: frozenset[str]
    #: D1-1 等表的票据种类（D1-2 种类，固定两类恒在）
    note_kinds: tuple[NoteKind, ...] = ()
    #: D1-4「按票据种类小计」实际出的行
    d14_note_kinds: tuple[NoteKind, ...] = ()
    #: 认不出种类的明细行：``{"D1-2": (条数, 行名…), "D1-4": (条数, 行名…)}``
    unclassified: Mapping[str, tuple[int, tuple[str, ...]]] = field(default_factory=dict)
    aging_segments: tuple[tuple[str, str], ...] = ()
    values: Mapping[str, Any] = field(default_factory=dict)
    #: 最近一次含 D1 的推送运行的勾稽结果 ``{check_id: CheckResult}``；None = 没读或读取失败（条目不带 ``check_status``）
    checks: Mapping[str, Any] | None = None
    #: 该运行的完成时间（ISO 字符串）；没有含 D1 的运行为 None
    checks_at: str | None = None


def _kinds_of(categories: Iterable[Mapping[str, Any]]) -> tuple[NoteKind, ...]:
    out: list[NoteKind] = []
    for c in categories:
        if c["slug"] and all(k.slug != c["slug"] for k in out):
            out.append(NoteKind(c["slug"], m._js_str(c["label"]).strip() or c["slug"]))
    return tuple(out)


def _disambiguate(kinds: Iterable[NoteKind]) -> tuple[NoteKind, ...]:
    """同名种类消歧（R9.2 / 决策 D6）：名称出现 M ≥ 2 次的，每一个（含第 1 个）名称追加「（第 N 行）」，
    N 为同名中的出现序号（从 1 起），并带 ``dup_total=M``、``dup_name=原名称``；名称唯一的原样返回。不合并、不改 slug。

    【同步注记 2026-12-17】生产实现已随 a1ab050a6（并发 D1 会话「撞名 / M 不多算」修复）改为：
    ① 撞名跳号——原名本身形如「信用证（第 1 行）」时，同名「信用证」跳过该序号继续递增，保证展开名称两两不同；
    ② ``dup_total`` 可由调用方传入 ``row_counts``（D1-2 实际同名行数，固定类没有 D1-2 行时计 0）。
    本参考副本只用于 PBT 对拍（测试构造快照不走 D1-2 响应行，``row_counts`` 恒为 None ⇒ 两实现同值），
    故只同步 ①；② 的 M 口径由 test_d1_disambiguate_edge_cases.py 独立钉住，不属本对拍范围。
    同步时已按 verbatim 守卫口径重算 sha256 并更新文件头。"""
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
        out.append(NoteKind(k.slug, label, totals[k.label], k.label))
    return tuple(out)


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
    note_kinds = _disambiguate(_kinds_of(categories))
    # D1-4 小计行是 D1-2 种类的子集：按 slug 取 D1-2 的消歧结果，同一种类两张表编号一致，M 按 D1-2 计
    by_slug = {k.slug: k for k in note_kinds}
    return {
        "note_kinds": note_kinds,
        "d14_note_kinds": tuple(by_slug.get(k.slug, k) for k in _kinds_of(d14)),
        "unclassified": {"D1-2": (len(d12_labels), tuple(d12_labels)),
                         "D1-4": (int(unknown["count"]), tuple(unknown["labels"]))},
    }


# ── 纯函数：元数据 × 快照 → 清单 ───────────────────────────────────────────────────


def _sheet_order(code: str) -> tuple[int, int, str]:
    hit = re.match(r"^D1-(\d+)$", code)
    if hit:
        return (0, int(hit.group(1)), code)
    return (1 if _CODED_SHEET.match(code) else 2, 0, code)


def _canonical_sheets(sheets: Iterable[str], present: frozenset[str] | None) -> list[str]:
    """元数据 sheets ∩ 实例可见表，再按共用登记归并（附注两版只出一份）；``present=None`` = 不过滤。"""
    shared = _shared_sheets()
    out: list[str] = []
    for s in sheets:
        if present is not None and s not in present:
            continue
        canon = shared.get(s, s)
        if canon not in out:
            out.append(canon)
    return out


def _placement(sheet: str) -> str:
    return sheet if _CODED_SHEET.match(sheet) else f"{WP_CODE}-1"


def _default_sheet_codes(target: str) -> list[str]:
    from app.services.formula_management.wp_surfaced_presets import with_acnr_sheet_code

    return with_acnr_sheet_code(WP_CODE, target)


def stable_id(sheet: str, meta_id: str, instance_key: str | None = None) -> str:
    base = f"{WP_CODE}:{sheet}:{meta_id}"
    return f"{base}:{instance_key}" if instance_key else base


def _entry(meta: Mapping[str, Any], sheet: str, sheet_codes_of: Callable[[str], list[str]], *,
           instance_key: str | None = None, suffix: str | None = None,
           description: str | None = None) -> dict[str, Any]:
    target = _placement(sheet)
    out: dict[str, Any] = {
        "id": stable_id(sheet, meta["id"], instance_key), "readonly": True,
        "sheet_codes": list(sheet_codes_of(target)),
        "row_code": target,
        "row_name": f"{meta['name']} · {suffix}" if suffix else meta["name"],
        "formula": meta["formula"], "formula_category": meta["category"],
        "formula_description": description if description is not None else meta["source"],
        "formula_source": meta.get("owner") or "",
    }
    if instance_key:
        out["instance_key"] = instance_key
    if meta.get("template_ref"):
        out["template_ref"] = meta["template_ref"]
    return out


def _value_key(snap: InstanceSnapshot, meta_id: str, instance_key: str | None) -> str | None:
    """single 形状的候选值来源键（多段 / 逐行另由 :func:`d1_formula_values.attach_values` 组装）。"""
    return single_value_key(meta_id, snap.wp_id, instance_key)


def _note_type_upstream(meta_id: str) -> str:
    return "D1-4" if "d1-4" in meta_id else "D1-2"


def _expand_one(meta: Mapping[str, Any], sheet: str, snap: InstanceSnapshot,
                sheet_codes_of: Callable[[str], list[str]]) -> list[tuple[dict[str, Any], str | None]]:
    """一条元数据在一张表上的展开：``[(条目, 候选值键)]``。"""
    expand = meta.get("expand")
    if not expand:
        return [(_entry(meta, sheet, sheet_codes_of), _value_key(snap, meta["id"], None))]
    if expand == EXPAND_NOTE_TYPE:
        kinds = snap.d14_note_kinds if sheet == "D1-4" else snap.note_kinds
        # 【同步注记 2026-12-17】说明条件随生产 a1ab050a6 改为 ``k.dup_name``：空标签（slug bank/commercial
        # 无名称）消歧后同样带「（第 N 行）」，但「N 行同为 {空名}」无意义 ⇒ 生产按 dup_name 判空不写说明。
        out = [(_entry(meta, sheet, sheet_codes_of, instance_key=k.slug, suffix=k.label,
                       description=(f"{meta['source']}；D1-2 有 {k.dup_total} 行同为 {k.dup_name}"
                                    if k.dup_name else None)),
                _value_key(snap, meta["id"], k.slug)) for k in kinds]
        upstream = _note_type_upstream(meta["id"])
        count, labels = snap.unclassified.get(upstream, (0, ()))
        note = (f"{upstream} 有 {count} 行明细认不出票据种类（{'、'.join(labels[:5])}），未计入按种类取数"
                if count else f"{upstream} 当前没有认不出票据种类的明细行")
        out.append((_entry(meta, sheet, sheet_codes_of, instance_key=UNCLASSIFIED_KEY, suffix=UNCLASSIFIED_LABEL,
                           description=f"{meta['source']}；{note}"), None))
        return out
    if expand == EXPAND_AGING:
        if not snap.aging_segments:
            raise ValueError("项目账龄配置没有生效段")
        return [(_entry(meta, sheet, sheet_codes_of, instance_key=key, suffix=label),
                 _value_key(snap, meta["id"], key)) for key, label in snap.aging_segments]
    raise ValueError(f"未知的展开方式 expand={expand!r}")


def _plan(meta_entries: Iterable[Mapping[str, Any]], snap: InstanceSnapshot,
          sheet_codes_of: Callable[[str], list[str]]) -> list[tuple[str, dict[str, Any], str | None, Mapping]]:
    """``[(排序用表编码, 条目, 候选值键, 元数据)]``：表按 D1-1…D1-16 / 附注，表内按元数据 ``order``（未写的殿后）。

    sort 稳定 ⇒ 同一 ``order`` 保持元数据顺序；一条元数据展开出的多条（种类按实例出现顺序、未识别种类殿后）
    共用同一排序键，整组落在该元数据的位置上。
    """
    planned: list[tuple[tuple, str, dict[str, Any], str | None, Mapping]] = []
    for meta in meta_entries:
        for sheet in _canonical_sheets(meta.get("sheets") or (), snap.sheets):
            try:
                pairs = _expand_one(meta, sheet, snap, sheet_codes_of)
            except Exception as exc:  # noqa: BLE001 — 单条展开失败：该条回退为元数据原样
                logger.warning("D1 公式实例展开失败 wp=%s meta=%s: %s", snap.wp_id, meta.get("id"), exc)
                pairs = [({**_entry(meta, sheet, sheet_codes_of), "degraded": True}, None)]
            rank = _display_rank(sheet, meta)
            planned.extend((rank, sheet, entry, key, meta) for entry, key in pairs)
    planned.sort(key=lambda p: p[0])
    return [(sheet, entry, key, meta) for _r, sheet, entry, key, meta in planned]


def _display_rank(sheet: str, meta: Mapping[str, Any]) -> tuple:
    """表内显示顺序键：表 → 元数据 ``order``（未写 ⇒ 殿后，之间保持元数据顺序即 id 序）。"""
    order = meta.get("order")
    return (_sheet_order(sheet), order is None, order or 0)


def candidate_value_keys(meta_entries: Iterable[Mapping[str, Any]], snap: InstanceSnapshot) -> set[str]:
    """single 形状条目的候选值来源键（多段 / 逐行不在其中）。"""
    return {key for _s, _e, key, _m in _plan(meta_entries, snap, lambda t: [t]) if key}


def build_entries(meta_entries: Iterable[Mapping[str, Any]], snap: InstanceSnapshot, *,
                  sheet_codes_of: Callable[[str], list[str]] | None = None) -> list[dict[str, Any]]:
    """元数据 × 实例快照 → 实例公式清单（纯函数）；当前值由 :func:`attach_values` 按值绑定形状组装，回退条目不带值。"""
    out: list[dict[str, Any]] = []
    for _sheet, entry, _key, meta in _plan(meta_entries, snap, sheet_codes_of or _default_sheet_codes):
        if not entry.get("degraded"):
            attach_values(entry, meta["id"], snap.wp_id, entry.get("instance_key"), snap.values, name=meta["name"])
            attach_check(entry, meta["id"], snap.checks, snap.checks_at)
        out.append(entry)
    return out


def static_entries(meta_entries: Iterable[Mapping[str, Any]], *,
                   sheet_codes_of: Callable[[str], list[str]] | None = None) -> list[dict[str, Any]]:
    """元数据原样：不过滤表、不展开、不带值，排序同实例清单。开关关时公式中心出的就是这份（不带 ``degraded``）。"""
    codes_of = sheet_codes_of or _default_sheet_codes
    planned: list[tuple[tuple, dict[str, Any]]] = []
    for meta in meta_entries:
        for sheet in _canonical_sheets(meta.get("sheets") or (), None):
            planned.append((_display_rank(sheet, meta), _entry(meta, sheet, codes_of)))
    planned.sort(key=lambda p: p[0])
    return [e for _r, e in planned]


def degraded_entries(meta_entries: Iterable[Mapping[str, Any]], *,
                     sheet_codes_of: Callable[[str], list[str]] | None = None) -> list[dict[str, Any]]:
    """开关开但实例读取失败时的整份回退：:func:`static_entries` 每条加 ``degraded: true``。"""
    return [{**e, "degraded": True} for e in static_entries(meta_entries, sheet_codes_of=sheet_codes_of)]


# ── 读库 ────────────────────────────────────────────────────────────────────────

SheetLoader = Callable[[Any, Any], Any]


async def manifest_sheet_codes(db, wp_id: Any) -> frozenset[str]:
    """render-config 页签清册（只算身份、不跑渲染器）里的 D1 子表编码；一个都认不出 ⇒ 抛错（按读取失败处理）。"""
    from app.routers import wp_render_config

    resp = await wp_render_config._get_render_config_impl(
        wp_id, None, db, SimpleNamespace(id=None), manifest_only=True,
    )
    names = [s.get("sheet_name") for s in (resp.get("sheets") or []) if isinstance(s, dict)]
    codes = frozenset(c for c in (resolve_d1_sheet_code(n) for n in names) if c and c != "skip")
    if not any(_CODED_SHEET.match(c) for c in codes):
        raise LookupError(f"页签清册里没有可识别的 D1 子表（{len(names)} 个页签）")
    return codes


async def _read_wp_values(db, project_id: Any, year: int | None, wp_id: Any) -> dict[str, Any]:
    """这张底稿的全部值来源（``wp:{wp_id}:`` 前缀一次读，保存点内）；读取失败 ⇒ ``{}`` + warning（R12.3）。"""
    if year is None:
        return {}
    import sqlalchemy as sa

    from app.models.formula_value_models import FormulaValueProvenance as P

    try:
        async with db.begin_nested():
            rows = (await db.execute(sa.select(P.value_key, P.value).where(
                P.project_id == project_id, P.year == year, P.domain == "wp",
                P.value_key.startswith(f"wp:{wp_id}:", autoescape=True),
            ))).all()
    except Exception as exc:  # noqa: BLE001 — 只读展示：值来源读不到就不带值字段
        logger.warning("D1 公式中心值来源读取失败，条目不带当前值 wp=%s: %s", wp_id, exc)
        return {}
    return {r[0]: r[1] for r in rows}


#: 算「已完成」的运行状态（``RUN_STATUSES`` 去掉 running / failed；与 ``formula_push.owned_keys`` 同一口径）
_DONE_RUN_STATUSES = ("succeeded", "partial")
_CHECK_SCAN = 20


def _check_of(raw: Any) -> dict[str, Any]:
    """运行记录里的一项勾稽 → ``CheckResult``；结构不对抛 ValueError（按读取失败处理）。"""
    ok, diff = raw["ok"], raw.get("diff")
    if not isinstance(ok, bool) or not (diff is None or isinstance(diff, (int, float)) and not isinstance(diff, bool)):
        raise ValueError(f"勾稽结果结构异常: {raw!r}")
    return {"check_id": str(raw["check_id"]), "ok": ok, "diff": diff, "message": str(raw.get("message") or "")}


async def _latest_d1_checks(db, project_id: Any, year: int | None,
                            ) -> tuple[dict[str, Any], str | None] | None:
    """最近一次含 D1 的已完成推送运行里的勾稽结果（R6.3~R6.5）：``({check_id: CheckResult}, 完成时间 ISO)``。

    只读已有运行记录，不触发刷新、不重算。最近 :data:`_CHECK_SCAN` 条已完成运行按完成时间倒序，取第一条
    ``detail.wp`` 含 D1 的；该条没有 ``checks`` 键（本 spec 之前的旧记录）⇒ ``({}, 完成时间)``；没有这样的运行 ⇒
    ``({}, None)``。读取失败或 ``detail`` 结构异常 ⇒ None 并记 warning（调用方据此不带 ``check_status``，R12.3）。
    """
    if year is None:
        return {}, None
    import sqlalchemy as sa

    from app.models.formula_push_models import FormulaPushRun as R

    try:
        async with db.begin_nested():
            runs = (await db.execute(
                sa.select(R.detail, R.finished_at)
                .where(R.project_id == project_id, R.year == year, R.status.in_(_DONE_RUN_STATUSES),
                       R.finished_at.isnot(None))
                .order_by(R.finished_at.desc(), R.started_at.desc())
                .limit(_CHECK_SCAN)
            )).all()
        for detail, finished_at in runs:
            wps = detail.get("wp") or []
            if not isinstance(wps, list):
                raise ValueError(f"detail.wp 不是列表: {type(wps).__name__}")
            if not any(isinstance(w, Mapping) and w.get("wp_code") == WP_CODE for w in wps):
                continue
            at = finished_at.isoformat() if hasattr(finished_at, "isoformat") else str(finished_at)
            out: dict[str, Any] = {}
            for raw in detail.get("checks", ()):
                if raw.get("wp_code", WP_CODE) == WP_CODE:
                    check = _check_of(raw)
                    out.setdefault(check["check_id"], check)
            return out, at
    except Exception as exc:  # noqa: BLE001 — 只读展示：运行记录读不到 / 结构异常就不带勾稽状态
        logger.warning("D1 公式中心运行记录读取失败，条目不带勾稽状态 project=%s: %s", project_id, exc)
        return None
    return {}, None


async def _project_year(db, project_id: Any) -> int | None:
    import sqlalchemy as sa

    from app.models.core import Project

    async with db.begin_nested():
        year = (await db.execute(sa.select(Project.audit_year).where(Project.id == project_id))).scalar_one_or_none()
    return int(year) if year is not None else None


async def load_snapshot(db, wp_id: Any, project_id: Any, meta_entries: list[dict[str, Any]], *,
                        sheet_loader: SheetLoader | None = None) -> InstanceSnapshot:
    # 清册读取进保存点（R10）：读取抛错时只回滚保存点、异常照旧上抛（build_for_wp 回退 degraded），同一会话可继续查询
    async with db.begin_nested():
        sheets = await (sheet_loader or manifest_sheet_codes)(db, wp_id)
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
    year = await _project_year(db, project_id)
    values = await _read_wp_values(db, project_id, year, wp_id)
    latest = await _latest_d1_checks(db, project_id, year)
    checks, checks_at = latest if latest is not None else (None, None)
    return InstanceSnapshot(wp_id=str(wp_id), sheets=frozenset(sheets), aging_segments=segments,
                            values=values, checks=checks, checks_at=checks_at, **facts)


async def build_for_wp(db, wp_id: Any, project_id: Any, *, meta_entries: list[dict[str, Any]] | None = None,
                       sheet_loader: SheetLoader | None = None) -> list[dict[str, Any]]:
    """读这张 D1 底稿实例，返回实例公式清单；读取失败 ⇒ :func:`degraded_entries`（不抛错）。"""
    meta = meta_entries if meta_entries is not None else load_meta()
    try:
        snap = await load_snapshot(db, wp_id, project_id, meta, sheet_loader=sheet_loader)
    except Exception as exc:  # noqa: BLE001 — 公式中心只读展示，读不到实例就回退元数据原样
        logger.warning("D1 公式实例读取失败，回退元数据原样 wp=%s: %s", wp_id, exc)
        return degraded_entries(meta)
    return build_entries(meta, snap)


async def surfaced_for_wp(db, wp, *, instance: bool) -> list[dict[str, Any]]:
    """``wp_formula._build_surfaced_formulas`` 的 D1 接线（手写目录已退役，D1 只读元数据生成物）。

    * ``instance=True``（开关 ``D1_INSTANCE_CATALOG_ENABLED`` 开，默认）：实例公式清单；实例读不到 ⇒
      元数据原样、每条 ``degraded``（:func:`build_for_wp`）；组装出错同样回退 ``degraded``；
    * ``instance=False``（一键回退，R7.2）：元数据原样（:func:`static_entries`），一次都不读实例、不读库；
    * 元数据本身读不出（生成物缺失 / 损坏）⇒ ``[]`` 并记 warning。

    任何情况都不抛错，公式中心不 500。
    """
    wp_id = getattr(wp, "id", None)
    try:
        meta = load_meta()
    except Exception as exc:  # noqa: BLE001 — 只读展示：生成物读不出就不出 D1 条目
        logger.warning("D1 公式元数据读取失败，公式中心不出 D1 条目 wp=%s: %s", wp_id, exc)
        return []
    try:
        if not instance:
            return static_entries(meta)
        try:
            return await build_for_wp(db, wp_id, wp.project_id, meta_entries=meta)
        except Exception as exc:  # noqa: BLE001 — 组装出错：回退元数据原样（带 degraded）
            logger.warning("D1 实例公式清单组装失败，回退元数据原样 wp=%s: %s", wp_id, exc)
            return degraded_entries(meta)
    except Exception as exc:  # noqa: BLE001 — 元数据内容损坏（字段缺失等），原样也组不出
        logger.warning("D1 公式元数据内容不可用，公式中心不出 D1 条目 wp=%s: %s", wp_id, exc)
        return []
