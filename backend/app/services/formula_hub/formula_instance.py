"""公式中心通用实例服务（spec formula-center-generalization-and-coverage C3 / C6，R2 / R5）。

元数据生成物（``backend/data/formula_meta/{code}.json``）× 一张底稿实例 → 公式中心「实例公式清单」：

* **表过滤**：元数据 ``sheets`` ∩ 实例可见表（render-config 页签清册，按科目登记的页签名解析函数归一成编码），
  再按共用页签登记归并（两版附注只出一份）；
* **展开**：元数据 ``expand`` 按该科目登记的展开插件（:class:`ExpandPlugin`）产出实例；未登记或插件抛错 ⇒ 该条
  回退为带 ``degraded: true`` 的原样条目并记 warning（R2.3）；
* **当前值 / 勾稽状态**：:mod:`formula_values` 按该科目值绑定组装，只用已有记录；
* **稳定 id**：``{code}:{sheet}:{meta.id}[:{实例键}]``（R2.4）。

读库（:func:`load_snapshot`）顺序与保存点：页签清册 → 实例事实（``facts_loader``）→ 年度 → 值来源 → 运行记录，
每步在保存点内（R2.5）。回退（R5.4）：元数据读不出 ⇒ ``[]``；实例读不到 / 组装出错 ⇒ 元数据原样每条 ``degraded``；
开关关 ⇒ 元数据原样，不读库（R5.2）。

可替换依赖（:class:`Ops`）：科目定义模块（``sheet_resolver`` 所在模块）可导出 ``instance_ops()`` 返回本科目的
:class:`Ops`，各步骤经它调用，测试对该模块属性的 monkeypatch 即生效（D1 门面）；没导出的科目用通用实现。
"""
from __future__ import annotations

import importlib
import json
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol

from app.services.formula_hub.formula_subjects import META_SUBJECTS, SUBJECTS, SubjectSpec, meta_path, resolve
from app.services.formula_hub.formula_values import attach_check, attach_hint, attach_values, single_value_key

__all__ = [
    "META_SUBJECTS", "ExpandPlugin", "Instance", "Ops", "Snapshot", "append_note", "build_entries", "build_for_wp",
    "default_ops", "degraded_entries", "instance_on", "load_meta", "load_snapshot", "manifest_sheet_codes",
    "split_trailing_symbols", "stable_id", "static_entries", "surfaced", "surfaced_for_wp",
]

logger = logging.getLogger(__name__)

_CODED_SHEET = re.compile(r"^[A-Za-z]+\d+(-\d+)?$")  # 与 wp_formula 静态目录分支同一判定


@dataclass(frozen=True)
class Instance:
    #: 实例键（种类 slug / 段 key / 「未识别种类」键）
    key: str
    #: 项目名后缀（``{name} · {suffix}``）
    suffix: str
    #: 说明列（None = 元数据 ``source``）
    description: str | None = None
    #: False ⇒ 不挂值（未识别种类）
    has_value: bool = True
    #: 「计算值」列的说明 ``{text, title, warn}``（不挂值的实例说明为什么、去哪改）；None = 不带
    hint: Mapping[str, Any] | None = None


#: 说明结尾的标识符括号组，与前端 ``formulaSurfacedRowView.splitDescription`` 同规则：最后一组全角括号（内不再含括号），
#: 按「、」「，」「,」「/」分段且每段都是 ASCII 标识符 —— 前端把这组挪进「实现：…」悬浮
_TRAILING_PAREN_RE = re.compile(r"（([^（）]*)）\Z")
_SYMBOL_SEP_RE = re.compile(r"[、，,/]")
_ASCII_IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")


def split_trailing_symbols(text: str) -> tuple[str, list[str]]:
    """（说明文字, 结尾标识符列表）；结尾不是标识符括号组 ⇒ 原样、空列表。"""
    m = _TRAILING_PAREN_RE.search(text)
    if m:
        parts = [p.strip() for p in _SYMBOL_SEP_RE.split(m.group(1))]
        if all(_ASCII_IDENT_RE.fullmatch(p) for p in parts):
            return text[:m.start()], parts
    return text, []


