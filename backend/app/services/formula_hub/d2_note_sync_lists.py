"""D2 附注同步来源 · 逐项明细与组合分表（:mod:`d2_note_sync_sources` 的下半部分，口径见该模块说明）。

每张表的行与列与前端 ``buildD2SyncPayload`` 一一对应；行身份按附注里实际留下的行编（同步时 ``prune_empty_rows`` 去掉
没有数也没有文字的行，同名的第 n 行记 ``行名#n``），与 ``note_cell_sources`` 的查找同一规则。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from app.services.formula_hub import d2_adjudication as m
from app.services.formula_hub.d2_note_sync_sources import (
    PORTFOLIO_PREFIX, SOE_PRIOR_SUFFIX, TOTAL, Builder, add_total, atom, disclosure_aging_label, rate, text,
)

#: 列：(附注列, 行内取值键, 列名)；取值键以 ``=`` 开头的是由同一行其他格算出的比例（``=分子列/分母列``）
Col = tuple[str, str, str]
Inputs = Callable[[Mapping[str, Any], str], list[dict[str, Any]]]


def row_identities(rows: list[dict[str, Any]], has_content: Callable[[dict[str, Any]], bool]) -> list[tuple[str, dict]]:
    """留在附注里的行及其身份：同名的第 n 行（n ≥ 2）记 ``行名#n``。"""
    counts: dict[str, int] = {}
    out = []
    for r in rows:
        if not has_content(r):
            continue
        label = r["label"]
        counts[label] = counts.get(label, 0) + 1
        out.append((label if counts[label] == 1 else f"{label}#{counts[label]}", r))
    return out


def emit_table(b: Builder, table: str, rows: list[dict[str, Any]], cols: list[Col], *, texts: tuple[str, ...] = (),
               inputs: Inputs | None = None, source: str = "", total: bool = True,
               total_rates: Mapping[str, str] | None = None) -> None:
    """一张逐项明细表：每行各数字列 + 合计行。

    ``rows`` 每行 ``{"label", 取值键…, "_manual": bool}``；``inputs(row, 取值键)`` 给自动行的上游，缺省记「取自 source」。
    比例列（``=num/den`` 或 ``=sum``）由同一行两格算出；合计行比例按 ``total_rates``：``"rate"`` 按合计两格算、``"sum"`` 各行相加。
    """
    amounts = [c for c in cols if not c[1].startswith("=")]

    def has_content(r: dict[str, Any]) -> bool:
        return any(abs(m.parse_num(r.get(vk))) >= m.TOLERANCE for _c, vk, _n in amounts) or any(text(r.get(t)) for t in texts)

    sums: dict[str, list[tuple[dict[str, Any], float]]] = {c[0]: [] for c in cols}
    keys: dict[str, str] = {}
    for ident, r in row_identities(rows, has_content):
        for col, vk, name in amounts:
            value = m.parse_num(r.get(vk))
            if r.get("_manual"):
                ins = [atom("MANUAL", f"披露表录入 · {r['label'] or '（未命名）'}", round(value, 2))]
                rule = "披露表录入"
            else:
                ins = inputs(r, vk) if inputs else [atom("WP_ROW", f"{source} · {r['label']}", round(value, 2))]
                rule = f"取自 {source}"
            keys[col] = b.add(table, ident, col, value, ins, rule, name)
            sums[col].append((atom("WP_ROW", ident, round(value, 2), keys[col]), value))
        for col, vk, name in cols:
            if not vk.startswith("="):
                continue
            num_col, _sep, den = vk[1:].partition("/")
            value = m.parse_num(r.get(f"_{col}"))
            num = next(c for c in amounts if c[0] == num_col)
            if den in ("", "@"):  # 分母不在本行（前五名占比 / 组合分表账龄占比）：值由调用方算好放在 _{列}
                b.add(table, ident, col, value, [atom("DERIVED", "分子", round(m.parse_num(r.get(num[1])), 2), keys[num_col]),
                                                 atom("DERIVED", "分母", round(m.parse_num(r.get("_den")), 2), r.get("_den_ref"))],
                      r.get("_rule") or "比例", name, digits=6)
                sums[col].append((atom("WP_ROW", ident, round(value, 6), None), value))
            else:
                den_col = next(c for c in amounts if c[0] == den)
                b.add_rate(table, ident, col, (keys[num_col], m.parse_num(r.get(num[1]))),
                           (keys[den], m.parse_num(r.get(den_col[1]))), name, f"{name} = {num[2]} ÷ {den_col[2]} × 100")
    if not total:
        return
    total_keys: dict[str, tuple[str, float]] = {}
    for col, _vk, name in amounts:
        # 只进附注的行有值（全 0 行加不加都一样），合计 = 前端 reduce 全部行
        total_keys[col] = add_total(b, table, col, sums[col], name)
    for col, mode in (total_rates or {}).items():
        name = next(c[2] for c in cols if c[0] == col)
        if mode == "sum":
            add_total(b, table, col, sums[col], name)
        elif mode == "zero":
            b.add(table, TOTAL, col, 0.0, [atom("HINT", "合计行不列示比例", None)], "取 0", name, digits=6)
        else:
            num_col, _sep, den_col = mode.partition("/")
            b.add_rate(table, TOTAL, col, total_keys[num_col], total_keys[den_col], name, f"{name} = 合计两格之比 × 100")


