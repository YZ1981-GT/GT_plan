"""D~N 底稿明细表 → 审定表行关联（spec formula-hub-data-chain-closure R5）。

按注册表 ``backend/data/wp_table_linkage.json`` 逐码执行：

1. 读明细行清单（``checklist_responses.remark`` JSON 数组），按分组字段（经归一化器）分组求和，
   金额字段按候选顺序取第一个出现在行里的字段（新旧两种行结构并存）；
2. 每个审定块：缺少的分组补行（动态行，``rowId = 前缀 + 分组``）；有数据的行不删；
   每行写明细合计（``detailAudited`` / ``detailUnadjusted`` / ``detailBegin``）、差额 ``detailDiff`` 与
   ``detailMissing``（明细里已没有该分组）；行全空（与前端 ``rowEmpty`` 同判据）时才按 ``fill_empty`` 补值，
   再按 ``derive`` 重算审定数。未审数 / 调整 / 人工值不覆盖；
3. 内容不变不写；写入走底稿条目 CAS 写入方（与公式推送同一个 adapter），并记 ``wp`` 域来源。

前端只读这些字段做展示，不再自行写回（避免前后端互相覆盖）。
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from collections import defaultdict
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

REGISTRY_PATH = Path(__file__).resolve().parents[3] / "data" / "wp_table_linkage.json"
DETAIL_FIELDS = ("detailAudited", "detailUnadjusted", "detailBegin", "detailDiff", "detailMissing")
_SKIP_NAMES = frozenset({"合计", "小计"})


# ── 归一化器（与前端同口径；改动须同步前端并跑对拍用例） ─────────────────────────

_FA_CATEGORIES = ("房屋及建筑物", "机器设备", "运输设备", "办公设备", "其他设备")


def _classify_fa(text: str) -> str | None:
    """同 ``h1CategoryClassify.classifyFaCategory``。"""
    s = re.sub(r"\s+", "", text or "")
    if not s:
        return None
    if re.search(r"房屋|建筑|厂房|仓库|构筑物|不动产|房产|土地", s):
        return "房屋及建筑物"
    if re.search(r"运输|车辆|汽车|客车|货车|专用车|挂车|叉车|拖拉机|船舶|飞机|机动车", s):
        return "运输设备"
    if re.search(r"办公|电子设备|电脑|计算机|打印|复印|服务器|网络|监控|摄像|空调|家具|器具", s):
        return "办公设备"
    if (re.search(r"机器|机械|生产|生产线|流水线|机组|专用设备|通用设备|锅炉|电机|装置|仪器|仪表", s)
            and not re.search(r"办公|电子|运输", s)):
        return "机器设备"
    if re.search(r"其他|未分类|低值", s):
        return "其他设备"
    if re.search(r"设备|机床|工具", s):
        return "机器设备"
    return None


def normalize_fa_category(name: Any) -> str:
    """同 ``h1CategoryClassify.normalizeFaCategory``。"""
    n = str(name or "").strip()
    if n == "电子设备":
        return "办公设备"
    if n in ("其他", "未分类"):
        return "其他设备"
    hit = _classify_fa(n)
    if hit:
        return hit
    return n or "其他设备"


NORMALIZERS = {"fa_category": normalize_fa_category, "identity": lambda v: str(v or "").strip()}

#: 结构与通用「分组求和」不同的科目走专用处理器（登记 ``"handler"``；模块按需导入）。
#: 处理器签名 ``(db, project_id, year, wp_id, *, triggered_by) -> 结果 dict``。
HANDLERS: dict[str, str] = {"d1_adjudication": "app.services.formula_hub.linkage_d1:link_d1",
                            "d2_adjudication": "app.services.formula_hub.linkage_d2:link_d2",
                            "d3_adjudication": "app.services.formula_hub.linkage_d3:link_d3",
                            "d4_adjudication": "app.services.formula_hub.linkage_d4:link_d4",
                            "d5_adjudication": "app.services.formula_hub.linkage_d5:link_d5",
                            "d6_adjudication": "app.services.formula_hub.linkage_d6:link_d6",
                            "d7_adjudication": "app.services.formula_hub.linkage_d7:link_d7"}


def detail_items(entry: Mapping[str, Any]) -> list[str]:
    """登记项的明细条目键（通用项 ``detail.item_id``；处理器项 ``detail_items``）。"""
    return list(entry["detail_items"]) if "handler" in entry else [entry["detail"]["item_id"]]


def audited_items(entry: Mapping[str, Any]) -> list[str]:
    return list(entry["audited_items"]) if "handler" in entry else [b["item_id"] for b in entry["blocks"]]


def _handler(name: str):
    import importlib

    module, _, attr = HANDLERS[name].partition(":")
    return getattr(importlib.import_module(module), attr)


# ── 注册表 ──────────────────────────────────────────────────────────────────


@lru_cache(maxsize=1)
def load_registry() -> dict[str, dict[str, Any]]:
    data = json.loads(REGISTRY_PATH.read_bytes())
    entries: dict[str, dict[str, Any]] = {}
    for entry in data.get("entries") or []:
        code = str(entry["wp_code"])
        if code in entries:
            raise ValueError(f"关联注册表重复登记 {code}")
        if "handler" in entry:
            if entry["handler"] not in HANDLERS:
                raise ValueError(f"{code}: 未知关联处理器 {entry['handler']}")
            entries[code] = entry
            continue
        if entry["detail"].get("normalizer", "identity") not in NORMALIZERS:
            raise ValueError(f"{code}: 未知归一化器 {entry['detail'].get('normalizer')}")
        block_items = {b["item_id"] for b in entry["blocks"]}
        for prefix, cfg in ((entry.get("adjustment_push") or {}).get("accounts") or {}).items():
            if cfg.get("item_id") not in block_items or cfg.get("direction") not in ("debit", "credit"):
                raise ValueError(f"{code}: 调整推送 {prefix} 指向的审定表块 / 方向不合法")
            if cfg["item_id"] not in entry["adjustment_push"].get("row_id_prefix", {}):
                raise ValueError(f"{code}: 调整推送缺 {cfg['item_id']} 的插行编号前缀")
        entries[code] = entry
    return entries


def linked_codes() -> tuple[str, ...]:
    return tuple(sorted(load_registry()))


# ── 纯计算 ──────────────────────────────────────────────────────────────────


def _num(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if number == number else 0.0  # NaN → 0


def _r2(value: float) -> float:
    return round(value + 0.0, 2)


def _parse_rows(raw: Any) -> list[dict[str, Any]] | None:
    if raw is None or raw == "":
        return None
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return None
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else None


def _pick(row: Mapping[str, Any], candidates: list[str]) -> float:
    for name in candidates:
        if name in row and row.get(name) not in (None, ""):
            return _num(row.get(name))
    return 0.0


def detail_group(entry: Mapping[str, Any], row: Mapping[str, Any]) -> str:
    """明细行的分组：``group_field``（及 ``group_fallback_fields``）第一个非空值经归一化；都空取 ``group_default``。"""
    detail = entry["detail"]
    normalize = NORMALIZERS[detail.get("normalizer", "identity")]
    for name in (detail["group_field"], *detail.get("group_fallback_fields", ())):
        raw = row.get(name)
        if raw not in (None, "") and str(raw).strip():
            return normalize(raw)
    return normalize(detail.get("group_default", ""))


def group_detail(entry: Mapping[str, Any], detail_rows: list[dict[str, Any]], block: Mapping[str, Any]):
    """``{分组: {sum_name: 金额}}`` 与 ``{分组: [明细行]}``（跳过合计 / 小计行）。"""
    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    members: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in detail_rows:
        if row.get("isSubtotal") or row.get("isTotal") or str(row.get("name") or "").strip() in _SKIP_NAMES:
            continue
        group = detail_group(entry, row)
        members[group].append(row)
        for name, candidates in block["sums"].items():
            sums[group][name] += _pick(row, candidates)
    return {g: {k: _r2(v) for k, v in s.items()} for g, s in sums.items()}, members


def link_block(entry: Mapping[str, Any], block: Mapping[str, Any], audited_rows: list[dict[str, Any]] | None,
               detail_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """返回 ``(新的审定行清单, 分组明细)``；不改入参。"""
    normalize = NORMALIZERS[entry["detail"].get("normalizer", "identity")]
    sums, members = group_detail(entry, detail_rows, block)
    # 前端存了小计行的块（如 I1）原样保留小计行；新分组插在第一行小计之前
    rows = [dict(r) for r in (audited_rows or [])]
    present = {normalize(r.get("category")) for r in rows if not r.get("isSubtotal")}
    first_subtotal = next((i for i, r in enumerate(rows) if r.get("isSubtotal")), len(rows))
    added: list[dict[str, Any]] = []
    for group in sums:  # 动态行：明细里有、审定表没有的分组补行（按明细出现顺序）
        if group not in present:
            added.append({**entry["row_template"], "rowId": f"{block['row_id_prefix']}{group}", "category": group})
            present.add(group)
    rows[first_subtotal:first_subtotal] = added
    empty_fields = entry.get("empty_fields") or []
    derive = entry.get("derive") or {}
    for row in rows:
        if row.get("isSubtotal"):
            continue
        group = normalize(row.get("category"))
        hit = sums.get(group)
        if hit is None:
            for name in block["sums"]:
                row[name] = 0.0
            row["detailMissing"] = True
            row.pop("detailDiff", None)
            continue
        row["detailMissing"] = False
        for name, value in hit.items():
            row[name] = value
        if all(_num(row.get(f)) == 0 for f in empty_fields):
            for target, source in (block.get("fill_empty") or {}).items():
                row[target] = hit.get(source, 0.0)
        for target, parts in derive.items():
            row[target] = _r2(sum(_num(row.get(p)) for p in parts))
        if "detailAudited" in hit:
            row["detailDiff"] = _r2(_num(row.get("audited")) - hit["detailAudited"])
    return rows, members


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ── 执行 ────────────────────────────────────────────────────────────────────


async def _workpaper_id(db: AsyncSession, project_id: uuid.UUID, wp_code: str) -> uuid.UUID | None:
    from app.services.formula_push.engine import _find_workpapers

    papers = await _find_workpapers(db, project_id, wp_code)
    return papers[0].id if papers else None


async def link_workpaper(
    db: AsyncSession, project_id: uuid.UUID, year: int, wp_code: str, *,
    wp_id: uuid.UUID | None = None, triggered_by: uuid.UUID | None = None,
) -> dict[str, Any]:
    """关联一张底稿；返回 ``{wp_code, status, written[], added_rows, reason?}``。"""
    from app.services.formula_push.engine import _read_entries
    from app.services.formula_runtime.adapters.workpaper import (
        RAW_CELL, VersionConflict, WorkpaperMutationAdapter, _version_from_timestamp,
    )
    from app.services.formula_runtime.contracts import CanonicalFormulaTarget, FormulaMutation

    entry = load_registry().get(wp_code)
    if entry is None:
        return {"wp_code": wp_code, "status": "skipped", "reason": "未登记关联"}
    wp_id = wp_id or await _workpaper_id(db, project_id, wp_code)
    if wp_id is None:
        return {"wp_code": wp_code, "status": "skipped", "reason": "项目没有该底稿"}
    if "handler" in entry:
        return _with_wp(await _handler(entry["handler"])(db, project_id, year, wp_id, triggered_by=triggered_by),
                        wp_id)
    snapshot = await _read_entries(db, wp_id, wp_code)
    detail = _parse_rows(snapshot.get(entry["detail"]["item_id"], (None, None))[0])
    if not detail:
        return {"wp_code": wp_code, "status": "skipped", "reason": "明细表还没有行"}
    mutations, records, added = [], [], 0
    from app.services.formula_hub import adjustment_push

    befores = {b["item_id"]: _parse_rows(snapshot.get(b["item_id"], (None, None))[0]) for b in entry["blocks"]}
    first = {b["item_id"]: link_block(entry, b, befores[b["item_id"]], detail)[0] for b in entry["blocks"]}
    # 关联后再把已审批调整按类别维度推到审定表行（缺行插行），推过的块再关联一次补齐明细合计 / 差异 / 审定数
    adjustment_results, ledger_after, adjusted = await _push_adjustments(
        db, project_id, year, wp_code, entry, snapshot, first)
    linked: dict[str, tuple[list[dict[str, Any]] | None, list[dict[str, Any]], Any]] = {}
    for block in entry["blocks"]:
        item = block["item_id"]
        new_rows, members = link_block(entry, block, adjusted.get(item, first[item]), detail)
        linked[item] = (befores[item], new_rows, members)

    def mutation(item: str, after: str) -> FormulaMutation:
        before_raw, version = snapshot.get(item, (None, _version_from_timestamp(None)))
        target = CanonicalFormulaTarget(
            domain="workpaper", project_id=project_id, year=year, addr_id=f"{wp_code}/*/{item}",
            locator={"wp_id": str(wp_id), "item": item, "cell": RAW_CELL, "storage_field": "remark"}, wp_id=wp_id,
        )
        return FormulaMutation(target=target, before_value=before_raw, after_value=after, expected_version=version)

    for block in entry["blocks"]:
        item = block["item_id"]
        before, new_rows, members = linked[item]
        added += len(new_rows) - len(before or [])
        records.extend(_provenance_records(wp_id, item, entry, block, new_rows, members))
        if before is not None and _canonical(before) == _canonical(new_rows):
            continue
        mutations.append(mutation(item, json.dumps(new_rows, ensure_ascii=False)))
    if ledger_after is not None:
        mutations.append(mutation(adjustment_push.ledger_item(wp_code), ledger_after))
    if mutations:
        savepoint = await db.begin_nested()
        try:
            await WorkpaperMutationAdapter(db).apply_many(mutations)
        except VersionConflict as exc:
            await savepoint.rollback()
            return {"wp_code": wp_code, "status": "conflict",
                    "reason": f"条目 {exc.target.locator.get('item')} 刚被其他人修改，下次刷新再关联"}
        except BaseException:
            await savepoint.rollback()
            raise
        await savepoint.commit()
    await _save_provenance(db, project_id, year, wp_code, records, triggered_by,
                           prefixes=[f"wp:{wp_id}:{item}:" for item in linked])
    return _with_wp({"wp_code": wp_code, "status": "linked" if mutations else "unchanged",
                     "written": [m.target.locator["item"] for m in mutations], "added_rows": max(added, 0),
                     **({"adjustments": adjustment_results} if adjustment_results else {})}, wp_id)


def _with_wp(result: dict[str, Any], wp_id: uuid.UUID) -> dict[str, Any]:
    """写了底稿条目的结果带上底稿 id（提交后据此通知开着该底稿的页面）。"""
    if result.get("written"):
        result["wp_id"] = str(wp_id)
    return result


def broadcast_linked(project_id: Any, year: int, results: list[dict[str, Any]] | None, *, source: str) -> dict | None:
    """关联 / 调整带入**提交后**发 ``formula.pushed``（与公式推送同一事件）：开着这些底稿的页面提示「后台已更新」，
    用户点了才载入（不静默替换正在编辑的内容；页面拿旧版本保存会被 CAS 拒）。没写任何页面条目不发 —— 四表种子记录
    ``*-seed-meta`` 只给后端判断「明细有没有人改过」、页面不显示：只写了它不提示（2026-12-10 浏览器实测：打开 D4 页
    自动保存触发关联、只补写 ``D4-2-seed-meta``，页面却提示「后台已更新 1 项」）。"""
    def visible(result: dict[str, Any]) -> list[str]:
        return [str(i) for i in result.get("written") or [] if not str(i).endswith("-seed-meta")]

    shown = [r for r in results or [] if r and r.get("wp_id") and visible(r)]
    wp_ids = sorted({str(r["wp_id"]) for r in shown})
    if not wp_ids:
        return None
    items = sorted({i for r in shown for i in visible(r)})
    payload = {"project_id": str(project_id), "year": int(year), "run_id": None, "dry_run": False,
               "wp_ids": wp_ids, "changed_items": items, "stages": ["linkage"], "note_sections": [],
               "written_count": len(items), "source": source}
    try:
        from app.services.event_bus import event_bus

        event_bus.broadcast_raw("formula.pushed", payload)
    except Exception:  # noqa: BLE001 —— 通知失败不影响已提交的写入
        logger.warning("底稿关联：SSE 通知失败 project=%s", project_id, exc_info=True)
    return payload


async def _push_adjustments(db, project_id, year, wp_code, entry, snapshot, befores) -> tuple[list[dict], str | None, dict]:
    """登记了 ``adjustment_push`` 的底稿：已审批调整按类别维度推到审定表行（缺行插行）。

    返回 ``(逐组结果, 新台账或 None, {审定表块: 推送后的行}（只含改了的块）)``。
    """
    push = entry.get("adjustment_push")
    if not push:
        return [], None, {}
    from app.services.formula_hub import adjustment_push
    from app.services.formula_hub import d1_adjustment_bringin as loader

    groups: dict[str, list[dict[str, Any]]] = {}
    for prefix in push.get("accounts") or {}:
        try:
            async with db.begin_nested():  # 读失败不让 PG 事务 aborted；读不到就整步不做（按空算会冲回已带入的）
                groups[prefix] = await loader.load_approved_groups(db, project_id, year, prefix)
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s 读取已审批调整（%s）失败，本次不带入: %s", wp_code, prefix, exc)
            return [{"status": "skipped", "reason": "读取已审批调整分录失败（已记日志），本次不带入"}], None, {}
    normalize = NORMALIZERS[entry["detail"].get("normalizer", "identity")]
    changed, ledger_after, results = adjustment_push.plan(
        entry, {item: rows or [] for item, rows in befores.items()},
        snapshot.get(adjustment_push.ledger_item(wp_code), (None, None))[0], groups, normalize)
    return results, ledger_after, changed


def _provenance_records(wp_id, item, entry, block, rows, members):
    out = []
    normalize = NORMALIZERS[entry["detail"].get("normalizer", "identity")]
    detail_item = entry["detail"]["item_id"]
    for row in rows:
        group = normalize(row.get("category"))
        if row.get("isSubtotal") or row.get("detailMissing"):
            continue
        inputs = [
            {"kind": "WP_ROW", "key": str(m.get("name") or m.get("category") or m.get("rowId") or "")[:500] or "明细行",
             "value": {k: _pick(m, c) for k, c in block["sums"].items()},
             "source_ref": f"wp:{wp_id}:{detail_item}:{m.get('rowId')}:row" if m.get("rowId") else f"wp:{wp_id}:{detail_item}"}
            for m in members.get(group, [])
        ]
        out.append((f"wp:{wp_id}:{item}:{row.get('rowId')}:detailAudited", row.get("detailAudited"), inputs, group))
    return out


async def _save_provenance(db, project_id, year, wp_code, records, triggered_by, *, prefixes=()) -> None:
    """``prefixes``：本次关联过的审定表块（``wp:{wp}:{条目}:``），其中本次不再产生的旧行（调整撤回后删掉的插行等）一并删。"""
    from app.services.formula_hub.value_provenance import (
        _create_run, _existing, build_record, prune_wp_values, upsert_values,
    )
    from app.services.formula_provenance import definition_identity

    try:
        async with db.begin_nested():
            await prune_wp_values(db, project_id, year, prefixes, {r[0] for r in records})
    except Exception as exc:  # noqa: BLE001 —— 来源清理失败不影响关联写入
        logger.warning("底稿关联旧来源清理失败 %s: %s", wp_code, exc)
    if not records:
        return
    try:
        async with db.begin_nested():
            identity = definition_identity(
                version=1, layer="system", kind="wp_linkage", source_id=f"wp_table_linkage:{wp_code}",
                snapshot={"wp_code": wp_code, "rule": "审定表分组行明细合计 = 明细表同分组行金额之和"},
            )
            prior = await _existing(db, project_id, year, [r[0] for r in records])
            run_id = await _create_run(db, project_id, year, "wp", "table_linkage", triggered_by,
                                       {"wp_code": wp_code, "rows": len(records)})
            built = [build_record(key, "detailAudited", value, inputs, prior.get(key), run_id=run_id,
                                  computed_by=triggered_by, domain="wp", identity=identity)
                     for key, value, inputs, _group in records]
            await upsert_values(db, project_id, year, run_id, built)
    except Exception as exc:  # noqa: BLE001 —— 来源记录失败不影响关联写入
        logger.warning("底稿关联来源记录失败 %s: %s", wp_code, exc)


async def run_linkage(
    db: AsyncSession, project_id: uuid.UUID, year: int, *, codes: list[str] | None = None,
    triggered_by: uuid.UUID | None = None,
) -> dict[str, Any]:
    results = []
    for code in codes or linked_codes():
        try:
            results.append(await link_workpaper(db, project_id, year, code, triggered_by=triggered_by))
        except Exception as exc:  # noqa: BLE001 —— 单码失败不影响其他码
            logger.exception("底稿关联失败 %s", code)
            results.append({"wp_code": code, "status": "failed", "reason": f"{type(exc).__name__}：{str(exc)[:200]}"})
    counts: dict[str, int] = defaultdict(int)
    for r in results:
        counts[r["status"]] += 1
    return {"linked_codes": len(results), "counts": dict(counts), "results": results}


async def _host_wp_id(wp_code: str, wp_id: Any) -> Any:
    """子编码底稿（D2-6、H1-3 …）保存后的关联与值来源一律落到科目主底稿（spec trim-review-followup-closure R4.1）。

    原先 ``code`` 取了科目编码、``wp_id`` 却用子底稿自己的 ⇒ 明细种子、审定表关联、值来源写进子底稿（安徽 H1-3、
    华氏 D2-6 的分叉数据即此来源），而页面打开子底稿已转到主底稿，这些数据没人看得到。编码不带「-」不查库。
    """
    if "-" not in wp_code or not wp_id:
        return wp_id
    from app.core.database import async_session
    from app.services.wp_account_host import host_workpaper_id

    try:
        async with async_session() as db:
            host = await host_workpaper_id(db, wp_id)
    except Exception:  # noqa: BLE001 —— 查不到按原底稿关联（旧行为），只记日志
        logger.exception("子底稿解析科目主底稿失败 wp=%s", wp_id)
        return wp_id
    if host is None:
        return wp_id
    return host if isinstance(wp_id, uuid.UUID) else str(host)


async def on_workpaper_saved(payload: Any) -> None:
    """明细表保存后关联本底稿（R5.3）；只处理已登记的码，失败只记日志。"""
    extra = getattr(payload, "extra", None) or {}
    project_id, year = getattr(payload, "project_id", None), getattr(payload, "year", None)
    code = str(extra.get("wp_code") or "").split("-")[0].strip().upper()
    wp_id = await _host_wp_id(str(extra.get("wp_code") or "").strip().upper(), extra.get("wp_id"))
    if code == "E1" and project_id and year and wp_id:
        # checklist 保存端已同步成功时不重复生成；失败 / 旧调用方仍由事件兜底。
        if extra.get("e1_sources_synced"):
            return
        # E1 不在关联注册表里（无审定表行同步），保存后只记检查表派生值的来源
        from app.services.formula_hub.linkage_e1 import on_e1_saved

        await on_e1_saved(project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    from app.services.formula_hub.f_cycle_registry import f_codes

    if code in f_codes() and project_id and year and wp_id:
        # F 循环同 E1：不在关联注册表里，保存后只记检查表派生值来源
        from app.services.formula_hub.linkage_fcycle import on_f_saved

        await on_f_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    from app.services.formula_hub.h_cycle_registry import h_codes

    if code in h_codes() and project_id and year and wp_id:
        # H 循环同 F 循环：H2~H10 不在关联注册表里，保存后只记审定表来源（H1 走既有登记、H7 未实现）
        from app.services.formula_hub.linkage_hcycle import on_h_saved

        await on_h_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    from app.services.formula_hub.g_cycle_registry import g_codes

    if code in g_codes() and project_id and year and wp_id:
        # G 循环同 F 循环：G 系不在关联注册表里，保存后只记审定结论键来源（G1/G6 写入方有意不登记）
        from app.services.formula_hub.linkage_gcyc import on_g_saved

        await on_g_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    from app.services.formula_hub.i_cycle_registry import i_codes

    if code in i_codes() and project_id and year and wp_id:
        # I 循环同 F 循环：I2~I6 不在关联注册表里，保存后只记审定表 / 检查表值来源。
        # 🔴 I1 例外：它同时在 wp_table_linkage.json（路径 A 审定表行同步）⇒ 记完来源后必须继续
        #    往下走注册表分支，不能 return（否则丢掉 I1 的路径 A 同步）。
        from app.services.formula_hub.linkage_i import on_i_saved

        await on_i_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        if code not in load_registry():
            return
    from app.services.formula_hub.jk_cycle_registry import jk_codes

    if code in jk_codes() and project_id and year and wp_id:
        # J/K 循环同 F 循环：J1/J2/K1~K13 不在关联注册表里，保存后只记审定表 / 检查表值来源
        from app.services.formula_hub.linkage_jk import on_jk_saved

        await on_jk_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    from app.services.formula_hub.l_cycle_registry import l_codes

    if code in l_codes() and project_id and year and wp_id:
        # L 循环同 F 循环：L1~L8 不在关联注册表里，保存后只记审定表 / 检查表值来源
        from app.services.formula_hub.linkage_l import on_l_saved

        await on_l_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    from app.services.formula_hub.mn_cycle_registry import mn_codes

    if code in mn_codes() and project_id and year and wp_id:
        # M/N 循环同 F 循环：M1~M10/N1~N5 不在关联注册表里，保存后只记审定表 / 检查表值来源
        from app.services.formula_hub.linkage_mn import on_mn_saved

        await on_mn_saved(code, project_id, int(year), wp_id, getattr(payload, "actor_id", None))
        return
    if not project_id or not year or code not in load_registry() or not wp_id:
        return
    from app.core.database import async_session

    try:
        async with async_session() as db:
            result = await link_workpaper(db, project_id, int(year), code, wp_id=uuid.UUID(str(wp_id)),
                                          triggered_by=getattr(payload, "actor_id", None))
            await db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("底稿保存后关联失败 project=%s wp=%s", project_id, wp_id)
        return
    broadcast_linked(project_id, int(year), [result], source="workpaper_saved")
    await _refresh_notes_if_linked(payload, [result], "WORKPAPER_SAVED")


async def _refresh_notes_if_linked(payload: Any, results: list[dict[str, Any]], source_event: str) -> None:
    """关联写了审定表 ⇒ 附注跟着刷新（审定表 → 披露子表 → 附注）；否则什么都不做。"""
    if not any((r or {}).get("status") == "linked" for r in results):
        return
    from app.services.formula_push.triggers import _as_uuid, enqueue_note_refresh

    await enqueue_note_refresh(_as_uuid(payload.project_id), int(payload.year),
                               actor_id=_as_uuid(getattr(payload, "actor_id", None)), source_event=source_event)


#: 会把已审批调整带入审定表的科目 → 原值科目标准码前缀（调整审批 / 撤回时只重关联这些码）
ADJUSTMENT_LINKED: dict[str, tuple[str, ...]] = {"D1": ("1121",), "D2": ("1122", "1231-02"), "D3": ("2203",),
                                                 "D4": ("6001", "6051"), "D5": ("1124",),
                                                 "D6": ("1141", "1142", "1231-05"), "D7": ("2205",)}


def adjustment_linked() -> dict[str, tuple[str, ...]]:
    """调整审批 / 撤回要重关联的底稿 → 科目前缀：处理器底稿（D1 / D2）+ 登记了 ``adjustment_push`` 的通用关联底稿。"""
    out = dict(ADJUSTMENT_LINKED)
    for code, entry in load_registry().items():
        push = entry.get("adjustment_push")
        if push:
            out[code] = tuple(push.get("accounts") or ())
    return out


async def on_adjustment_changed(payload: Any) -> None:
    """调整分录审批通过 / 撤回复核：命中科目的底稿重新关联（审定表 AJE / RJE 跟着变）；失败只记日志。"""
    project_id, year = getattr(payload, "project_id", None), getattr(payload, "year", None)
    if not project_id or not year:
        return
    extra = getattr(payload, "extra", None) or {}
    touched = [str(c) for c in (getattr(payload, "account_codes", None) or extra.get("account_codes") or [])]
    codes = [code for code, prefixes in adjustment_linked().items()
             if code in load_registry() and (not touched or any(t.startswith(p) for t in touched for p in prefixes))]
    if not codes:
        return
    from app.core.database import async_session

    try:
        async with async_session() as db:
            outcome = await run_linkage(db, project_id, int(year), codes=codes,
                                        triggered_by=getattr(payload, "actor_id", None))
            await db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("调整变化后关联失败 project=%s codes=%s", project_id, codes)
        return
    broadcast_linked(project_id, int(year), outcome.get("results"), source="adjustment_changed")
    await _refresh_notes_if_linked(payload, outcome.get("results") or [], "ADJUSTMENT_CHANGED")


_REGISTERED: set[int] = set()


def register_linkage_handlers(event_bus: Any) -> None:
    from app.models.audit_platform_schemas import EventType

    if id(event_bus) in _REGISTERED:
        return
    event_bus.subscribe(EventType.WORKPAPER_SAVED, on_workpaper_saved)
    for event in (EventType.ADJUSTMENT_APPROVED, EventType.ADJUSTMENT_REVIEW_REVOKED):
        event_bus.subscribe(event, on_adjustment_changed)
    _REGISTERED.add(id(event_bus))