def append_note(source: str, note: str) -> str:
    """说明后追加「；{note}」：结尾是标识符括号组时插到这组前面，前端仍能把函数名拆进悬浮。"""
    text, _ = split_trailing_symbols(source)
    return f"{text}；{note}{source[len(text):]}"


class ExpandPlugin(Protocol):
    #: = 元数据 ``@expand``
    name: str

    def instances(self, meta: Mapping[str, Any], sheet: str, snap: Snapshot) -> list[Instance]:
        """一条元数据在一张表上的实例；抛错 ⇒ 该条 degraded。"""
        ...


@dataclass(frozen=True)
class Snapshot:
    """组装所需的实例事实（纯数据；读库在 :func:`load_snapshot`）。"""

    subject: str
    wp_id: str
    sheets: frozenset[str]
    #: 插件事实（D1：note_kinds / d14_note_kinds / unclassified / aging_segments）
    facts: Mapping[str, Any] = field(default_factory=dict)
    values: Mapping[str, Any] = field(default_factory=dict)
    #: 最近一次含本科目的推送运行的勾稽结果；None = 没读或读取失败（条目不带 ``check_status``）
    checks: Mapping[str, Any] | None = None
    checks_at: str | None = None


SheetLoader = Callable[[Any, Any], Any]


@dataclass(frozen=True)
class Ops:
    """可替换依赖：每步签名同 D1 门面的旧签名（不带科目参数）。"""

    canonical_sheets: Callable[[Iterable[str], frozenset[str] | None], list[str]]
    load_meta: Callable[[], list[dict[str, Any]]]
    #: ``(db, wp_id, project_id, meta, *, sheet_loader)``
    load_snapshot: Callable[..., Awaitable[Snapshot]]
    build_entries: Callable[[list[dict[str, Any]], Snapshot], list[dict[str, Any]]]
    static_entries: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]
    degraded_entries: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]
    #: ``(db, wp_id, project_id, *, meta_entries)``
    build_for_wp: Callable[..., Awaitable[list[dict[str, Any]]]]
    #: ``(db, wp_id, sheet_loader)``：保存点内读页签清册
    read_sheets: Callable[[Any, Any, SheetLoader | None], Awaitable[Iterable[str]]]
    #: ``(db, wp_id, project_id, meta)`` → 插件事实；科目没登记 ``facts_loader`` 时返回 ``{}``、不读库
    load_facts: Callable[..., Awaitable[Mapping[str, Any]]]
    project_year: Callable[[Any, Any], Awaitable[int | None]]
    #: ``(db, project_id, year, wp_id)``
    read_values: Callable[..., Awaitable[dict[str, Any]]]
    #: ``(db, project_id, year)``
    latest_checks: Callable[..., Awaitable[tuple[dict[str, Any], str | None] | None]]


# ── 开关 ──────────────────────────────────────────────────────────────────────


def instance_subjects() -> frozenset[str]:
    """``FORMULA_INSTANCE_SUBJECTS``（逗号分隔，大小写不敏感）解析后的科目集合。"""
    from app.core.config import settings

    return frozenset(s.strip().upper() for s in str(settings.FORMULA_INSTANCE_SUBJECTS or "").split(",") if s.strip())


def instance_on(code: str) -> bool:
    """实例清单开关（R5.1）：科目在列表中，且 D1 另受 ``D1_INSTANCE_CATALOG_ENABLED`` 约束（任一关即关）。"""
    from app.core.config import settings

    return code in instance_subjects() and (code != "D1" or bool(settings.D1_INSTANCE_CATALOG_ENABLED))


# ── 元数据 ──────────────────────────────────────────────────────────────────────


@lru_cache(maxsize=8)
def _load_meta_cached(path: str, mtime_ns: int) -> tuple[dict[str, Any], ...]:
    doc = json.loads(Path(path).read_text("utf-8"))
    return tuple(doc["entries"])


