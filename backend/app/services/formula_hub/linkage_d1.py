"""D1 应收票据：明细表 → 审定表关联的后端实现（spec formula-hub-data-chain-closure R5，D 循环第 1 个科目）。

前端 D1-1 审定表本来就有完整的跨表关联（``d1AdjudicationModel.ts``）：

* 原值区 ← D1-2 原值明细（``D1-cat-rows``，按票据种类；动态种类各成一行）；
* 坏账区 ← D1-4「按票据种类小计」= D1-4 明细行按票据种类求和（:func:`derive_note_type_rows`；模板 R23/R24
  是录入格，平台改为推导，结果仍落 ``D1-bd-notetype-rows`` 供 OO 静态区读取）；
* 关联值物化进审定表行数组 ``D1-adj-rows``（``stored`` + ``derivedSnapshot``），按逐格四态
  判断是否被人工覆盖：未覆盖的格（S1 / S3）跟随明细，覆盖的格（S2 / S4）只推快照、不改值。
  例外（D-3，2026-12-15 用户拍板）：有明细的种类（:func:`detail_slugs`）未审数两格一律跟随明细，原人工值记进
  行上的 ``replacedManual`` 保留可查，关联结果 ``notices`` 提示一次；人工只能改审计调整 / 重分类调整两列。

但这段同步（``syncD1DerivedIntoRows``）只在浏览器打开 D1-1 时运行；不打开页面，库里的审定表
不跟明细表走。本模块逐函数移植这段同步，由中枢「底稿表间关联」步骤与 D1 保存事件在后端执行。
两侧口径由夹具 ``backend/tests/fixtures/d1_adjudication_sync_parity.json`` 对拍（前端 vitest 用真函数
生成，后端 pytest 断言逐值相等）：**改任一侧，另一侧必红**。

另：D1-2 / D1-4 的四表种子在渲染时只临时注入（``d1_detail_seed``），不打开页面就不落库，明细为空。
:func:`link_d1` 在条目**不存在**时把同一份种子落库（已有条目一律不动，与 E1 明细归集同规则）。
"""
from __future__ import annotations

import json
import math
import re
import uuid
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import js_json_number, js_number, js_number_to_string

ADJ_ROWS_KEY = "D1-adj-rows"
CAT_ROWS_KEY = "D1-cat-rows"
BD_NOTETYPE_KEY = "D1-bd-notetype-rows"
ADJ_PREFIX = "D1-adj"
#: per-cell 键后缀 → D1PeriodAmounts 键（``D1_ADJ_VALUE_FIELD_MAP``，顺序即序列化顺序）
VALUE_FIELD_MAP: tuple[tuple[str, str], ...] = (
    ("prior-unadj", "priorUnadjusted"),
    ("prior-aje", "priorAje"),
    ("prior-rje", "priorRje"),
    ("current-unadj", "currentUnadjusted"),
    ("current-aje", "currentAje"),
    ("current-rje", "currentRje"),
)
VALUE_FIELDS: tuple[str, ...] = tuple(f for f, _ in VALUE_FIELD_MAP)
EDITABLE_SECTIONS: tuple[str, ...] = ("gross", "bd")
FIXED_CATEGORIES: tuple[dict[str, Any], ...] = (
    {"slug": "bank", "label": "银行承兑汇票", "isFixed": True, "rowId": "fixed-bank"},
    {"slug": "commercial", "label": "商业承兑汇票", "isFixed": True, "rowId": "fixed-commercial"},
)
TOLERANCE = 0.005
#: 未审数两格（D-3）：有明细的票据种类一律跟随明细（原值 ← D1-2、坏账 ← D1-4），不接受人工覆盖；人工只能改调整两列
UNADJ_FIELDS: frozenset[str] = frozenset({"prior-unadj", "current-unadj"})
#: 行对象里被「跟随明细」替换掉的人工未审数 ``{字段: 旧值}``（调整前旧值，保留可查；前端同名键）
REPLACED_KEY = "replacedManual"
_MISSING = object()
_STRUCT_KEYS = frozenset({"rowId", "label", "source", "accountCode", "derivedSnapshot", REPLACED_KEY})
_WS = re.compile(r"[\s\u3000]+")

Responses = Mapping[str, Mapping[str, Any]]


# ── JS 语义小工具 ───────────────────────────────────────────────────────────


def _js_str(value: Any) -> str:
    """``String(value ?? '')``。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return js_number_to_string(value)
    if isinstance(value, list):
        return ",".join(_js_str(v) for v in value)
    if isinstance(value, dict):
        return "[object Object]"
    return value if isinstance(value, str) else str(value)


def _n(value: Any) -> float:
    """``d1AdjudicationModel.n``：数取有限值；其余按去逗号的字符串 ``Number`` 解析。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) else 0.0
    s = _js_str(value).strip().replace(",", "")
    if not s:
        return 0.0
    parsed = js_number(s)
    return parsed if math.isfinite(parsed) else 0.0