def _balances(detail: list[dict[str, Any]], only_individual: bool) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for r in detail:
        name = text(r.get("customerName"))
        if not name:
            continue
        if only_individual and text(r.get("creditRiskClassification") or r.get("AI")) != "单项计提":
            continue
        out.setdefault(name, []).append(r)
    return out


def individual(b: Builder, detail: list[dict[str, Any]]) -> None:
    user = b.user_rows("individual-rows")
    balances = _balances(detail, True)
    if user:
        rows = [{"label": text(r.get("name")), "endAmount": m.parse_num(r.get("endAmount")),
                 "priorAmount": m.parse_num(r.get("priorAmount")), "provision": m.parse_num(r.get("provision")),
                 "priorProvision": m.parse_num(r.get("priorProvision")), "aging": text(r.get("aging")),
                 "basis": text(r.get("basis")), "_manual": True} for r in user]
    else:
        rows = []
        for r in m._array(b.remarks.get(m.BD_KEYS["individual"])):
            if not (m._truthy(r.get("isSubRow")) and text(r.get("label"))):
                continue
            name = text(r.get("label"))
            hits = balances.get(name, [])
            rows.append({"label": name, "provision": m.parse_num(r.get("currentAudited")),
                         "priorProvision": m.parse_num(r.get("priorAudited")),
                         "endAmount": sum(m.parse_num(h.get("currentAudited")) for h in hits),
                         "priorAmount": sum(m.parse_num(h.get("priorAudited")) for h in hits)})

    def upstream(row: Mapping[str, Any], value_key: str) -> list[dict[str, Any]]:
        name, value = row["label"], m.parse_num(row.get(value_key))
        if value_key in ("provision", "priorProvision"):
            period = "期末审定" if value_key == "provision" else "期初审定"
            return [atom("WP_ROW", f"D2-3 坏账准备 · 单项计提 · {name} · {period}", round(value, 2))]
        field = "currentAudited" if value_key == "endAmount" else "priorAudited"
        hits = balances.get(name, [])
        if not hits:
            return [atom("HINT", f"D2-2 没有「{name}」的单项计提明细行，账面余额为 0（需在 D2-2 填信用风险组合方式或在披露表录入）", None)]
        return [atom("WP_ROW", f"D2-2 · {name} · {'期末审定' if field == 'currentAudited' else '期初审定'}",
                     round(m.parse_num(h.get(field)), 2)) for h in hits]

    source = "D2-3 单项计提子行 + D2-2 同名单项明细"
    if b.variant == "soe":
        emit_table(b, "individual_end", rows, [("end_amount", "endAmount", "期末账面余额"), ("provision", "provision", "期末坏账准备"),
                                               ("loss_rate", "=provision/end_amount", "计提比例")],
                   texts=("aging",), inputs=upstream, source=source, total_rates={"loss_rate": "provision/end_amount"})
        return
    for table, book, prov, name in (("individual_end", "endAmount", "provision", "期末"),
                                    ("individual_prior", "priorAmount", "priorProvision", "上年年末")):
        emit_table(b, table, rows, [("book_amount", book, f"{name}账面余额"), ("provision", prov, f"{name}坏账准备"),
                                    ("loss_rate", "=provision/book_amount", f"{name}预期信用损失率")],
                   texts=("basis",), inputs=upstream, source=source, total_rates={"loss_rate": "provision/book_amount"})