def load_meta(path: Path) -> list[dict[str, Any]]:
    """生成物条目（按文件 mtime 缓存；生成物重写后自动重读）。"""
    return list(_load_meta_cached(str(path), path.stat().st_mtime_ns))


# ── 纯函数：元数据 × 快照 → 清单 ───────────────────────────────────────────────────


def _sheet_order(spec: SubjectSpec, sheet: str) -> tuple[int, int, str]:
    """全册表顺序：``{code}-N`` 按 N → 其余编码表 → ``own_node_sheets``（按登记顺序）→ 其余非编码表（附注）按表名。"""
    code = spec.code
    hit = re.match(rf"^{re.escape(code)}-(\d+)$", sheet)
    if hit:
        return (0, int(hit.group(1)), sheet)
    if _CODED_SHEET.match(sheet):
        return (1, 0, sheet)
    if sheet in spec.own_node_sheets:
        return (2, spec.own_node_sheets.index(sheet), sheet)
    return (3, 0, sheet)


def _canonical_sheets(spec: SubjectSpec, sheets: Iterable[str], present: frozenset[str] | None) -> list[str]:
    """元数据 sheets ∩ 实例可见表，再按共用登记归并；``present=None`` = 不过滤。

    ``own_node_sheets`` 内的表是页面自带页签、不在底稿页签清册里 ⇒ 视为始终可见（D2「截止测试」）。
    """
    shared: Mapping[str, str] = resolve(spec.shared_sheets) if spec.shared_sheets else {}
    out: list[str] = []
    for s in sheets:
        if present is not None and s not in present and s not in spec.own_node_sheets:
            continue
        canon = shared.get(s, s)
        if canon not in out:
            out.append(canon)
    return out


def _placement(spec: SubjectSpec, sheet: str) -> str:
    """所属节点：编码表与 ``own_node_sheets`` 内的表是自身；其余非编码表（附注两版）归到审定表 ``{code}-1``。"""
    return sheet if _CODED_SHEET.match(sheet) or sheet in spec.own_node_sheets else f"{spec.code}-1"


def _default_sheet_codes(code: str) -> Callable[[str], list[str]]:
    def codes_of(target: str) -> list[str]:
        from app.services.formula_management.wp_surfaced_presets import with_acnr_sheet_code

        return with_acnr_sheet_code(code, target)

    return codes_of


def stable_id(code: str, sheet: str, meta_id: str, instance_key: str | None = None) -> str:
    base = f"{code}:{sheet}:{meta_id}"
    return f"{base}:{instance_key}" if instance_key else base