def _num_or_none(value: Any) -> float | None:
    """``v == null ? 跳过 : Number(v)`` 且有限。"""
    if value is None:
        return None
    parsed = js_number(value)
    return parsed if math.isfinite(parsed) else None


def normalize_label(label: Any) -> str:
    return _WS.sub(" ", _js_str(label)).strip()


# ── 读取（与前端同名函数一一对应） ─────────────────────────────────────────────


def read_raw(responses: Responses, item_id: str) -> str:
    """``dynamicAdjudicationRows.readRaw``：remark 非空取 remark，否则 conclusion。"""
    item = responses.get(item_id)
    if item is None:
        return ""
    remark = item.get("remark")
    if remark is not None and remark != "":
        return _js_str(remark)
    conclusion = item.get("conclusion")
    return "" if conclusion is None else _js_str(conclusion)


def read_num(responses: Responses, item_id: str) -> float:
    parsed = js_number(read_raw(responses, item_id))
    return parsed if math.isfinite(parsed) else 0.0


def _json_array(responses: Responses, key: str) -> list[Any]:
    """``readJsonArray``：只读 remark。"""
    raw = (responses.get(key) or {}).get("remark")
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _get(raw: Any, name: str) -> Any:
    return raw.get(name) if isinstance(raw, dict) else None


def deserialize_rows(raw: Any) -> list[dict[str, Any]]:
    """``deserializeRows``。"""
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rec in parsed:
        if not isinstance(rec, dict):
            continue
        row_id = _js_str(rec.get("rowId")).strip()
        if not row_id or row_id in seen:
            continue
        seen.add(row_id)
        source = rec.get("source")
        row: dict[str, Any] = {
            "rowId": row_id,
            "label": normalize_label(rec.get("label")),
            "source": source if source in ("tb", "legacy", "manual") else "manual",
        }
        code = _js_str(rec.get("accountCode")).strip()
        if code:
            row["accountCode"] = code
        for key, value in rec.items():
            if key in _STRUCT_KEYS:
                continue
            number = _num_or_none(value)
            if number is not None:
                row[key] = number
        snap = rec.get("derivedSnapshot")
        if isinstance(snap, dict):
            row["derivedSnapshot"] = {k: _num_or_none(v) for k, v in snap.items()}
        replaced = _replaced_of(rec)
        if replaced:
            row[REPLACED_KEY] = replaced
        out.append(row)
    return out


def _replaced_of(rec: Mapping[str, Any]) -> dict[str, float]:
    """``replacedManual``：只取有限数字（坏值丢弃，与 derivedSnapshot 同口径）。"""
    raw = rec.get(REPLACED_KEY)
    if not isinstance(raw, dict):
        return {}
    return {str(k): n for k, v in raw.items() if (n := _num_or_none(v)) is not None}


def read_adj_rows(responses: Responses) -> list[dict[str, Any]]:
    return deserialize_rows(read_raw(responses, ADJ_ROWS_KEY))


def category_slug(row_id: Any, category: Any = "") -> str:
    """``d1CategorySlug``。"""
    rid = _js_str(row_id).strip()
    if rid == "fixed-bank":
        return "bank"
    if rid == "fixed-commercial":
        return "commercial"
    if not rid:
        name = _js_str(category)
        if "银行" in name:
            return "bank"
        if "商业" in name:
            return "commercial"
        return ""
    stripped = re.sub(r"^fixed-", "", re.sub(r"^dynamic-", "", rid))
    safe = re.sub(r"[^A-Za-z0-9_-]", "", stripped)
    return f"c-{safe}" if safe else ""


_CAT_INPUT_FIELDS = ("priorUnadjusted", "priorAje", "priorRje", "currentIncrease", "currentDecrease",
                     "currentAje", "currentRje")


def _is_template_preset_row(row_id: str) -> bool:
    """D1-2 模板预置、D1-1 没有固定行的行（``fixed-finance``）。"""
    return row_id.startswith("fixed-") and row_id not in {c["rowId"] for c in FIXED_CATEGORIES}


def _has_category_amount(raw: Any) -> bool:
    return any(abs(_n(_get(raw, f))) > 0.005 for f in _CAT_INPUT_FIELDS)