def top5(b: Builder, detail: list[dict[str, Any]], total_audited: float) -> None:
    """前五名：披露表录入 > D2-5 前十名 > D2-2 客户期末审定前 5 名（同额按名称）；占比 = (应收 + 合同资产) ÷ 原值合计。"""
    user = b.user_rows("top5-rows")
    provisions: dict[str, float] = {}
    for r in m._array(b.remarks.get(m.BD_KEYS["individual"])):
        if m._truthy(r.get("isSubRow")) and text(r.get("label")):
            provisions[text(r.get("label"))] = provisions.get(text(r.get("label")), 0.0) + m.parse_num(r.get("currentAudited"))
    balances = _balances(detail, False)
    source = "D2-2 明细表"
    if user:
        rows = [{"label": text(r.get("companyName")), "arAmount": m.parse_num(r.get("arAmount")),
                 "contractAssetAmount": m.parse_num(r.get("contractAssetAmount")),
                 "provision": m.parse_num(r.get("provision")), "_manual": True} for r in user]
    else:
        top10 = [r for r in m._array(b.remarks.get("D2-analysis-top10")) if text(r.get("customerName"))]
        if top10:
            source = "D2-5 分析表 · 期末前十名"
            ranked = sorted(top10, key=lambda r: -m.parse_num(r.get("endBalance")))[:5]
            rows = [{"label": text(r.get("customerName")), "arAmount": m.parse_num(r.get("endBalance")),
                     "contractAssetAmount": 0.0, "provision": 0.0} for r in ranked]
        else:
            totals = {n: sum(m.parse_num(h.get("currentAudited")) for h in hits) for n, hits in balances.items()}
            names = sorted((n for n, v in totals.items() if v != 0), key=lambda n: (-totals[n], n))[:5]
            rows = [{"label": n, "arAmount": totals[n], "contractAssetAmount": 0.0, "provision": provisions.get(n, 0.0)}
                    for n in names]
    den_ref = b.ref("D2-adj", "total", "current-aud")
    for r in rows:
        r["totalAmount"] = r["arAmount"] + r["contractAssetAmount"]
        r["_ratio"] = rate(r["totalAmount"], total_audited) if total_audited else 0.0
        r["_den"], r["_den_ref"], r["_rule"] = total_audited, den_ref, "占比 = (应收账款 + 合同资产) ÷ D2-1 原值合计期末审定 × 100"

    def upstream(row: Mapping[str, Any], value_key: str) -> list[dict[str, Any]]:
        name = row["label"]
        if value_key == "provision":
            if name in provisions and source == "D2-2 明细表":
                return [atom("WP_ROW", f"D2-3 坏账准备 · 单项计提 · {name} · 期末审定", round(provisions[name], 2))]
            return [atom("HINT", f"「{name}」没有逐户坏账准备（组合计提或取自前十名），取 0（需在披露表录入）", None)]
        if value_key == "contractAssetAmount":
            return [atom("HINT", "合同资产不在应收账款底稿，取 0（需在披露表录入）", None)]
        if value_key == "totalAmount":
            return [atom("DERIVED", "应收账款", round(row["arAmount"], 2)), atom("DERIVED", "合同资产", round(row["contractAssetAmount"], 2))]
        if source != "D2-2 明细表":
            return [atom("WP_ROW", f"{source} · {name}", round(row["arAmount"], 2))]
        return [atom("WP_ROW", f"D2-2 · {name} · 期末审定", round(m.parse_num(h.get("currentAudited")), 2))
                for h in balances.get(name, [])] + [atom("HINT", "D2-5 前十名没有录入，按 D2-2 客户期末审定取前 5 名", None)]

    if b.variant == "soe":
        cols = [("ar_amount", "arAmount", "应收账款期末余额"), ("provision", "provision", "坏账准备期末余额"),
                ("ratio", "=ar_amount/@", "占期末余额合计数的比例")]
    else:
        cols = [("ar_amount", "arAmount", "应收账款期末余额"), ("contract_asset_amount", "contractAssetAmount", "合同资产期末余额"),
                ("total_amount", "totalAmount", "应收账款和合同资产期末余额"), ("provision", "provision", "坏账准备期末余额"),
                ("ratio", "=total_amount/@", "占期末余额合计数的比例")]
    emit_table(b, "top5", rows, cols, inputs=upstream, source=source, total_rates={"ratio": "sum"})