def _entry(spec: SubjectSpec, meta: Mapping[str, Any], sheet: str, sheet_codes_of: Callable[[str], list[str]], *,
           instance_key: str | None = None, suffix: str | None = None,
           description: str | None = None, hint: Mapping[str, Any] | None = None) -> dict[str, Any]:
    target = _placement(spec, sheet)
    out: dict[str, Any] = {
        "id": stable_id(spec.code, sheet, meta["id"], instance_key), "readonly": True,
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
    if hint:
        out["value_hint"] = dict(hint)
    return out


def _plugins(spec: SubjectSpec) -> dict[str, ExpandPlugin]:
    plugins = (resolve(p) for p in spec.expand_plugins)
    return {p.name: p for p in plugins}


def _expand_one(spec: SubjectSpec, plugins: Mapping[str, ExpandPlugin], meta: Mapping[str, Any], sheet: str,
                snap: Snapshot, sheet_codes_of: Callable[[str], list[str]],
                ) -> list[tuple[dict[str, Any], str | None]]:
    """一条元数据在一张表上的展开：``[(条目, single 形状候选值键)]``。"""
    code = spec.code
    expand = meta.get("expand")
    if not expand:
        return [(_entry(spec, meta, sheet, sheet_codes_of), single_value_key(code, meta["id"], snap.wp_id, None))]
    plugin = plugins.get(expand)
    if plugin is None:
        raise ValueError(f"未知的展开方式 expand={expand!r}")
    return [(_entry(spec, meta, sheet, sheet_codes_of, instance_key=i.key, suffix=i.suffix, description=i.description,
                    hint=i.hint),
             single_value_key(code, meta["id"], snap.wp_id, i.key) if i.has_value else None)
            for i in plugin.instances(meta, sheet, snap)]


def _display_rank(spec: SubjectSpec, sheet: str, meta: Mapping[str, Any]) -> tuple:
    """表内显示顺序键：表 → 元数据 ``order``（未写 ⇒ 殿后，之间保持元数据顺序）。"""
    order = meta.get("order")
    return (_sheet_order(spec, sheet), order is None, order or 0)


def _plan(spec: SubjectSpec, meta_entries: Iterable[Mapping[str, Any]], snap: Snapshot,
          sheet_codes_of: Callable[[str], list[str]], *, ops: Ops | None = None,
          ) -> list[tuple[str, dict[str, Any], str | None, Mapping]]:
    """``[(表编码, 条目, 候选值键, 元数据)]``：表按 ``{code}-1…`` / 附注，表内按元数据 ``order``。

    sort 稳定 ⇒ 同一 ``order`` 保持元数据顺序；一条元数据展开出的多条共用同一排序键，整组落在该元数据的位置上。
    """
    ops = ops or default_ops(spec)
    plugins = _plugins(spec)
    planned: list[tuple[tuple, str, dict[str, Any], str | None, Mapping]] = []
    for meta in meta_entries:
        for sheet in ops.canonical_sheets(meta.get("sheets") or (), snap.sheets):
            try:
                pairs = _expand_one(spec, plugins, meta, sheet, snap, sheet_codes_of)
            except Exception as exc:  # noqa: BLE001 — 单条展开失败：该条回退为元数据原样
                logger.warning("%s 公式实例展开失败 wp=%s meta=%s: %s", spec.code, snap.wp_id, meta.get("id"), exc)
                pairs = [({**_entry(spec, meta, sheet, sheet_codes_of), "degraded": True}, None)]
            rank = _display_rank(spec, sheet, meta)
            planned.extend((rank, sheet, entry, key, meta) for entry, key in pairs)
    planned.sort(key=lambda p: p[0])
    return [(sheet, entry, key, meta) for _r, sheet, entry, key, meta in planned]


def candidate_value_keys(spec: SubjectSpec, meta_entries: Iterable[Mapping[str, Any]], snap: Snapshot, *,
                         ops: Ops | None = None) -> set[str]:
    """single 形状条目的候选值来源键（多段 / 逐行不在其中）。"""
    return {key for _s, _e, key, _m in _plan(spec, meta_entries, snap, lambda t: [t], ops=ops) if key}


def build_entries(spec: SubjectSpec, meta_entries: Iterable[Mapping[str, Any]], snap: Snapshot, *,
                  sheet_codes_of: Callable[[str], list[str]] | None = None,
                  ops: Ops | None = None) -> list[dict[str, Any]]:
    """元数据 × 实例快照 → 实例公式清单（纯函数）；回退条目不带值。"""
    out: list[dict[str, Any]] = []
    codes_of = sheet_codes_of or _default_sheet_codes(spec.code)
    for _sheet, entry, _key, meta in _plan(spec, meta_entries, snap, codes_of, ops=ops):
        if not entry.get("degraded"):
            attach_values(entry, spec.code, meta["id"], snap.wp_id, entry.get("instance_key"), snap.values,
                          name=meta["name"])
            attach_check(entry, spec.code, meta["id"], snap.checks, snap.checks_at)
            attach_hint(entry, spec.code, meta["id"], snap.wp_id, entry.get("instance_key"))
            health = snap.facts.get("source_health")
            if isinstance(health, Mapping):
                entry["source_health"] = dict(health)
        out.append(entry)
    return out


def static_entries(spec: SubjectSpec, meta_entries: Iterable[Mapping[str, Any]], *,
                   sheet_codes_of: Callable[[str], list[str]] | None = None,
                   ops: Ops | None = None) -> list[dict[str, Any]]:
    """元数据原样：不过滤表、不展开、不带值，排序同实例清单（开关关时的输出，不带 ``degraded``）。"""
    ops = ops or default_ops(spec)
    codes_of = sheet_codes_of or _default_sheet_codes(spec.code)
    planned: list[tuple[tuple, dict[str, Any]]] = []
    for meta in meta_entries:
        for sheet in ops.canonical_sheets(meta.get("sheets") or (), None):
            planned.append((_display_rank(spec, sheet, meta), _entry(spec, meta, sheet, codes_of)))
    planned.sort(key=lambda p: p[0])
    return [e for _r, e in planned]


def degraded_entries(spec: SubjectSpec, meta_entries: Iterable[Mapping[str, Any]], *,
                     sheet_codes_of: Callable[[str], list[str]] | None = None,
                     ops: Ops | None = None) -> list[dict[str, Any]]:
    """开关开但实例读取失败时的整份回退：:func:`static_entries` 每条加 ``degraded: true``。"""
    return [{**e, "degraded": True} for e in static_entries(spec, meta_entries, sheet_codes_of=sheet_codes_of, ops=ops)]


# ── 读库 ────────────────────────────────────────────────────────────────────────


async def manifest_sheet_codes(db, wp_id: Any, spec: SubjectSpec) -> frozenset[str]:
    """render-config 页签清册（只算身份、不跑渲染器）里的子表编码；一个都认不出 ⇒ 抛错（按读取失败处理）。"""
    from app.routers import wp_render_config

    resolver = resolve(spec.sheet_resolver)
    resp = await wp_render_config._get_render_config_impl(
        wp_id, None, db, SimpleNamespace(id=None), manifest_only=True,
    )
    names = [s.get("sheet_name") for s in (resp.get("sheets") or []) if isinstance(s, dict)]
    codes = frozenset(c for c in (resolver(n) for n in names) if c and c != "skip")
    if not any(_CODED_SHEET.match(c) for c in codes):
        raise LookupError(f"页签清册里没有可识别的 {spec.code} 子表（{len(names)} 个页签）")
    return codes


async def _read_wp_values(db, project_id: Any, year: int | None, wp_id: Any, *, code: str = "") -> dict[str, Any]:
    """这张底稿的全部值来源（``wp:{wp_id}:`` 前缀一次读，保存点内）；读取失败 ⇒ ``{}`` + warning。"""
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
        logger.warning("%s 公式中心值来源读取失败，条目不带当前值 wp=%s: %s", code, wp_id, exc)
        return {}
    return {r[0]: r[1] for r in rows}


#: 算「已完成」的运行状态（``RUN_STATUSES`` 去掉 running / failed；与 ``formula_push.owned_keys`` 同一口径）
_DONE_RUN_STATUSES = ("succeeded", "partial")
_CHECK_SCAN = 20


def _check_of(raw: Any) -> dict[str, Any]:
    """运行记录里的一项勾稽 → 兼容旧布尔结果与 rich ``not_executed``。"""
    status, ok, diff = raw.get("status"), raw.get("ok"), raw.get("diff")
    if status == "not_executed":
        reason_code = str(raw.get("reason_code") or "").strip()
        reason = str(raw.get("reason") or "").strip()
        if ok is not None or diff is not None or not reason_code or not reason:
            raise ValueError(f"数据不足勾稽结构异常: {raw!r}")
        return {"check_id": str(raw["check_id"]), "status": status, "ok": None, "diff": None,
                "reason_code": reason_code, "reason": reason, "message": str(raw.get("message") or "")}
    if status is not None or not isinstance(ok, bool) or not (
        diff is None or isinstance(diff, (int, float)) and not isinstance(diff, bool)
    ):
        raise ValueError(f"勾稽结果结构异常: {raw!r}")
    return {"check_id": str(raw["check_id"]), "ok": ok, "diff": diff,
            "message": str(raw.get("message") or "")}


async def _latest_checks(db, project_id: Any, year: int | None, code: str,
                         ) -> tuple[dict[str, Any], str | None] | None:
    """最近一次含本科目底稿的已完成推送运行里的勾稽结果：``({check_id: CheckResult}, 完成时间 ISO)``。

    只读已有运行记录，不触发刷新、不重算。最近 :data:`_CHECK_SCAN` 条已完成运行按完成时间倒序，取第一条
    ``detail.wp`` 含 ``code`` 的；该条没有 ``checks`` 键（旧记录）⇒ ``({}, 完成时间)``；没有这样的运行 ⇒
    ``({}, None)``。读取失败或 ``detail`` 结构异常 ⇒ None 并记 warning（调用方据此不带 ``check_status``）。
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
            if not any(isinstance(w, Mapping) and w.get("wp_code") == code for w in wps):
                continue
            at = finished_at.isoformat() if hasattr(finished_at, "isoformat") else str(finished_at)
            out: dict[str, Any] = {}
            for raw in detail.get("checks", ()):
                if raw.get("wp_code", code) == code:
                    check = _check_of(raw)
                    out.setdefault(check["check_id"], check)
            return out, at
    except Exception as exc:  # noqa: BLE001 — 只读展示：运行记录读不到 / 结构异常就不带勾稽状态
        logger.warning("%s 公式中心运行记录读取失败，条目不带勾稽状态 project=%s: %s", code, project_id, exc)
        return None
    return {}, None


async def _project_year(db, project_id: Any) -> int | None:
    import sqlalchemy as sa

    from app.models.core import Project

    async with db.begin_nested():
        year = (await db.execute(sa.select(Project.audit_year).where(Project.id == project_id))).scalar_one_or_none()
    return int(year) if year is not None else None


async def _read_sheets(db, spec: SubjectSpec, wp_id: Any, sheet_loader: SheetLoader | None) -> Iterable[str]:
    # 清册读取进保存点：读取抛错时只回滚保存点、异常照旧上抛（build_for_wp 回退 degraded），同一会话可继续查询
    async with db.begin_nested():
        if sheet_loader is not None:
            return await sheet_loader(db, wp_id)
        return await manifest_sheet_codes(db, wp_id, spec)


async def _load_facts(db, spec: SubjectSpec, wp_id: Any, project_id: Any,
                      meta: list[dict[str, Any]]) -> Mapping[str, Any]:
    if not spec.facts_loader:
        return {}
    return await resolve(spec.facts_loader)(db, wp_id, project_id, meta)


async def load_snapshot(db, spec: SubjectSpec, wp_id: Any, project_id: Any, meta: list[dict[str, Any]], *,
                        sheet_loader: SheetLoader | None = None, ops: Ops | None = None) -> Snapshot:
    """顺序：页签清册 → 实例事实 → 年度 → 值来源 → 运行记录（各步保存点见各函数）。"""
    ops = ops or default_ops(spec)
    sheets = await ops.read_sheets(db, wp_id, sheet_loader)
    facts = await ops.load_facts(db, wp_id, project_id, meta)
    year = await ops.project_year(db, project_id)
    values = await ops.read_values(db, project_id, year, wp_id)
    latest = await ops.latest_checks(db, project_id, year)
    checks, checks_at = latest if latest is not None else (None, None)
    return Snapshot(subject=spec.code, wp_id=str(wp_id), sheets=frozenset(sheets), facts=dict(facts),
                    values=values, checks=checks, checks_at=checks_at)


async def build_for_wp(db, spec: SubjectSpec, wp_id: Any, project_id: Any, *,
                       meta: list[dict[str, Any]] | None = None, sheet_loader: SheetLoader | None = None,
                       ops: Ops | None = None) -> list[dict[str, Any]]:
    """读这张底稿实例，返回实例公式清单；读取失败 ⇒ 元数据原样每条 ``degraded``（不抛错）。"""
    ops = ops or default_ops(spec)
    meta = meta if meta is not None else ops.load_meta()
    try:
        snap = await ops.load_snapshot(db, wp_id, project_id, meta, sheet_loader=sheet_loader)
    except Exception as exc:  # noqa: BLE001 — 公式中心只读展示，读不到实例就回退元数据原样
        logger.warning("%s 公式实例读取失败，回退元数据原样 wp=%s: %s", spec.code, wp_id, exc)
        return ops.degraded_entries(meta)
    return ops.build_entries(meta, snap)


async def surfaced(db, wp, spec: SubjectSpec, *, instance: bool, ops: Ops | None = None) -> list[dict[str, Any]]:
    """三级回退（R5.4）：元数据读不出 / 内容损坏 ⇒ ``[]``；开关关 ⇒ 元数据原样（不读库）；
    实例读不到或组装出错 ⇒ 元数据原样每条 ``degraded``。任何情况都不抛错。"""
    ops = ops or default_ops(spec)
    code, wp_id = spec.code, getattr(wp, "id", None)
    try:
        meta = ops.load_meta()
    except Exception as exc:  # noqa: BLE001 — 只读展示：生成物读不出就不出本科目条目
        logger.warning("%s 公式元数据读取失败，公式中心不出 %s 条目 wp=%s: %s", code, code, wp_id, exc)
        return []
    try:
        if not instance:
            return ops.static_entries(meta)
        try:
            return await ops.build_for_wp(db, wp_id, wp.project_id, meta_entries=meta)
        except Exception as exc:  # noqa: BLE001 — 组装出错：回退元数据原样（带 degraded）
            logger.warning("%s 实例公式清单组装失败，回退元数据原样 wp=%s: %s", code, wp_id, exc)
            return ops.degraded_entries(meta)
    except Exception as exc:  # noqa: BLE001 — 元数据内容损坏（字段缺失等），原样也组不出
        logger.warning("%s 公式元数据内容不可用，公式中心不出 %s 条目 wp=%s: %s", code, code, wp_id, exc)
        return []


def default_ops(spec: SubjectSpec) -> Ops:
    """通用实现绑定到科目。"""
    def _build_for_wp(db, wp_id, project_id, *, meta_entries=None, sheet_loader=None):
        return build_for_wp(db, spec, wp_id, project_id, meta=meta_entries, sheet_loader=sheet_loader)

    return Ops(
        canonical_sheets=lambda sheets, present: _canonical_sheets(spec, sheets, present),
        load_meta=lambda: load_meta(meta_path(spec.code)),
        load_snapshot=lambda db, wp_id, project_id, meta, *, sheet_loader=None: load_snapshot(
            db, spec, wp_id, project_id, meta, sheet_loader=sheet_loader),
        build_entries=lambda meta, snap: build_entries(spec, meta, snap),
        static_entries=lambda meta: static_entries(spec, meta),
        degraded_entries=lambda meta: degraded_entries(spec, meta),
        build_for_wp=_build_for_wp,
        read_sheets=lambda db, wp_id, loader: _read_sheets(db, spec, wp_id, loader),
        load_facts=lambda db, wp_id, project_id, meta: _load_facts(db, spec, wp_id, project_id, meta),
        project_year=_project_year,
        read_values=lambda db, project_id, year, wp_id: _read_wp_values(db, project_id, year, wp_id, code=spec.code),
        latest_checks=lambda db, project_id, year: _latest_checks(db, project_id, year, spec.code),
    )


def ops_for(spec: SubjectSpec) -> Ops:
    """科目定义模块（``sheet_resolver`` 所在模块）导出 ``instance_ops()`` 时用它，否则用通用实现。"""
    module = importlib.import_module(spec.sheet_resolver.partition(":")[0])
    factory = getattr(module, "instance_ops", None)
    return factory() if callable(factory) else default_ops(spec)


async def surfaced_for_wp(db, wp, subject: str) -> list[dict[str, Any]]:
    """``wp_formula._build_surfaced_formulas`` 的接线入口（``subject in META_SUBJECTS``）。"""
    spec = SUBJECTS[subject]
    try:
        ops = ops_for(spec)
    except Exception as exc:  # noqa: BLE001 — 登记路径写错：按读取失败处理（守卫 test_formula_subjects_registry 打红）
        logger.warning("%s 科目定义模块加载失败，公式中心不出 %s 条目: %s", subject, subject, exc)
        return []
    return await surfaced(db, wp, spec, instance=instance_on(subject), ops=ops)