def read_categories(responses: Responses) -> list[dict[str, Any]]:
    """``readD1Categories``：固定两类恒在前，其余按 D1-2 顺序追加。"""
    out = [dict(c) for c in FIXED_CATEGORIES]
    for raw in _json_array(responses, CAT_ROWS_KEY):
        row_id = _js_str(_get(raw, "rowId")).strip()
        label = _js_str(_get(raw, "category")).strip()
        slug = category_slug(row_id, label)
        if not slug:
            continue
        # 模板预置、本项目没有数的固定行（财务公司承兑汇票）不进审定表 / 附注（同前端 isD1TemplatePresetRow）
        if _is_template_preset_row(row_id) and not _has_category_amount(raw):
            continue
        existing = next((c for c in out if c["slug"] == slug), None)
        if existing is not None:
            if not existing["isFixed"] and label:
                existing["label"] = label
            continue
        out.append({"slug": slug, "label": label or row_id, "isFixed": False, "rowId": row_id})
    return out


def _with_audited(a: dict[str, float]) -> dict[str, float]:
    return {
        **a,
        "priorAudited": _n(a["priorUnadjusted"]) + _n(a["priorAje"]) + _n(a["priorRje"]),
        "currentAudited": _n(a["currentUnadjusted"]) + _n(a["currentAje"]) + _n(a["currentRje"]),
    }


_AMOUNT_KEYS = ("priorUnadjusted", "priorAje", "priorRje", "priorAudited",
                "currentUnadjusted", "currentAje", "currentRje", "currentAudited")