def reversal_writeoff(b: Builder, provision_writeoff: float) -> None:
    """转回、核销明细：披露表录入优先，否则取 D2-11（核销检查表）。"""
    soe = b.variant == "soe"
    rev_user = b.user_rows("reversal-rows")
    rev = ([{"label": text(r.get("companyName")), "amount": m.parse_num(r.get("amount")),
             "cumulativeProvision": m.parse_num(r.get("cumulativeProvision")), "_manual": True,
             "t1": text(r.get("reversalReason")), "t2": text(r.get("recoveryMethod")), "t3": text(r.get("originalBasis"))}
            for r in rev_user] if rev_user else
           [{"label": text(r.get("debtorName")), "amount": m.parse_num(r.get("amount")),
             "cumulativeProvision": m.parse_num(r.get("cumulativeProvision")),
             "t1": str(r.get("reason") or ""), "t2": str(r.get("recoveryMethod") or ""), "t3": str(r.get("originalBasis") or "")}
            for r in m._array(b.remarks.get("D2-writeoff-reversal-rows")) if text(r.get("debtorName")) or m.parse_num(r.get("amount"))])
    cols = [("amount", "amount", "转回或收回金额")] + ([("cumulative_provision", "cumulativeProvision", "收回前累计已计提坏账准备")] if soe else [])
    emit_table(b, "reversal", rev, cols, texts=("t1", "t2") if soe else ("t1", "t2", "t3"), source="D2-11 转回明细")
    wo_user = b.user_rows("writeoff-rows")
    wo = ([{"label": text(r.get("companyName")), "amount": m.parse_num(r.get("amount")), "_manual": True,
            "t1": text(r.get("nature")), "t2": text(r.get("reason")), "t3": text(r.get("procedure")), "t4": text(r.get("relatedParty"))}
           for r in wo_user] if wo_user else
          [{"label": text(r.get("debtorName")), "amount": m.parse_num(r.get("amount")),
            "t1": str(r.get("receivableType") or ""), "t2": str(r.get("reason") or ""), "t3": str(r.get("approvalDoc") or ""),
            "t4": str(r.get("isRelatedParty") or "")}
           for r in m._array(b.remarks.get("D2-writeoff-writeoff-rows")) if text(r.get("debtorName")) or m.parse_num(r.get("amount"))])
    emit_table(b, "writeoff", wo, [("amount", "amount", "核销金额")], texts=("t1", "t2", "t3", "t4"), source="D2-11 核销明细")
    if not soe:
        b.add_auto("writeoff_amount", "实际核销的应收账款", "amount", provision_writeoff,
                   [atom("WP_ROW", "D2-3 本期核销合计", round(provision_writeoff, 2))], "D2-3 本期核销合计", "金额",
                   "writeoff:amount")


def portfolio_groups(b: Builder) -> list[dict[str, Any]]:
    """披露表「组合计提项目」各组合 → 附注分表名（同名用组合 id 末 6 位或序号区分，与前端同）。"""
    out, used = [], set()
    for g in b.user_rows("portfolios"):
        name = text(g.get("name"))
        table = f"{PORTFOLIO_PREFIX}{name or '未命名组合'}"
        if table in used:
            suffix = str(g.get("groupId") or "").strip()
            fallback = f"{table}（{suffix[-6:]}）" if suffix else ""
            if fallback and fallback not in used:
                table = fallback
            else:
                i = 2
                while f"{table}（{i}）" in used:
                    i += 1
                table = f"{table}（{i}）"
        used.add(table)
        if b.variant == "soe":
            used.add(f"{table}{SOE_PRIOR_SUFFIX}")
        rows = [r for r in g.get("rows") or [] if isinstance(r, dict)]
        out.append({"name": name, "table": table, "rows": rows})
    return out


def portfolios(b: Builder) -> None:
    """组合计提分表（披露表录入，每组合按账龄段一行；国企期末 / 期初两张）。"""
    for g in portfolio_groups(b):
        rows = []
        for r in g["rows"]:
            rows.append({"label": disclosure_aging_label(str(r.get("key") or ""), str(r.get("label") or ""), b.variant),
                         "endAmount": m.parse_num(r.get("endAmount")), "priorAmount": m.parse_num(r.get("priorAmount")),
                         "provision": m.parse_num(r.get("provision")), "priorProvision": m.parse_num(r.get("priorProvision")),
                         "_manual": True})
        end_total = sum(r["endAmount"] for r in rows)
        prior_total = sum(r["priorAmount"] for r in rows)
        for r in rows:
            r["_end_ratio"], r["_prior_ratio"] = rate(r["endAmount"], end_total), rate(r["priorAmount"], prior_total)
        if b.variant == "soe":
            for table, amt, prov, col, ratio, total, name in (
                (g["table"], "endAmount", "provision", "end", "_end_ratio", end_total, "期末"),
                (f"{g['table']}{SOE_PRIOR_SUFFIX}", "priorAmount", "priorProvision", "prior", "_prior_ratio", prior_total, "期初"),
            ):
                for r in rows:
                    r[f"_{col}_ratio"], r["_den"], r["_den_ref"] = r[ratio], total, None
                    r["_rule"] = "账龄占比 = 本段应收账款 ÷ 本组合应收账款合计 × 100"
                emit_table(b, table, rows, [(f"{col}_amount", amt, f"{name}应收账款"), (f"{col}_provision", prov, f"{name}坏账准备"),
                                            (f"{col}_ratio", f"={col}_amount/@", f"{name}账龄占比")], total=False)
        else:
            emit_table(b, g["table"], rows, [
                ("end_amount", "endAmount", "期末应收账款"), ("end_provision", "provision", "期末坏账准备"),
                ("end_loss_rate", "=end_provision/end_amount", "期末预期信用损失率"),
                ("prior_amount", "priorAmount", "上年年末应收账款"), ("prior_provision", "priorProvision", "上年年末坏账准备"),
                ("prior_loss_rate", "=prior_provision/prior_amount", "上年年末预期信用损失率"),
            ], total=False)


