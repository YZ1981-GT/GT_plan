#!/usr/bin/env python
"""审计全链路验收检查（四表入库 → 人员委派 → 公式 → 调整 → 底稿 → 推送 / 披露 → 报表 → Word 附注）。

**只读**：数据库连接设为只读事务；HTTP 只调登录、试算表查询与附注 Word 导出（导出不落库）。
每个阶段输出 通过 / 提示 / 未通过 与明细，任一「未通过」退出码 1。配套文档
``docs/testing/audit-chain-e2e-test-guide.md`` 说明每一步在浏览器里要做的动作与预期。

用法（仓库根执行；默认连 ``settings.DATABASE_URL`` 与本机后端 9980）::

    .venv\\Scripts\\python.exe backend/scripts/e2e/audit_chain_check.py --project-id <项目ID>
    .venv\\Scripts\\python.exe backend/scripts/e2e/audit_chain_check.py --project-id <ID> --year 2025 \\
        --json tmp_chain/result.json --docx-out tmp_chain/notes.docx
    # 只跑部分阶段：--stages 1,4,7

账号默认 admin / admin123，可用环境变量 ``GT_E2E_USER`` / ``GT_E2E_PASSWORD`` 覆盖。
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 中文 Windows 控制台默认 GBK：阶段 8 的明细里有 🔁 等字符，不强制 UTF-8 会
# UnicodeEncodeError 直接中断（与 seed_formula_e2e.py 同一处理）。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):  # 非 TextIOWrapper（被重定向到管道等）
        pass

PASS, WARN, FAIL = "通过", "提示", "未通过"
CENT = Decimal("0.01")


@dataclass
class Check:
    stage: int
    name: str
    status: str
    detail: str = ""
    items: list[str] = field(default_factory=list)


@dataclass
class Ctx:
    project_id: str
    year: int
    base: str
    token: str = ""
    standard: str = ""
    template: str = "soe"
    checks: list[Check] = field(default_factory=list)

    def add(self, stage: int, name: str, status: str, detail: str = "", items: list[str] | None = None) -> None:
        self.checks.append(Check(stage, name, status, detail, list(items or [])[:30]))


# ─── HTTP ───────────────────────────────────────────────────────────────────


def http(ctx: Ctx, method: str, path: str, body: Any = None, raw: bool = False) -> Any:
    headers = {"Content-Type": "application/json"}
    if ctx.token:
        headers["Authorization"] = "Bearer " + ctx.token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(ctx.base + path, method=method, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=600) as resp:
        payload = resp.read()
    if raw:
        return payload
    parsed = json.loads(payload)
    return parsed.get("data", parsed) if isinstance(parsed, dict) else parsed


def login(ctx: Ctx) -> None:
    user = os.environ.get("GT_E2E_USER", "admin")
    pwd = os.environ.get("GT_E2E_PASSWORD", "admin123")
    ctx.token = http(ctx, "POST", "/api/auth/login", {"username": user, "password": pwd})["access_token"]


def dec(v: Any) -> Decimal:
    try:
        return Decimal(str(v)) if v not in (None, "") else Decimal(0)
    except Exception:  # noqa: BLE001
        return Decimal(0)


def money(v: Decimal | float | None) -> str:
    return "-" if v is None else f"{Decimal(str(v)):,.2f}"


# ─── 阶段 1 四表入库 ──────────────────────────────────────────────────────────


_NATURAL = {"asset": "debit", "liability": "credit", "equity": "credit"}


def balance_gap(rows: list[dict], field_name: str, include_pl: bool) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """A − (L + E)；方向与类别天然方向相反的科目（备抵）按负数计；损益类净额并入权益（未结转时）。"""
    a = l_ = e = Decimal(0)
    for r in rows:
        cat = str(r.get("account_category") or "")
        code = str(r.get("standard_account_code") or "")
        v = dec(r.get(field_name))
        if cat in _NATURAL:
            v = v if r.get("direction") == _NATURAL[cat] else -v
            if cat == "asset":
                a += v
            elif cat == "liability":
                l_ += v
            else:
                e += v
        elif include_pl and code[:1] in ("5", "6") and cat in ("revenue", "expense"):
            e += v if r.get("direction") == "credit" else -v
    return a, l_, e, a - (l_ + e)


async def stage1(ctx: Ctx, db) -> list[dict]:
    try:
        rows = http(ctx, "GET", f"/api/projects/{ctx.project_id}/trial-balance?year={ctx.year}&include_movement=true")
    except urllib.error.HTTPError as exc:
        ctx.add(1, "试算表可取数", FAIL, f"HTTP {exc.code}")
        return []
    rows = rows if isinstance(rows, list) else []
    ctx.add(1, "试算表可取数", PASS if rows else FAIL, f"{len(rows)} 行")
    dataset = await db.fetchval(
        "select count(*) from ledger_datasets where project_id=$1 and year=$2 and status::text='active'",
        ctx.project_id, ctx.year)
    ctx.add(1, "有生效数据集", PASS if dataset else FAIL, f"active 数据集 {dataset} 个")
    unmapped = await db.fetchval(
        "select count(distinct account_code) from tb_balance b where b.project_id=$1 and b.year=$2 and not b.is_deleted "
        "and not exists (select 1 from account_mapping m where m.project_id=b.project_id and m.original_account_code=b.account_code "
        "and not m.is_deleted)", ctx.project_id, ctx.year)
    ctx.add(1, "余额表科目全部映射", PASS if not unmapped else WARN, f"未映射原始科目 {unmapped} 个")
    for label, col in (("未审", "unadjusted_amount"), ("期初", "opening_balance")):
        add_balance(ctx, 1, label, rows, col)
    return rows


def add_balance(ctx: Ctx, stage: int, label: str, rows: list[dict], col: str) -> None:
    """A=L+E：先按「已结转」（损益已进未分配利润）算，不平再按「未结转」（损益净额并入权益）算。"""
    a, l_, e, gap = balance_gap(rows, col, False)
    basis = "已结转口径"
    if abs(gap) >= CENT and col != "opening_balance":
        a2, l2, e2, gap2 = balance_gap(rows, col, True)
        if abs(gap2) < CENT:
            a, l_, e, gap, basis = a2, l2, e2, gap2, "未结转口径（损益并入权益）"
    ctx.add(stage, f"{label}资产负债平衡 A=L+E", PASS if abs(gap) < CENT else FAIL,
            f"{basis}：A {money(a)} / L {money(l_)} / E {money(e)} / 差 {money(gap)}")


# ─── 阶段 2 人员与委派 ──────────────────────────────────────────────────────


async def stage2(ctx: Ctx, db) -> None:
    team = await db.fetch(
        "select coalesce(role::text,'') role, count(*) n from project_users where project_id=$1 "
        "and coalesce(is_deleted,false)=false group by 1", ctx.project_id)
    roles = {r["role"]: r["n"] for r in team}
    ctx.add(2, "项目团队已建", PASS if roles else FAIL, "、".join(f"{k or '未设角色'} {v}" for k, v in roles.items()) or "0 人")
    wp = await db.fetchrow(
        "select count(*) total, count(*) filter (where assigned_to is not null) assigned from working_paper "
        "where project_id=$1 and not is_deleted", ctx.project_id)
    ctx.add(2, "已生成底稿", PASS if wp["total"] else FAIL, f"{wp['total']} 份")
    ctx.add(2, "底稿已委派编制人", PASS if wp["assigned"] else WARN,
            f"{wp['assigned']} / {wp['total']} 份有编制人（程序行委派另计）")


# ─── 阶段 3 公式设置 ────────────────────────────────────────────────────────


async def stage3(ctx: Ctx, db) -> None:
    bad = await db.fetch(
        "select report_type::text rt, row_code, row_name, calc_error from financial_report where project_id=$1 and year=$2 "
        "and not is_deleted and calc_error is not null order by 1,2", ctx.project_id, ctx.year)
    ctx.add(3, "报表公式全部可求值", PASS if not bad else FAIL, f"计算失败 {len(bad)} 行",
            [f"{r['rt']} {r['row_code']} {r['row_name']}：{r['calc_error'][:80]}" for r in bad])
    pending = await db.fetchval(
        "select count(*) from formula_pending_items where project_id=$1 and status='pending'", ctx.project_id) \
        if await db.fetchval("select to_regclass('public.formula_pending_items') is not null") else 0
    ctx.add(3, "无待确认的全局公式变更", PASS if not pending else WARN, f"待确认 {pending} 条（公式管理 → 待确认）")


# ─── 阶段 4 调整分录 ────────────────────────────────────────────────────────


async def stage4(ctx: Ctx, db) -> None:
    groups = await db.fetch(
        "select entry_group_id, adjustment_type::text t, review_status::text s, max(description) d, "
        "sum(debit_amount) dr, sum(credit_amount) cr from adjustments where project_id=$1 and year=$2 and not is_deleted "
        "group by 1,2,3", ctx.project_id, ctx.year)
    unbalanced = [g for g in groups if abs(dec(g["dr"]) - dec(g["cr"])) >= CENT]
    ctx.add(4, "每笔分录借贷平衡", PASS if not unbalanced else FAIL, f"{len(groups)} 笔，不平 {len(unbalanced)} 笔",
            [f"{g['d']} 借 {money(dec(g['dr']))} 贷 {money(dec(g['cr']))}" for g in unbalanced])
    open_ = [g for g in groups if g["s"] != "approved"]
    ctx.add(4, "分录全部复核通过（出具前提）", PASS if not open_ else WARN, f"未通过 {len(open_)} 笔",
            [f"[{g['s']}] {g['t'].upper()} {g['d']}" for g in open_])


# ─── 阶段 5 底稿审定表发布 ──────────────────────────────────────────────────


async def stage5(ctx: Ctx, rows: list[dict]) -> None:
    if not rows:
        ctx.add(5, "审定资产负债平衡 A=L+E", FAIL, "试算表取不到数，无法核对")
        return
    add_balance(ctx, 5, "审定", rows, "audited_amount")
    pl = [r for r in rows if str(r.get("standard_account_code") or "")[:1] in ("5", "6")]
    pl_adj = sum(((dec(r.get("aje_adjustment")) + dec(r.get("rje_adjustment")))
                  * (1 if r.get("direction") == "credit" else -1) for r in pl), Decimal(0))
    re_rows = [r for r in rows if str(r.get("standard_account_code") or "").startswith("4104")]
    wp_adj = sum((dec(r.get("wp_adjustment")) for r in re_rows), Decimal(0))
    status = PASS if abs(pl_adj - wp_adj) < CENT else FAIL
    ctx.add(5, "损益调整已经 M6 审定表带入未分配利润", status,
            f"损益类调整净额 {money(pl_adj)}；4104 底稿发布调整 {money(wp_adj)}"
            + ("" if status == PASS else "（M6 审定表「从试算表取数」→「发布到试算表」）"))


# ─── 阶段 6 推送 / 披露表 ───────────────────────────────────────────────────


def _norm_title(name: str) -> str:
    name = re.sub(r"^[一二三四五六七八九十]+、|^[加减]：", "", str(name or "").strip())
    return re.sub(r"[\s（(].*$", "", name.replace(" ", ""))


def _norm_table(s: Any) -> str:
    return "".join(str(s or "").split()).replace("（", "(").replace("）", ")")


async def stage6(ctx: Ctx, db) -> None:
    from app.services.formula_push import note_writer
    from app.services.formula_push.js_compat import read_number
    from app.services.formula_push.rules import load_rules

    reps = await db.fetch(
        "select row_name, current_period_amount amt from financial_report where project_id=$1 and year=$2 and not is_deleted "
        "and report_type::text in ('balance_sheet','income_statement') order by report_type, row_code",
        ctx.project_id, ctx.year)
    by_name: dict[str, Decimal] = {}
    for r in reps:  # 报表同名多行（利润表上下两段）取非零那行
        key, amt = _norm_title(r["row_name"]), dec(r["amt"])
        if key not in by_name or (not by_name[key] and amt):
            by_name[key] = amt
    notes = {r["note_section"]: r for r in await db.fetch(
        "select note_section, section_title, table_data, last_sync_source from disclosure_notes where project_id=$1 "
        "and year=$2 and not is_deleted", ctx.project_id, ctx.year)}
    diff, ok, zero = [], 0, []
    seen: set[str] = set()
    for rule in load_rules():
        if not rule.rule_id.endswith(".note.main") or rule.target.domain != "note":
            continue
        sec = rule.target.sections.get(ctx.template)
        if not sec or sec in seen or sec not in notes:
            continue
        seen.add(sec)
        n = notes[sec]
        td = n["table_data"]
        td = json.loads(td) if isinstance(td, str) else td
        rep = by_name.get(_norm_title(n["section_title"]))
        table, _ = note_writer.locate_table(td or {}, rule.target.resolve_table(ctx.template) or n["section_title"])
        if table is None or rep is None:
            continue
        idx = note_writer.find_total_row(table.rows)
        if idx is None:  # 变动表（未分配利润等）没有合计行：取「期末余额」行
            idx = next((i for i, row in enumerate(table.rows) if re.search(
                r"期末(余额|未分配利润)", note_writer.row_label(row) or "")), None)
        fields = list(getattr(rule.target, "fields", None) or [])
        order = [f for f in ("end_net", "end_book_value", "end_amount") if f in fields] \
            + [f for f in fields if f.startswith("end")] + ["end_amount", "end_book_value"]
        val = None
        if idx is not None:
            for fld in dict.fromkeys(order):
                got, raw, _ = note_writer.read_table_cell(table, table.rows[idx], fld)
                val = read_number(raw) if got else None
                if val is not None:
                    break
        if val is not None and abs(Decimal(str(val)) - rep) < CENT:
            ok += 1
        elif not val and rep:
            zero.append(f"{sec} {n['section_title']}：报表 {money(rep)}，附注合计为空")
        elif val is not None:
            diff.append(f"{sec} {n['section_title']}：报表 {money(rep)} ≠ 附注 {money(val)}")
    ctx.add(6, "附注主表合计 = 报表", PASS if not diff else FAIL, f"一致 {ok}，不一致 {len(diff)}，附注为空 {len(zero)}",
            diff + zero)

    synced = missing = 0
    uncovered: list[str] = []
    for sec, n in sorted(notes.items()):
        td = n["table_data"]
        td = (json.loads(td) if isinstance(td, str) else td) or {}
        if not isinstance(td, dict):
            continue
        tpl = [t.get("name") for t in (td.get("_tables") or []) if isinstance(t, dict)]
        sub = td.get("sub_table_data") if isinstance(td.get("sub_table_data"), dict) else {}
        if not tpl or not sub:
            continue
        synced += 1
        have = {_norm_table(k) for k in sub}
        lost = [t for t in tpl if _norm_table(t) not in have]
        if lost:
            missing += len(lost)
            uncovered.append(f"{sec} {n['section_title']}：{'；'.join(lost)}")
    ctx.add(6, "已接披露表的章节：每张附注表格都有披露表来源", PASS if not uncovered else WARN,
            f"已接 {synced} 节，缺来源表格 {missing} 张", uncovered)


# ─── 阶段 7 报表 ────────────────────────────────────────────────────────────


async def stage7(ctx: Ctx, db, rows: list[dict]) -> None:
    stale = await db.fetch(
        "select report_type::text rt, row_code, row_name from financial_report where project_id=$1 and year=$2 "
        "and not is_deleted and is_stale order by 1,2", ctx.project_id, ctx.year)
    ctx.add(7, "报表无过期行", PASS if not stale else FAIL, f"过期 {len(stale)} 行",
            [f"{r['rt']} {r['row_code']} {r['row_name']}" for r in stale])
    totals = {(_norm_title(r["row_name"])): dec(r["amt"]) for r in await db.fetch(
        "select row_name, current_period_amount amt from financial_report where project_id=$1 and year=$2 and not is_deleted "
        "and report_type::text='balance_sheet' and row_name like '%总计%'", ctx.project_id, ctx.year)}
    a, le = totals.get("资产总计"), totals.get("负债和所有者权益总计")
    if a is None or le is None:
        ctx.add(7, "资产负债表平衡", FAIL, "找不到总计行（先生成报表）")
    else:
        ctx.add(7, "资产负债表平衡", PASS if abs(a - le) < CENT else FAIL, f"资产 {money(a)} / 负债和权益 {money(le)}")
    net = await db.fetchval(
        "select current_period_amount from financial_report where project_id=$1 and year=$2 and not is_deleted "
        "and report_type::text='income_statement' and row_name like '%净利润%' and row_name not like '%归属%' "
        "and row_name not like '%经营%' and current_period_amount is not null and current_period_amount <> 0 "
        "order by row_code limit 1", ctx.project_id, ctx.year)
    tb_np = sum((dec(r.get("audited_amount")) * (1 if r.get("direction") == "credit" else -1)
                 for r in rows if str(r.get("standard_account_code") or "")[:1] in ("5", "6")), Decimal(0))
    # 所得税费用（6801）是借方损益科目，已在损益净额里扣减
    status = PASS if net is not None and abs(dec(net) - tb_np) < CENT else FAIL
    ctx.add(7, "利润表净利润 = 试算表审定损益净额", status, f"利润表 {money(dec(net) if net is not None else None)} / 试算表 {money(tb_np)}")


# ─── 阶段 8 Word 附注与出具门禁 ─────────────────────────────────────────────


def _docx_texts(data: bytes) -> tuple[str, int, int, list[str]]:
    doc = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
    paras = re.findall(r"<w:p[ >].*?</w:p>", doc, flags=re.S)
    heads = sum(1 for p in paras if re.search(r'w:outlineLvl w:val="\d"', p))
    section_bookmarks = re.findall(
        r'<w:bookmarkStart[^>]*w:name="note_section_([^"]+)"', doc
    )
    full = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", doc))
    return full, heads, doc.count("<w:tbl>"), section_bookmarks


async def stage8(ctx: Ctx, db, docx_out: str | None) -> None:
    stale = await db.fetch(
        "select note_section from disclosure_notes where project_id=$1 and year=$2 and not is_deleted and is_stale "
        "order by 1", ctx.project_id, ctx.year)
    ctx.add(8, "附注无过期章节（出具门禁）", PASS if not stale else FAIL, f"过期 {len(stale)} 节（附注页「🔁 全部刷新」）",
            [r["note_section"] for r in stale])
    active_sections = [r["note_section"] for r in await db.fetch(
        "select note_section from disclosure_notes where project_id=$1 and year=$2 and not is_deleted",
        ctx.project_id, ctx.year,
    )]
    # Word 导出会按模板变体 + 报表口径过滤章节。分母必须与导出器同源，不能拿项目内全部活动章节比较：
    # standalone 项目可能保留 consolidated_only 章节作为模板存量，但导出器会正确排除它们。
    from app.services.note_section_catalog import note_applies_to_report_scope

    report_scope = ctx.standard.removeprefix(f"{ctx.template}_") or "standalone"
    eligible_sections = [
        code for code in active_sections
        if note_applies_to_report_scope(code, ctx.template, report_scope)
    ]
    sections = len(eligible_sections)
    try:
        data = http(ctx, "POST", f"/api/disclosure-notes/{ctx.project_id}/{ctx.year}/export-word", {}, raw=True)
    except urllib.error.HTTPError as exc:
        ctx.add(8, "附注 Word 可导出", FAIL, f"HTTP {exc.code}")
        return
    if docx_out:
        Path(docx_out).parent.mkdir(parents=True, exist_ok=True)
        Path(docx_out).write_bytes(data)
    full, heads, tables, section_bookmarks = _docx_texts(data)
    ctx.add(8, "附注 Word 可导出", PASS, f"{len(data):,} 字节，表格 {tables} 张" + (f"，已存 {docx_out}" if docx_out else ""))
    bookmark_set = set(section_bookmarks)
    expected_set = set(eligible_sections)
    missing_sections = sorted(expected_set - bookmark_set)
    extra_sections = sorted(bookmark_set - expected_set)
    duplicate_sections = sorted({code for code in section_bookmarks if section_bookmarks.count(code) > 1})
    exact = (
        heads == sections
        and len(section_bookmarks) == sections
        and not missing_sections
        and not extra_sections
        and not duplicate_sections
    )
    ctx.add(
        8,
        "Word 每个章节标题带大纲级别",
        PASS if exact else FAIL,
        f"标题 {heads} / 章节 {sections} / 章节书签 {len(section_bookmarks)}",
        [f"缺章节：{code}" for code in missing_sections]
        + [f"多章节：{code}" for code in extra_sections]
        + [f"重复章节：{code}" for code in duplicate_sections],
    )
    leftovers = [t for t in ("{{", "}}", "[待填", "TODO", "None", "nan") if t in full]
    ctx.add(8, "Word 无残留占位符", PASS if not leftovers else FAIL, "、".join(leftovers) or "无")
    amounts = await db.fetch(
        "select row_name, current_period_amount amt from financial_report where project_id=$1 and year=$2 and not is_deleted "
        "and report_type::text='balance_sheet' and row_name in ('货币资金','应收账款','存货','未分配利润') "
        "and current_period_amount is not null and current_period_amount <> 0", ctx.project_id, ctx.year)
    lost = [f"{r['row_name']} {money(dec(r['amt']))}" for r in amounts if money(dec(r["amt"])) not in full]
    ctx.add(8, "Word 含报表关键金额", PASS if not lost else FAIL, f"核对 {len(amounts)} 项，缺 {len(lost)} 项", lost)


# ─── 主流程 ────────────────────────────────────────────────────────────────


async def run(args: argparse.Namespace) -> Ctx:
    import asyncpg

    from app.core.config import settings

    ctx = Ctx(project_id=args.project_id, year=args.year or 0, base=args.base.rstrip("/"))
    dsn = str(settings.DATABASE_URL).replace("+asyncpg", "")
    db = await asyncpg.connect(dsn)
    try:
        await db.execute("SET default_transaction_read_only = on")
        proj = await db.fetchrow(
            "select name, template_type::text tt, report_scope::text rs, "
            "coalesce(audit_year, extract(year from audit_period_end)::int) y "
            "from projects where id=$1 and not is_deleted", ctx.project_id)
        if proj is None:
            raise SystemExit(f"项目不存在：{ctx.project_id}")
        ctx.year = ctx.year or proj["y"]
        if not ctx.year:
            raise SystemExit("项目没填审计年度：先在项目信息里填，或用 --year 指定")
        ctx.template = "listed" if (proj["tt"] or "").startswith("listed") else "soe"
        ctx.standard = f"{ctx.template}_{proj['rs'] or 'standalone'}"
        print(f"项目：{proj['name']}（{ctx.standard}，{ctx.year} 年度）")
        login(ctx)
        stages = {int(s) for s in args.stages.split(",")} if args.stages else set(range(1, 9))
        rows = await stage1(ctx, db) if stages & {1, 5, 7} else []
        if 1 not in stages:
            ctx.checks = [c for c in ctx.checks if c.stage != 1]
        if 2 in stages:
            await stage2(ctx, db)
        if 3 in stages:
            await stage3(ctx, db)
        if 4 in stages:
            await stage4(ctx, db)
        if 5 in stages:
            await stage5(ctx, rows)
        if 6 in stages:
            await stage6(ctx, db)
        if 7 in stages:
            await stage7(ctx, db, rows)
        if 8 in stages:
            await stage8(ctx, db, args.docx_out)
    finally:
        await db.close()
    return ctx


STAGE_NAMES = {1: "四表入库", 2: "人员与委派", 3: "公式设置", 4: "调整分录", 5: "底稿审定表发布",
               6: "公式推送 / 披露表", 7: "报表生成", 8: "Word 附注与出具门禁"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--year", type=int, default=None, help="缺省取项目审计年度")
    ap.add_argument("--base", default=os.environ.get("GT_E2E_BASE", "http://127.0.0.1:9980"))
    ap.add_argument("--stages", default="", help="逗号分隔的阶段号，缺省全部（1~8）")
    ap.add_argument("--json", default=None, help="另存完整结果 JSON")
    ap.add_argument("--docx-out", default=None, help="另存导出的附注 Word")
    args = ap.parse_args()
    ctx = asyncio.run(run(args))
    worst = 0
    for stage in sorted({c.stage for c in ctx.checks}):
        print(f"\n【{stage} {STAGE_NAMES[stage]}】")
        for c in (c for c in ctx.checks if c.stage == stage):
            print(f"  [{c.status}] {c.name}：{c.detail}")
            for it in c.items[:10]:
                print(f"        · {it}")
            if len(c.items) > 10:
                print(f"        · …共 {len(c.items)} 项（完整见 --json）")
            worst = max(worst, {PASS: 0, WARN: 0, FAIL: 1}[c.status])
    counts = {s: sum(1 for c in ctx.checks if c.status == s) for s in (PASS, WARN, FAIL)}
    print(f"\n合计：通过 {counts[PASS]}，提示 {counts[WARN]}，未通过 {counts[FAIL]}")
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps({"project_id": ctx.project_id, "year": ctx.year, "standard": ctx.standard,
                                               "counts": counts, "checks": [asdict(c) for c in ctx.checks]},
                                              ensure_ascii=False, indent=2), encoding="utf-8")
    return worst


if __name__ == "__main__":
    sys.exit(main())