def _sum_two(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    return {k: 0 + _n(a[k]) + _n(b[k]) for k in _AMOUNT_KEYS}


def _accumulate(out: dict[str, dict[str, float]], slug: str, amounts: dict[str, float]) -> None:
    out[slug] = _sum_two(out[slug], amounts) if slug in out else amounts


def read_category_amounts(responses: Responses) -> dict[str, dict[str, float]]:
    """``readD1CategoryAmounts``：期末未审 = 期初未审 + 本期增加 − 本期减少（源模板 H11）。"""
    out: dict[str, dict[str, float]] = {}
    for raw in _json_array(responses, CAT_ROWS_KEY):
        slug = category_slug(_js_str(_get(raw, "rowId")), _js_str(_get(raw, "category")))
        if not slug:
            continue
        prior = _n(_get(raw, "priorUnadjusted"))
        _accumulate(out, slug, _with_audited({
            "priorUnadjusted": prior,
            "priorAje": _n(_get(raw, "priorAje")),
            "priorRje": _n(_get(raw, "priorRje")),
            "currentUnadjusted": prior + _n(_get(raw, "currentIncrease")) - _n(_get(raw, "currentDecrease")),
            "currentAje": _n(_get(raw, "currentAje")),
            "currentRje": _n(_get(raw, "currentRje")),
        }))
    return out


# ── D1-4「按票据种类小计」= 明细行按票据种类求和（``deriveD1NoteTypeRows`` 等的移植） ──────────
#
# 模板 R23/R24 是录入格（明细行按计提方法拆、没有票据种类列）。平台给明细行记票据种类：显式选择
# > 行名写明 > D1-2 只有一种票据有余额；小计 = 同种类明细行逐列求和，找不到种类的行不进小计。

BD_INDIVIDUAL_KEY = "D1-bd-individual-rows"
BD_PORTFOLIO_KEY = "D1-bd-portfolio-rows"
_NOTETYPE_FIELDS = ("priorUnadjusted", "priorAje", "priorRje", "currentUnadjusted", "currentAje", "currentRje")
_WS_ALL = re.compile(r"[\s\u3000]+")


def _note_type_core(label: Any) -> str:
    return re.sub(r"汇票$", "", re.sub(r"(小计|合计)$", "", _WS_ALL.sub("", _js_str(label))))


def _match_category(text: Any, categories: list[dict[str, Any]]) -> dict[str, Any] | None:
    t = _WS_ALL.sub("", _js_str(text))
    if not t:
        return None
    best = None
    for c in categories:
        core = _note_type_core(c["label"])
        if core and core in t and len(core) > len(_note_type_core(best["label"] if best else None)):
            best = c
    return best


def bad_debt_row_amounts(raw: Any) -> dict[str, float]:
    """``d1BadDebtRowAmounts``：期末未审 = 期初未审 + 计提 − 收回 − 转回 − 核销 + 其他。"""
    prior = _n(_get(raw, "priorUnadjusted"))
    current = (prior + _n(_get(raw, "currentProvision")) - _n(_get(raw, "currentRecovery"))
               - _n(_get(raw, "currentReversal")) - _n(_get(raw, "currentWriteOff")) + _n(_get(raw, "currentOther")))
    return _with_audited({
        "priorUnadjusted": prior, "priorAje": _n(_get(raw, "priorAje")), "priorRje": _n(_get(raw, "priorRje")),
        "currentUnadjusted": current, "currentAje": _n(_get(raw, "currentAje")), "currentRje": _n(_get(raw, "currentRje")),
    })


def resolve_bad_debt_row_category(raw: Any, categories, with_balance) -> dict[str, str]:
    """``resolveD1BadDebtRowCategory``。"""
    explicit = _js_str(_get(raw, "noteType")).strip()
    if explicit:
        hit = _match_category(explicit, categories)
        return ({"slug": hit["slug"], "label": hit["label"], "source": "explicit"} if hit
                else {"slug": "", "label": explicit, "source": "explicit"})
    by_label = _match_category(_get(raw, "label"), categories)
    if by_label:
        return {"slug": by_label["slug"], "label": by_label["label"], "source": "label"}
    if len(with_balance) == 1:
        return {"slug": with_balance[0]["slug"], "label": with_balance[0]["label"], "source": "single"}
    return {"slug": "", "label": "", "source": ""}


def categories_with_balance(responses: Responses) -> list[dict[str, Any]]:
    """``readD1CategoriesWithBalance``。"""
    amounts = read_category_amounts(responses)
    return [c for c in read_categories(responses)
            if c["slug"] in amounts and (abs(amounts[c["slug"]]["priorUnadjusted"]) > 0.005
                                         or abs(amounts[c["slug"]]["currentUnadjusted"]) > 0.005)]


def _sum_list(items: list[dict[str, float]]) -> dict[str, float]:
    out = {}
    for k in _AMOUNT_KEYS:
        acc = 0.0
        for x in items:
            acc = acc + _n(x[k])
        out[k] = acc
    return out


def _classify_bad_debt_rows(responses: Responses, categories: list[dict[str, Any]]):
    """``classifyD1BadDebtRows``：D1-4 非零明细行按票据种类归组 ⇒ ``(by_slug, unclassified, labels, has_detail)``。"""
    with_balance = categories_with_balance(responses)
    by_slug: dict[str, list[dict[str, float]]] = {}
    unclassified: list[dict[str, float]] = []
    labels: list[str] = []
    has_detail = False
    for key in (BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY):
        for raw in _json_array(responses, key):
            amounts = bad_debt_row_amounts(raw)
            if all(abs(amounts[f]) <= 0.005 for f in _NOTETYPE_FIELDS):
                continue
            has_detail = True
            cat = resolve_bad_debt_row_category(raw, categories, with_balance)
            if not cat["slug"]:
                unclassified.append(amounts)
                labels.append(_js_str(_get(raw, "label")).strip() or "未命名行")
                continue
            by_slug.setdefault(cat["slug"], []).append(amounts)
    return by_slug, unclassified, labels, has_detail


def derive_note_type_rows(responses: Responses) -> dict[str, Any]:
    """``deriveD1NoteTypeRows``：``{"rows", "unclassified": {count, amounts, labels}, "has_detail"}``。"""
    categories = read_categories(responses)
    by_slug, unclassified, labels, has_detail = _classify_bad_debt_rows(responses, categories)
    rows = []
    for c in categories:
        if not (c["isFixed"] or c["slug"] in by_slug):
            continue
        s = _sum_list(by_slug.get(c["slug"], []))
        rows.append({"rowId": c["rowId"], "noteType": f"{c['label']}小计" if c["isFixed"] else c["label"],
                     "isFixed": c["isFixed"], **{f: s[f] for f in _NOTETYPE_FIELDS}})
    return {"rows": rows, "unclassified": {"count": len(unclassified), "amounts": _sum_list(unclassified),
                                           "labels": labels}, "has_detail": has_detail}


def serialize_note_type_rows(rows: list[dict[str, Any]]) -> str:
    """与前端 ``serializeNoteTypeRows`` 同形（落库只为 OO 静态区与后端读取）。"""
    out = [{"rowId": r["rowId"], "noteType": r["noteType"], "isFixed": r["isFixed"],
            **{f: js_json_number(r[f]) for f in _NOTETYPE_FIELDS}} for r in rows]
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def read_bad_debt_by_note_type(responses: Responses) -> dict[str, dict[str, float]]:
    """``readD1BadDebtByNoteType``：D1-4 没有非零明细行 ⇒ 空（无上游，审定表保留手工值）。"""
    derived = derive_note_type_rows(responses)
    if not derived["has_detail"]:
        return {}
    out: dict[str, dict[str, float]] = {}
    for row in derived["rows"]:
        slug = category_slug(row["rowId"], row["noteType"])
        if slug:
            out[slug] = _with_audited({f: row[f] for f in _NOTETYPE_FIELDS})
    return out


def detail_slugs(responses: Responses) -> dict[str, set[str]]:
    """``readD1DetailSlugs``：有明细的票据种类（D-3，审定表未审数跟随明细、不可人工覆盖）。

    * 原值：:func:`gross_detail_slugs`（D1-2 该种类有任一行录入了非零金额；只有全 0 骨架行不算）；
    * 坏账：D1-4 有归入该种类的非零明细行。D1-4 有别的种类明细时固定两类也会出全 0 小计，但该种类本身
      没有明细行 ⇒ 不算（审定表该种类坏账仍可人工录入）。
    """
    by_slug, *_rest = _classify_bad_debt_rows(responses, read_categories(responses))
    return {"gross": gross_detail_slugs(responses), "bd": set(by_slug)}


def gross_detail_slugs(responses: Responses) -> set[str]:
    """D1-2 有非零录入金额的票据种类（任一行非零即算）。全 0 行不算：页面一改 D1-2 就把三个固定行（含全 0 骨架）
    整表落库、新增行也先落一条全 0 行，按「有行」算会把只填审定表的人工未审数改成 0。"""
    slugs = ((category_slug(_js_str(_get(raw, "rowId")), _js_str(_get(raw, "category"))), raw)
             for raw in _json_array(responses, CAT_ROWS_KEY))
    return {slug for slug, raw in slugs if slug and _has_category_amount(raw)}


def follows_detail(section: str, slug: str, field: str, slugs: Mapping[str, set[str]]) -> bool:
    """``d1AdjCellFollowsDetail``：该格是否跟随明细（未审数两格 ∧ 该种类有明细）。"""
    return field in UNADJ_FIELDS and slug in slugs.get(section, ())


def read_field_with_fallback(row: Mapping[str, Any] | None, responses: Responses, field: str, *,
                             prefix: str = ADJ_PREFIX) -> float:
    """``readRowFieldWithFallback``：行对象顶层值优先，缺则回落 per-cell 键（``{prefix}-{rowId}-{field}``）。"""
    if row:
        direct = _num_or_none(row.get(field))
        if direct is not None:
            return direct
    rid = (row or {}).get("rowId") or ""
    if not rid:
        return 0.0
    return read_num(responses, f"{prefix}-{rid}-{field}")


# ── 四态 ────────────────────────────────────────────────────────────────────


def _eq(a: float | None, b: float | None) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(a - b) <= TOLERANCE


def cell_state(stored: float | None, snap: float | None, derived: float | None) -> str:
    """``resolveCellState``。"""
    overridden = not _eq(stored, snap)
    upstream = not _eq(snap, derived)
    if not overridden and not upstream:
        return "S1"
    if overridden and not upstream:
        return "S2"
    if not overridden and upstream:
        return "S3"
    return "S4"


def resolve_cell(responses: Responses, row_id: str, field: str, derived: float,
                 rows: list[dict[str, Any]]) -> str:
    """``resolveD1AdjCell`` 的状态部分（``snap`` 为空时按「stored 是否非零」降级为 S2 / S1）。"""
    row = next((r for r in rows if r["rowId"] == row_id), None) or {"rowId": row_id, "label": "", "source": "legacy"}
    stored = read_field_with_fallback(row, responses, field)
    raw = (row.get("derivedSnapshot") or {}).get(field)
    snap = _num_or_none(raw)
    if snap is None:
        return "S2" if abs(stored) > TOLERANCE else "S1"
    return cell_state(stored, snap, derived)


# ── 同步与序列化 ─────────────────────────────────────────────────────────────


def serialize_rows(rows: list[dict[str, Any]], responses: Responses) -> str:
    """``serializeRows(rows, {spec, reader})``，reader 同 ``syncD1DerivedIntoRows``。"""
    out = []
    for r in rows:
        item: dict[str, Any] = {"rowId": r["rowId"], "label": normalize_label(r.get("label")), "source": r["source"]}
        if r.get("accountCode"):
            item["accountCode"] = r["accountCode"]
        for field in VALUE_FIELDS:
            direct = _num_or_none(r.get(field))
            value = direct if direct is not None else read_field_with_fallback(r, responses, field)
            item[field] = js_json_number(value)
        snap = r.get("derivedSnapshot")
        if r["source"] == "tb" and snap:
            item["derivedSnapshot"] = {
                k: (None if _num_or_none(v) is None else js_json_number(_num_or_none(v))) for k, v in snap.items()
            }
        replaced = _replaced_of(r)
        if replaced:  # 任何来源的行都带（旧人工值不能因行来源不同而丢）
            item[REPLACED_KEY] = {k: js_json_number(v) for k, v in replaced.items()}
        out.append(item)
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def sync_derived_into_rows(responses: Responses) -> str | None:
    """``syncD1DerivedIntoRows``（categories / derivedBySection 与 ``useD1Adjudication`` 同源）。

    返回新的 ``D1-adj-rows`` 串；无变化返回 ``None``。

    D-3：有明细的种类，未审数两格不论四态一律写成明细值；原先是人工覆盖（S2 / S4）且与明细不同的，旧值记进
    ``replacedManual``（同字段再被替换时记最近一次的旧值）。调整两列与没有明细的种类仍按四态。
    """
    categories = read_categories(responses)
    derived_by_section = {"gross": read_category_amounts(responses), "bd": read_bad_debt_by_note_type(responses)}
    slugs = detail_slugs(responses)
    existing = read_adj_rows(responses)
    by_id: dict[str, dict[str, Any]] = {r["rowId"]: dict(r) for r in existing}
    dirty = False
    for section in EDITABLE_SECTIONS:
        by_slug = derived_by_section[section]
        for cat in categories:
            derived = by_slug.get(cat["slug"])
            if derived is None:
                continue
            row_id = f"{section}-{cat['slug']}"
            row = by_id.get(row_id) or {"rowId": row_id, "label": cat["label"] or cat["slug"], "source": "tb"}
            snapshot = dict(row.get("derivedSnapshot") or {})
            for field, camel in VALUE_FIELD_MAP:
                d = _n(derived[camel])
                state = resolve_cell(responses, row_id, field, d, existing)
                follow = follows_detail(section, cat["slug"], field, slugs)
                if snapshot.get(field, _MISSING) != d:
                    snapshot[field] = d
                    dirty = True
                if follow and state in ("S2", "S4"):
                    stored = read_field_with_fallback(row, responses, field)
                    if not _eq(stored, d):
                        row[REPLACED_KEY] = {**_replaced_of(row), field: stored}
                        dirty = True
                if (follow or state in ("S1", "S3")) and row.get(field, _MISSING) != d:
                    row[field] = d
                    dirty = True
            row["derivedSnapshot"] = snapshot
            if not row.get("source"):
                row["source"] = "tb"
            by_id[row_id] = row
    if not dirty:
        return None
    return serialize_rows(list(by_id.values()), responses)


# ── 执行 ────────────────────────────────────────────────────────────────────


async def _read_responses(db, wp_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    import sqlalchemy as sa

    from app.services.formula_runtime.adapters.workpaper import _version_from_timestamp

    rows = (await db.execute(sa.text(
        "SELECT item_id, remark, conclusion, updated_at FROM checklist_responses "
        "WHERE wp_id = :wp AND item_id LIKE 'D1-%'"
    ), {"wp": str(wp_id)})).all()
    return {r[0]: {"remark": r[1], "conclusion": r[2], "version": _version_from_timestamp(r[3])} for r in rows}


#: 上次落库的四表种子（规范化后）：``{明细锚点: 规范串}``。明细仍等于它 ⇒ 没人改过，四表重导后跟着换新种子
SEED_META_KEY = "D1-seed-meta"


def seed_canonical(raw: Any) -> str | None:
    """明细行数组的规范串：只比有内容的字段（零 / 空 / 布尔不算），金额按分取整。解析不了返回 ``None``。"""
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else None
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, list) or not all(isinstance(r, dict) for r in parsed):
        return None
    rows = []
    for rec in parsed:
        row: dict[str, Any] = {}
        for key, value in rec.items():
            if value is None or isinstance(value, bool):
                continue
            number = _num_or_none(value) if isinstance(value, (int, float, str)) and _js_str(value).strip() else None
            if number is not None:
                if abs(number) >= TOLERANCE:
                    row[key] = round(number, 2)
            elif _js_str(value).strip():
                row[key] = _js_str(value).strip()
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read_seed_meta(responses: Responses) -> dict[str, str]:
    try:
        parsed = json.loads((responses.get(SEED_META_KEY) or {}).get("remark") or "{}")
    except (TypeError, ValueError):
        return {}
    return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}