def other_tables(b: Builder) -> None:
    """只能在披露表录入的表：其他组合方法（国企）、终止确认、继续涉入。没有录入行时只有合计（0），来源写明。"""
    if b.variant == "soe":
        rows = [{"label": text(r.get("name")), "endAmount": m.parse_num(r.get("endAmount")),
                 "priorAmount": m.parse_num(r.get("priorAmount")), "provision": m.parse_num(r.get("provision")),
                 "priorProvision": m.parse_num(r.get("priorProvision")), "_manual": True}
                for r in b.user_rows("other-portfolio-rows")]
        emit_table(b, "other_portfolio", rows, [
            ("end_amount", "endAmount", "期末账面余额"), ("end_provision", "provision", "期末坏账准备"),
            ("end_rate", "=end_provision/end_amount", "期末计提比例"),
            ("prior_amount", "priorAmount", "期初账面余额"), ("prior_provision", "priorProvision", "期初坏账准备"),
            ("prior_rate", "=prior_provision/prior_amount", "期初计提比例"),
        ], total_rates={"end_rate": "end_provision/end_amount", "prior_rate": "prior_provision/prior_amount"})
    der = [{"label": text(r.get("companyName")), "amount": m.parse_num(r.get("amount")), "gainLoss": m.parse_num(r.get("gainLoss")),
            "t1": text(r.get("transferMethod")) if b.variant == "listed" else "", "_manual": True}
           for r in b.user_rows("derecognized-rows")]
    emit_table(b, "derecognized", der, [("amount", "amount", "终止确认金额"), ("gain_loss", "gainLoss", "相关利得或损失")], texts=("t1",))
    ci = b.user_rows("continued-involvement-rows")
    if b.variant == "listed":
        rows = [{"label": text(r.get("item")), "assetAmount": m.parse_num(r.get("assetAmount")),
                 "liabilityAmount": m.parse_num(r.get("liabilityAmount")), "t1": text(r.get("transferMethod")), "_manual": True}
                for r in ci]
        emit_table(b, "continued", rows, [("asset_amount", "assetAmount", "资产金额"), ("liability_amount", "liabilityAmount", "负债金额")],
                   texts=("t1",))
        return
    # 国企：资产块与负债块共用一张表、同一项目名出现两次 ⇒ 负债块同名行身份带 #2（与附注里留下的行同序编号）
    assets = [{"label": text(r.get("item")), "amount": m.parse_num(r.get("assetAmount")), "_manual": True} for r in ci]
    liabilities = [{"label": text(r.get("item")), "amount": m.parse_num(r.get("liabilityAmount")), "_manual": True} for r in ci]
    _continued_soe(b, assets, liabilities)


def _continued_soe(b: Builder, assets: list[dict[str, Any]], liabilities: list[dict[str, Any]]) -> None:
    def has_amount(r: dict[str, Any]) -> bool:
        return abs(r["amount"]) >= m.TOLERANCE

    for subtotal, block in (("资产小计", assets), ("负债小计", liabilities)):
        for r in block:
            r["_block"] = subtotal
    named = row_identities(assets + liabilities, has_amount)
    parts: dict[str, list[tuple[dict[str, Any], float]]] = {"资产小计": [], "负债小计": []}
    for ident, r in named:
        k = b.add("continued", ident, "amount", r["amount"],
                  [atom("MANUAL", f"披露表录入 · {r['label'] or '（未命名）'}", round(r["amount"], 2))], "披露表录入", "期末金额")
        parts[r["_block"]].append((atom("WP_ROW", ident, round(r["amount"], 2), k), r["amount"]))
    for subtotal in ("资产小计", "负债小计"):
        add_total(b, "continued", "amount", parts[subtotal], "期末金额", row=subtotal)
