"""D1 附注（上市 / 国企）各表的来源记录（spec formula-center-generalization-and-coverage C9 B 类）。

只写本项目附注模板那一版（``DisclosureEngine._get_active_template_type``，与推送同一权威）；数取
:mod:`d1_disclosure_extract` 现有构建函数（推送写进披露表的同一份值），派生列按页面口径现算：

* ①分类总表 ``categorySummaryRows``：期末 / 期初 余额、坏账准备、账面价值（行 ``cat-{种类}``，无审定表数时取导入行）；
* ②按计提方法分类 ``deriveClassRows``：比例 = 行余额 ÷ 合计余额、预期信用损失率 = 坏账 ÷ 余额、账面价值 = 余额 − 坏账
  （``safeDivide``：分母 0 ⇒ 0）；分类表不取数（存在单项计提 / 坏账对不上）时页面按手工填写的分类表现算，这里同口径
  记下、输入标为手工（2026-12-15 起，原先不记）；
* ⑤坏账准备变动表期末 ``calcDisclosureBadDebtEnd``（逐行 ``endBalance``）；
* ⑥⑦⑧ 质押 / 背书或贴现 / 转应收账款各列合计（``calcSubtotal``）；
* 国企④组合计提明细的小计与合计（``buildD1SoeAgingRows``，:func:`soe_portfolio_records`）；账龄段明细行按段对应
  只在页面（元数据 ``note.soe-portfolio-aging`` 登记为页面计算）。
键 ``wp:{wp_id}:D1-note-{表}:{行}:{字段}``，合计行 = ``_aggregate``。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from app.services.formula_hub import d1_disclosure_extract as disc
from app.services.formula_hub import linkage_d1 as m
from app.services.formula_hub.d1_value_sources import adj_value_key
from app.services.formula_hub.value_provenance import wp_value_key

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]

AGGREGATE_ROW = "_aggregate"
SUMMARY_TABLE = "D1-note-category-summary"
CLASS_TABLES = {"end": "D1-note-class-end-rows", "prior": "D1-note-class-prior-rows"}
MOVEMENT_TABLE = "D1-note-movement-rows"
SUBTOTAL_TABLES = {"pledged-rows": ("D1-note-pledged-rows", "质押票据", {"pledgedAmount": "期末已质押金额"}),
                   "endorsed-rows": ("D1-note-endorsed-rows", "已背书或贴现未到期票据",
                                     {"derecognizedAmount": "期末终止确认金额",
                                      "notDerecognizedAmount": "期末未终止确认金额"}),
                   "transfer-rows": ("D1-note-transfer-rows", "因出票人未履约转应收账款的票据",
                                     {"transferAmount": "期末转应收账款金额"})}
ITEMS = (SUMMARY_TABLE, *CLASS_TABLES.values(), MOVEMENT_TABLE, *(t[0] for t in SUBTOTAL_TABLES.values()),
         "D1-note-soe-portfolio-rows")
VARIANT_LABELS = {"soe": "附注（国企）", "listed": "附注（上市）"}
_SUMMARY_FIELDS = {"endBalance": "期末账面余额", "endProvision": "期末坏账准备", "endBookValue": "期末账面价值",
                   "priorBalance": "期初账面余额", "priorProvision": "期初坏账准备", "priorBookValue": "期初账面价值"}
_ROUND_RATE = 4


def _ref(wp_id: Any, period: str, section: str, slug: str) -> str:
    return adj_value_key(wp_id, section, slug, "current" if period == "end" else "prior", "aud")


def _safe_divide(a: float, b: float) -> float:
    return 0.0 if b == 0 else a / b


def summary_records(wp_id: Any, responses: m.Responses, variant: str) -> list[Record]:
    rows = disc.summary_rows(responses, variant)
    if not rows:
        return []
    computed = disc.adjudication_totals(responses)["loaded"]  # 与 summary_rows 同判据（已确认无业务也取审定表）
    head = f"{VARIANT_LABELS[variant]} · 分类总表"
    out: list[Record] = []
    for r in rows:
        row_id = f"cat-{r['slug']}" if computed else r["slug"]
        for field, name in _SUMMARY_FIELDS.items():
            period = "end" if field.startswith("end") else "prior"
            if not computed:
                inputs = [{"kind": "MANUAL", "key": "附注分类总表导入或手工录入", "value": round(r[field], 2),
                           "source_ref": None}]
            elif field.endswith("BookValue"):
                inputs = [{"kind": "WP_ROW", "key": f"{_SUMMARY_FIELDS[f'{period}Balance']}（+）",
                           "value": round(r[f"{period}Balance"], 2), "source_ref": _ref(wp_id, period, "gross", r["slug"])},
                          {"kind": "WP_ROW", "key": f"{_SUMMARY_FIELDS[f'{period}Provision']}（−）",
                           "value": round(r[f"{period}Provision"], 2), "source_ref": _ref(wp_id, period, "bd", r["slug"])}]
            else:
                section = "gross" if field.endswith("Balance") else "bd"
                inputs = [{"kind": "WP_ROW", "key": "D1-1 审定表审定数", "value": round(r[field], 2),
                           "source_ref": _ref(wp_id, period, section, r["slug"])}]
            out.append((wp_value_key(wp_id, SUMMARY_TABLE, row_id, field), round(r[field], 2), inputs,
                        f"{head} · {r['category'] or row_id} · {name}",
                        "取 D1-1 审定表审定数；账面价值 = 账面余额 − 坏账准备" if computed else "附注分类总表导入或手工录入"))
    return out


def _manual_class_rows(responses: m.Responses, variant: str, period: str) -> list[dict[str, Any]]:
    """取数函数不取数时页面显示的分类表（``useD1Disclosure.withCategoryClassRows``）：按单项 + 每个实际票据种类一行
    「按组合计提-{种类}」，已存的行原样保留（含手工录入值），缺的种类补 0 行，已存的其他行排在后面；没有已存表 ⇒ []。"""
    stored = [r for r in m._json_array(responses, disc.disc_key(variant, f"class-{period}-rows")) if isinstance(r, dict)]
    if not stored:
        return []
    wanted = [(f"class-{period}-individual", "按单项计提")] + [
        (f"class-{period}-portfolio-{c['slug']}", f"按组合计提-{c['label']}")
        for c in disc.adjudication_totals(responses)["categories"]]
    by_id = {m._js_str(r.get("rowId")): r for r in stored}
    wanted_ids = {rid for rid, _ in wanted}
    merged = [by_id.get(rid) or {"rowId": rid, "label": label} for rid, label in wanted]
    merged += [r for r in stored if m._js_str(r.get("rowId")) not in wanted_ids]
    return [{"rowId": m._js_str(r.get("rowId")), "label": m._js_str(r.get("label")) or m._js_str(r.get("rowId")),
             "balance": m._n(r.get("balance")), "provision": m._n(r.get("provision"))}
            for r in merged if m._js_str(r.get("rowId"))]


def class_records(wp_id: Any, responses: m.Responses, variant: str) -> list[Record]:
    out: list[Record] = []
    for period, item in CLASS_TABLES.items():
        rows, reason = disc.TABLES[f"class-{period}-rows"][0](responses, variant)
        manual = not rows
        if manual:  # 取数函数不取数（如存在单项计提）⇒ 页面按手工填写的分类表现算派生列，同口径记下
            rows = _manual_class_rows(responses, variant, period)
        if not rows:
            continue
        total = 0.0
        for r in rows:
            total = total + r["balance"]
        head = f"{VARIANT_LABELS[variant]} · 按计提方法分类（{'期末' if period == 'end' else '期初'}）"
        kind, why = ("MANUAL", f"（分类表手工填写：{reason or '取数函数未取数'}）") if manual else ("WP_ROW", "")
        for r in rows:
            bal, prov = r["balance"], r["provision"]
            atoms = [{"kind": kind, "key": "账面余额", "value": round(bal, 2), "source_ref": None},
                     {"kind": kind, "key": "坏账准备", "value": round(prov, 2), "source_ref": None}]
            values = (("ratio", round(_safe_divide(bal, total), _ROUND_RATE), "比例",
                       [atoms[0], {"kind": "WP_ROW", "key": "合计账面余额", "value": round(total, 2), "source_ref": None}],
                       "行账面余额 ÷ 合计账面余额（合计为 0 时取 0）"),
                      ("lossRate", round(_safe_divide(prov, bal), _ROUND_RATE), "预期信用损失率", atoms,
                       "坏账准备 ÷ 账面余额（余额为 0 时取 0）"),
                      ("bookValue", round(bal - prov, 2), "账面价值", atoms, "账面余额 − 坏账准备"))
            for field, value, name, inputs, rule in values:
                out.append((wp_value_key(wp_id, item, r["rowId"], field), value, inputs,
                            f"{head} · {r['label']} · {name}", rule + why))
    return out


def movement_records(wp_id: Any, responses: m.Responses, variant: str) -> list[Record]:
    rows, _reason = disc.build_movement(responses, variant)
    if not rows:
        return []
    out: list[Record] = []
    for r in rows:
        parts = (("priorBalance", "期初余额", "+"), ("provision", "本期计提", "+"), ("reversal", "收回或转回", "−"),
                 ("writeOff", "核销", "−"), ("transfer", "转销", "−"), ("other", "其他变动", "−"))
        inputs = [{"kind": "WP_ROW", "key": f"{name}（{sign}）", "value": round(r[f], 2), "source_ref": None}
                  for f, name, sign in parts]
        end = r["priorBalance"] + r["provision"] - r["reversal"] - r["writeOff"] - r["transfer"] - r["other"]
        out.append((wp_value_key(wp_id, MOVEMENT_TABLE, r["rowId"], "endBalance"), round(end, 2), inputs,
                    f"{VARIANT_LABELS[variant]} · 坏账准备变动 · {r['label']} · 期末余额",
                    "期初 + 计提 − 收回或转回 − 核销 − 转销 − 其他变动"))
    return out


SOE_PORTFOLIO_TABLE = "D1-note-soe-portfolio-rows"
_SOE_SUBTOTAL_NAMES = {"commercial": "商业承兑汇票小计：", "bank": "银行承兑汇票小计："}


def soe_portfolio_records(wp_id: Any, responses: m.Responses, variant: str) -> list[Record]:
    """国企④组合计提明细的小计与合计（``buildD1SoeAgingRows``）：银承 / 商承小计 = 该种类账龄明细行 Σ（没有明细时取分类表
    对应组合行）；其他种类按分类表组合行各一行（有数才出）；合计 = 各小计 Σ；预期信用损失率 = 坏账准备 ÷ 余额（余额 0 取 0）。

    账龄明细行按段对应只在页面（元数据 ``note.soe-portfolio-aging`` 登记为页面计算），这里只记小计与合计。
    """
    if variant != "soe":
        return []
    class_rows = {r["rowId"]: r for r in _manual_class_rows(responses, "soe", "end")}
    groups: list[tuple[str, str, float, float, str]] = []
    for kind in ("commercial", "bank"):
        detail = [r for r in m._json_array(responses, disc.disc_key("soe", f"{kind}-portfolio-end-rows"))
                  if isinstance(r, dict)]
        if detail:
            bal, prov = 0.0, 0.0
            for r in detail:
                bal, prov = bal + m._n(r.get("balance")), prov + m._n(r.get("provision"))
            how = f"{len(detail)} 行账龄明细合计"
        else:
            row = class_rows.get(f"class-end-portfolio-{kind}") or {}
            bal, prov, how = row.get("balance", 0.0), row.get("provision", 0.0), "没有账龄明细，取分类表组合行"
        groups.append((f"soe-{kind}-subtotal", _SOE_SUBTOTAL_NAMES[kind], bal, prov, how))
    prefix = "class-end-portfolio-"
    for rid, row in class_rows.items():
        slug = rid[len(prefix):] if rid.startswith(prefix) else None
        if slug in (None, "bank", "commercial") or (abs(row["balance"]) <= 0.005 and abs(row["provision"]) <= 0.005):
            continue
        label = row["label"].removeprefix("按组合计提-")
        groups.append((f"soe-{slug}-subtotal", f"{label}小计：", row["balance"], row["provision"], "取分类表组合行"))
    if not class_rows and not any(how.endswith("明细合计") for *_x, how in groups):
        return []  # 分类表与账龄明细都没有 ⇒ 页面这张表全空，不记
    total_bal, total_prov = 0.0, 0.0
    for _rid, _name, bal, prov, _how in groups:
        total_bal, total_prov = total_bal + bal, total_prov + prov
    groups.append(("soe-aging-total", "合计", total_bal, total_prov, "各小计合计"))
    head = f"{VARIANT_LABELS['soe']} · 按组合计提坏账准备的应收票据"
    out: list[Record] = []
    for rid, name, bal, prov, how in groups:
        atoms = [{"kind": "WP_ROW", "key": f"应收票据余额（{how}）", "value": round(bal, 2), "source_ref": None},
                 {"kind": "WP_ROW", "key": f"坏账准备（{how}）", "value": round(prov, 2), "source_ref": None}]
        for field, value, label, inputs, rule in (
                ("balance", round(bal, 2), "应收票据余额", atoms[:1], how),
                ("provision", round(prov, 2), "坏账准备", atoms[1:], how),
                ("lossRate", round(_safe_divide(prov, bal), _ROUND_RATE), "预期信用损失率", atoms,
                 "坏账准备 ÷ 应收票据余额（余额为 0 时取 0）")):
            out.append((wp_value_key(wp_id, SOE_PORTFOLIO_TABLE, rid, field), value, inputs,
                        f"{head} · {name.rstrip('：')} · {label}", rule))
    return out


def subtotal_records(wp_id: Any, responses: m.Responses, variant: str) -> list[Record]:
    out: list[Record] = []
    for table, (item, title, fields) in SUBTOTAL_TABLES.items():
        rows, _reason = disc.TABLES[table][0](responses, variant)
        if not rows:
            continue
        for field, name in fields.items():
            total = 0.0
            for r in rows:
                total = total + m._n(r.get(field))
            out.append((wp_value_key(wp_id, item, AGGREGATE_ROW, field), round(total, 2),
                        [{"kind": "WP_ROW", "key": f"{r.get('category') or '明细行'}", "value": round(m._n(r.get(field)), 2),
                          "source_ref": None} for r in rows],
                        f"{VARIANT_LABELS[variant]} · {title} · 合计 · {name}", "各行合计"))
    return out


def records(wp_id: Any, responses: m.Responses, variant: str | None) -> list[Record]:
    """本项目模板那一版附注的来源记录；模板类型不是国企 / 上市 ⇒ []。"""
    if variant not in VARIANT_LABELS:
        return []
    return (summary_records(wp_id, responses, variant) + class_records(wp_id, responses, variant)
            + movement_records(wp_id, responses, variant) + subtotal_records(wp_id, responses, variant)
            + soe_portfolio_records(wp_id, responses, variant))


def prune_prefixes(wp_id: Any) -> list[str]:
    return [f"{wp_value_key(wp_id, item)}:" for item in ITEMS]


async def _template_type(db, project_id: uuid.UUID) -> str | None:
    from app.services.disclosure_engine import DisclosureEngine

    value = await DisclosureEngine(db)._get_active_template_type(project_id)
    return value if isinstance(value, str) and value else None


async def save(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, responses: m.Responses,
               triggered_by: uuid.UUID | None, *, template_type: str | None = None) -> int:
    """组记录 → 落库 → 清掉附注条目下本次不再产生的旧键；模板类型读不到时不写也不清（失败只记日志）。"""
    from app.services.formula_hub.d2_value_sources import save as _save
    from app.services.formula_hub.value_provenance import prune_wp_values

    try:
        async with db.begin_nested():
            variant = template_type or await _template_type(db, project_id)
    except Exception as exc:  # noqa: BLE001 —— 来源记录不影响关联写入
        logger.warning("D1 附注来源记录：读附注模板类型失败: %s", exc)
        return 0
    recs = records(wp_id, responses, variant)
    saved = await _save(db, project_id, year, wp_id, recs, triggered_by, wp_code="D1", source_id="wp_note:D1")
    try:
        async with db.begin_nested():
            await prune_wp_values(db, project_id, year, prune_prefixes(wp_id), {r[0] for r in recs})
    except Exception as exc:  # noqa: BLE001
        logger.warning("D1 附注来源清理失败: %s", exc)
    return saved