def plan_seed(responses: Responses, fresh: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """决定哪些明细换成本次四表种子：返回 ``(写入 {锚点: remark}, 新的种子记录)``。

    写：条目不存在 / 空 / 全零骨架；或现值仍等于上次落库的种子而本次种子变了（四表重导）。
    不写：现值与上次种子不同（有人改过）—— 手工优先，之后不再跟随。
    """
    from app.services.d_cycle_extraction.d1_detail_seed import _is_blank_skeleton

    meta = read_seed_meta(responses)
    writes: dict[str, str] = {}
    for key, remark in fresh.items():
        new_c = seed_canonical(remark)
        current = ((responses.get(key) or {}).get("remark") or "").strip()
        if not current or _is_blank_skeleton(current):
            writes[key], meta[key] = remark, new_c or ""
            continue
        cur_c = seed_canonical(current)
        if cur_c is not None and cur_c == new_c:
            meta[key] = new_c
        elif cur_c is not None and meta.get(key) == cur_c:
            writes[key], meta[key] = remark, new_c or ""
    return writes, meta


async def _seed_missing_details(db, project_id, year, wp_id, responses) -> tuple[dict[str, str], dict[str, str] | None]:
    """D1-2 / D1-4 明细按四表种子落库（规则见 :func:`plan_seed`）。返回 ``(写入, 种子记录或 None)``。"""
    from types import SimpleNamespace

    from app.core.config import settings
    from app.services.d_cycle_extraction import d1_detail_seed as seed

    # 与渲染时临时种子同一门控：主开关 ∧ 子开关（只开子开关不生效，见 config.D_CYCLE_DETAIL_SEED_ENABLED）
    if not (getattr(settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", False)
            and getattr(settings, "D_CYCLE_DETAIL_SEED_ENABLED", False)):
        return {}, None
    snapshot: dict[str, Any] = {}
    ctx = SimpleNamespace(db=db, project_id=project_id, year=year, wp_id=wp_id)
    await seed.seed_d1_detail_rows(ctx, snapshot)
    fresh = {k: snapshot[k]["remark"] for k in (seed.CAT_ROWS_ANCHOR, seed.BD_PORTFOLIO_ANCHOR)
             if (snapshot.get(k) or {}).get("remark")}
    return plan_seed(responses, fresh)


async def link_d1(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, *,
                  triggered_by: uuid.UUID | None = None) -> dict[str, Any]:
    """关联 D1：补明细种子（缺键时）→ 同步审定表行数组；写入走底稿 CAS 写入方。"""
    from app.services.formula_runtime.adapters.workpaper import (
        RAW_CELL, VersionConflict, WorkpaperMutationAdapter, _version_from_timestamp,
    )
    from app.services.formula_runtime.contracts import CanonicalFormulaTarget, FormulaMutation

    responses = await _read_responses(db, wp_id)
    seeded, seed_meta = await _seed_missing_details(db, project_id, year, wp_id, responses)
    merged: dict[str, dict[str, Any]] = {**responses, **{k: {"remark": v, "conclusion": None} for k, v in seeded.items()}}
    if not any(_json_array(merged, k) for k in (CAT_ROWS_KEY, BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY)):
        return {"wp_code": "D1", "status": "skipped", "reason": "明细表还没有行"}
    new_raw = sync_derived_into_rows(merged)

    # 已审批的集中调整 → 审定表原值区 AJE / RJE（只做分配无歧义的部分，台账防重复带入）
    from app.services.formula_hub import d1_adjustment_bringin as bringin

    groups = await bringin.load_approved_groups(db, project_id, year)
    # 分录的「票据种类」维度在 D1-2 没有 ⇒ 先在 D1-2 插该种类，审定表按它出行后再带入
    cat_raw = bringin.reconcile_categories(merged, groups)
    if cat_raw is not None:
        seeded[CAT_ROWS_KEY] = cat_raw
        merged = {**merged, CAT_ROWS_KEY: {"remark": cat_raw, "conclusion": None}}
        new_raw = sync_derived_into_rows(merged)
    after_sync = {**merged, ADJ_ROWS_KEY: {"remark": new_raw, "conclusion": None}} if new_raw is not None else merged
    deltas, ledger, adjustment_results = bringin.plan(after_sync, groups)
    adjusted = bringin.apply_deltas(after_sync, deltas)
    if adjusted is not None:
        new_raw = adjusted
    ledger_raw = None
    if ledger != bringin.read_ledger(responses, with_cells=True):
        ledger_raw = json.dumps(ledger, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    def mutation(item: str, after: str) -> FormulaMutation:
        before = responses.get(item)
        target = CanonicalFormulaTarget(
            domain="workpaper", project_id=project_id, year=year, addr_id=f"D1/*/{item}",
            locator={"wp_id": str(wp_id), "item": item, "cell": RAW_CELL, "storage_field": "remark"}, wp_id=wp_id,
        )
        return FormulaMutation(target=target, before_value=(before or {}).get("remark"), after_value=after,
                               expected_version=(before or {}).get("version") or _version_from_timestamp(None))

    mutations = [mutation(k, v) for k, v in seeded.items()]
    notetype_raw = _note_type_change(merged)
    if notetype_raw is not None:
        mutations.append(mutation(BD_NOTETYPE_KEY, notetype_raw))
    if seed_meta is not None and seed_meta != read_seed_meta(responses):
        mutations.append(mutation(SEED_META_KEY, json.dumps(seed_meta, ensure_ascii=False, sort_keys=True)))
    # 同步结果与库里相同就不写：非 tb 来源行的派生快照不落库（serialize_rows 同前端），sync 每次都判「有变化」，
    # 原先每次刷新都重写一遍同样的审定表、版本号白涨（任务 4 隔离样本实测连续关联三次都是 linked）
    if new_raw is not None and not _same_json(new_raw, (responses.get(ADJ_ROWS_KEY) or {}).get("remark")):
        mutations.append(mutation(ADJ_ROWS_KEY, new_raw))
    if ledger_raw is not None:
        mutations.append(mutation(bringin.LEDGER_KEY, ledger_raw))
    if mutations:
        savepoint = await db.begin_nested()
        try:
            await WorkpaperMutationAdapter(db).apply_many(mutations)
        except VersionConflict as exc:
            await savepoint.rollback()
            return {"wp_code": "D1", "status": "conflict",
                    "reason": f"条目 {exc.target.locator.get('item')} 刚被其他人修改，下次刷新再关联"}
        except BaseException:
            await savepoint.rollback()
            raise
        await savepoint.commit()
    final = {**merged, ADJ_ROWS_KEY: {"remark": new_raw, "conclusion": None}} if new_raw is not None else merged
    await _save_provenance(db, project_id, year, wp_id, final, triggered_by)
    notices = replaced_notices(responses, final)
    return {"wp_code": "D1", "status": "linked" if mutations else "unchanged",
            "written": [m.target.locator["item"] for m in mutations], "seeded": list(seeded),
            "added_rows": _added_rows(responses, final), "adjustments": adjustment_results,
            **({"notices": notices} if notices else {})}


_SECTION_NAMES = {"gross": "原值", "bd": "坏账准备"}
_UNADJ_NAMES = {"prior-unadj": "期初未审", "current-unadj": "期末未审"}
_DETAIL_SHEETS = {"gross": "D1-2", "bd": "D1-4"}


def replaced_notices(before: Responses, after: Responses) -> list[str]:
    """本次关联把人工未审数改为跟随明细的格（D-3）：每格一句中文提示。

    判据 = 该格存储值本次有变化，且变化前的值就是行上记下的 ``replacedManual`` 旧值 ⇒ 只在替换发生的那一次提示，
    再关联时存储值已等于明细、不再提示。
    """
    old_rows = {r["rowId"]: r for r in read_adj_rows(before)}
    labels = {c["slug"]: c["label"] for c in read_categories(after)}
    out: list[str] = []
    for row in read_adj_rows(after):
        section, _, slug = row["rowId"].partition("-")
        if section not in _SECTION_NAMES:
            continue
        prev = old_rows.get(row["rowId"]) or {"rowId": row["rowId"], "label": "", "source": "legacy"}
        for field, old in _replaced_of(row).items():
            if field not in _UNADJ_NAMES:
                continue
            was = read_field_with_fallback(prev, before, field)
            now = read_field_with_fallback(row, after, field)
            if _eq(was, now) or not _eq(was, old):
                continue
            out.append(f"D1-1 审定表{_SECTION_NAMES[section]}·{labels.get(slug) or row.get('label') or slug}·"
                       f"{_UNADJ_NAMES[field]}：原人工值 {old:,.2f} 已改为跟随 {_DETAIL_SHEETS[section]} 明细 {now:,.2f}"
                       f"（原值保留在审定表行上，可在 D1-1 查看）")
    return out


def _same_json(new_raw: str, current: Any) -> bool:
    """两份 JSON 串解析后相等（格式 / 数字写法不同不算变化）；当前值解析不了 ⇒ 不相等。"""
    try:
        return isinstance(current, str) and json.loads(new_raw) == json.loads(current)
    except (TypeError, ValueError):
        return False


def _note_type_change(responses: Responses) -> str | None:
    """按票据种类小计（明细行求和）与库里不同 ⇒ 新串；D1-4 没有明细金额或已一致 ⇒ None。"""
    derived = derive_note_type_rows(responses)
    if not derived["has_detail"]:
        return None
    new_raw = serialize_note_type_rows(derived["rows"])
    try:
        current = json.loads((responses.get(BD_NOTETYPE_KEY) or {}).get("remark") or "null")
    except (TypeError, ValueError):
        current = None
    return None if current == json.loads(new_raw) else new_raw


def _added_rows(before: Responses, after: Responses) -> int:
    old = {r["rowId"] for r in read_adj_rows(before)}
    return len([r for r in read_adj_rows(after) if r["rowId"] not in old])


async def _save_provenance(db, project_id, year, wp_id, responses, triggered_by) -> None:
    """来源记录（四表 → 明细 → 审定表 ← 调整）+ 检查表计算过程 + 附注各表，见 :mod:`formula_hub.d1_value_sources` /
    :mod:`formula_hub.checklist_value_sources` / :mod:`formula_hub.d1_note_value_sources`；失败不影响关联写入。"""
    from app.services.formula_hub import checklist_value_sources, d1_note_value_sources, d1_value_sources

    await d1_value_sources.save(db, project_id, year, wp_id, responses, triggered_by)
    await checklist_value_sources.save_and_prune(
        db, project_id, year, wp_id, responses, triggered_by, "D1")
    await d1_note_value_sources.save(db, project_id, year, wp_id, responses, triggered_by)
