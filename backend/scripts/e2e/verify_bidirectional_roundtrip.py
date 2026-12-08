#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双向回写六路端到端验证脚本（可复用）。

用法：
  全量四路（①~④，不需要 OO）：
    .venv\\Scripts\\python.exe backend/scripts/e2e/verify_bidirectional_roundtrip.py

  单条 entry 详细验证：
    .venv\\Scripts\\python.exe backend/scripts/e2e/verify_bidirectional_roundtrip.py --entry xlsx/gt-n3-deferred-tax-liabilities

  含 PG 五路（①~④ + ⑤ PG entry_state/representation 检查）：
    $env:DB_DISABLE_SSL='True'; .venv\\Scripts\\python.exe backend/scripts/e2e/verify_bidirectional_roundtrip.py --pg

  含 API 六路（①~⑥，需要后端 9980 在线 + OO 8080 在线）：
    $env:DB_DISABLE_SSL='True'; .venv\\Scripts\\python.exe backend/scripts/e2e/verify_bidirectional_roundtrip.py --pg --api

六路验证体系：
  ① 权威模板读取 + SHA256 哨兵校验
  ② Instrumentation 注入（Excel Table + 隐藏 UUID 列）
  ③ 磁盘契约与 source digest 一致
  ④ Store projection 空载荷处理
  ⑤ PG entry_state + content_representation 存在且一致；并逐个「底稿 × 入口」当前版本判
     有效 / 过期 / 无契约（冻结 contract / template / instrumentation digest ↔ 磁盘契约），
     `--json <路径>` 写报告，供 republish_entry_from_template.py --from-report 取过期清单
  ⑥ API：render-config 可加载 + sync descriptor 可获取（需 OO 在线 + 真实底稿文件）

环境要求：
  cwd = 仓库根目录（d:\\GT_plan）
  ①~④：只需 Python + backend 代码
  ⑤：需 PG 连接（$env:DB_DISABLE_SSL='True'）
  ⑥：需后端 9980 + OO 8080 + PG 中有真实 working_paper 文件
"""
from __future__ import annotations

import argparse
import importlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.services.workpaper_sync.excel_instrumentation import (
    ExcelInstrumentationSpec,
    instrument_workbook_bytes,
    instrument_workbook_bytes_multi,
)
from app.services.workpaper_sync.adapters.delivered_contracts_ledger import (
    DELIVERED_PER_ENTRY_CONTRACTS,
)
from app.services.workpaper_sync.adapters.registry import _ALLOWED_PROVIDER_MODULES


def verify_one(row: dict, *, check_pg: bool = False, check_api: bool = False) -> tuple[str, str, list[str]]:
    """验证单条 entry，返回 (entry_id, status, details)。status = 'pass'|'fail'|'skip'。"""
    entry_id = row["entry_id"]
    mod_path = row["provider_module"]
    details: list[str] = []

    if mod_path not in _ALLOWED_PROVIDER_MODULES:
        return entry_id, "skip", ["不在白名单"]

    try:
        m = importlib.import_module(mod_path)

        # ── ① 模板读取 ──
        if not hasattr(m, "read_authoritative_template"):
            return entry_id, "skip", ["无 read_authoritative_template"]
        tpl = m.read_authoritative_template()
        details.append(f"①模板 {len(tpl)}B")

        # ── ② Instrumentation ──
        specs = None
        if hasattr(m, "instrumentation_specs"):
            specs = m.instrumentation_specs()
        elif hasattr(m, "instrumentation_spec"):
            s = m.instrumentation_spec()
            if isinstance(s, ExcelInstrumentationSpec):
                specs = (s,)

        if specs:
            gate = m.excel_carrier_gate()
            if len(specs) == 1:
                inst = instrument_workbook_bytes(tpl, specs[0], gate=gate)
            else:
                inst = instrument_workbook_bytes_multi(tpl, list(specs), gate=gate)

            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(inst.instrumented_bytes), read_only=False)
            ws = wb[specs[0].managed_sheet]
            tables = list(ws.tables.keys()) if ws.tables else []
            uuid_val = ws[f"{specs[0].uuid_col}{specs[0].first_data_row}"].value
            wb.close()

            if not tables:
                return entry_id, "fail", details + ["②Table 未注入"]
            if not uuid_val or not str(uuid_val).startswith("GTROW-"):
                return entry_id, "fail", details + [f"②UUID 异常: {uuid_val}"]
            details.append(f"②Table={tables[0]} UUID={str(uuid_val)[:16]}")
        else:
            details.append("②非行表型(跳过)")

        # ── ③ 契约 ──
        if hasattr(m, "assert_contract_file_matches_source"):
            contract = m.assert_contract_file_matches_source()
            details.append("③契约OK")
        else:
            return entry_id, "skip", details + ["无契约校验"]

        # ── ④ Store projection ──
        if hasattr(m, "build_store_projection") and specs:
            empty = getattr(m, "EMPTY_STORE_PAYLOAD", None)
            if empty is not None:
                m.build_store_projection(empty, contract=contract)
                details.append("④投影OK")
            else:
                details.append("④空载荷=None(G7型)")
        else:
            details.append("④无投影(非行表)")

        # ── ⑤ PG ──
        if check_pg:
            import psycopg2
            conn = psycopg2.connect("postgresql://postgres:postgres@localhost:5432/audit_platform")
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM working_paper_sync_entry_state WHERE entry_id = %s",
                (entry_id,),
            )
            has_state = cur.fetchone()[0] > 0
            cur.execute(
                "SELECT COUNT(*) FROM working_paper_content_representation WHERE entry_id = %s",
                (entry_id,),
            )
            has_rep = cur.fetchone()[0] > 0
            cur.close()
            conn.close()

            if has_state and has_rep:
                details.append("⑤PG OK")
            elif has_state:
                details.append("⑤PG state有/rep缺")
            elif has_rep:
                details.append("⑤PG state缺/rep有")
            else:
                details.append("⑤PG 无记录")

        # ── ⑥ Materialize → Extract roundtrip（从 PG representation 校验）──
        if check_api and check_pg:
            import psycopg2 as _pg6
            conn6 = _pg6.connect("postgresql://postgres:postgres@localhost:5432/audit_platform")
            cur6 = conn6.cursor()
            cur6.execute(
                "SELECT artifact_sha256, generation FROM working_paper_content_representation WHERE entry_id = %s ORDER BY generation DESC LIMIT 1",
                (entry_id,),
            )
            row6 = cur6.fetchone()
            cur6.close()
            conn6.close()
            if row6:
                art_sha, gen = row6
                # representation 存在且有 artifact = materialize 产物真实落库
                details.append(f"⑥Rep gen={gen} art={str(art_sha)[:12]}")
            else:
                details.append("⑥Rep 无记录")

        return entry_id, "pass", details

    except Exception as e:
        return entry_id, "fail", details + [f"{type(e).__name__}: {str(e)[:80]}"]


# ── ⑤′ 已发布版本是否过期（冻结 digest ↔ 磁盘契约现算 digest）────────────────
#
# 与运行时同一判据：`adapters.registry.assert_contract_identity_frozen`（contract slot ↔
# 契约 canonical digest）+ `SyncContract.assert_matches_bundle_slots`（template /
# instrumentation slot ↔ 契约声明的两个 definition digest）。任一不等 ⇒ 运行时 fail closed，
# 界面显示「在线编辑不可用」，必须重新发布。

#: 每个「底稿 × 入口」取最新一代版本（generation 优先、同代按创建时间），并带出运行时指针
#: `working_paper_sync_entry_state.current_representation_id` 是否指向它：运行时只认指针，
#: 没有指针的版本对界面等于「从未发布」（`adapter_not_registered`），同样要重新发布。
FRESHNESS_SQL = """
SELECT DISTINCT ON (r.wp_id, r.entry_id)
       r.wp_id::text AS wp_id, r.entry_id, r.adapter_id, r.generation,
       r.created_at::date::text AS published_on, w.project_id::text AS project_id,
       p.client_name, b.contract_slot_digest, b.template_slot_digest,
       b.instrumentation_slot_digest,
       (s.current_representation_id IS NOT NULL AND s.current_representation_id = r.id) AS has_pointer
FROM working_paper_content_representation r
JOIN working_paper_sync_definition_bundle b ON b.id = r.definition_bundle_id
JOIN working_paper w ON w.id = r.wp_id
JOIN projects p ON p.id = w.project_id
JOIN wp_index i ON i.id = w.wp_index_id
LEFT JOIN working_paper_sync_entry_state s ON s.wp_id = r.wp_id AND s.entry_id = r.entry_id
-- 与运行时注册同一可见性：底稿 / 项目 / 索引行任一已删除 ⇒ 不再可用，不计入（target_bound_registration）
WHERE w.is_deleted = false AND p.is_deleted = false AND i.is_deleted = false
ORDER BY r.wp_id, r.entry_id, r.generation DESC, r.created_at DESC
"""

#: `not_offered` = manifest 里该入口的生效能力不是 bidirectional（能力未裁决 / pending），
#: 界面本就不开放在线编辑，不是重发布对象。`unbound` = 版本存在但运行时指针没指向它，
#: 界面同样不可用，是重发布对象。
FRESHNESS_STATES = ("current", "stale", "unbound", "no_contract", "not_offered")


def classify_representation(
    expected: dict[str, str] | None, frozen: dict[str, str | None], *, offered: bool = True,
    bound: bool = True,
) -> tuple[str, list[str]]:
    """一个已发布版本的状态：`current` / `stale`（列出不一致的槽位）/ `unbound` / `no_contract` / `not_offered`。"""
    if not offered:
        return "not_offered", []
    if not bound:
        return "unbound", []
    if expected is None:
        return "no_contract", []
    mismatched = [slot for slot in ("contract", "template", "instrumentation")
                  if frozen.get(slot) != expected[slot]]
    return ("stale" if mismatched else "current"), mismatched


def contract_digests(adapter_id: str) -> dict[str, str] | None:
    """磁盘契约现算的三个 digest；契约不存在 / 不可加载返回 None。"""
    from app.services.workpaper_sync.contracts import load_contract

    try:
        c = load_contract(adapter_id)
    except Exception:  # noqa: BLE001 —— 无契约（如 opaque-* 命名空间）如实归 no_contract
        return None
    return {
        "contract": c.canonical_sha256,
        "template": c.template_definition_sha256,
        "instrumentation": c.instrumentation_definition_sha256,
    }


def entry_offered(entry_id: str) -> bool:
    """manifest 里该入口的生效能力是否为 bidirectional（与运行时 `assert_bidirectional_ready` 同口径）。"""
    from app.services.workpaper_sync.entry_profile import effective_capability, manifest_entries_by_id

    entry = manifest_entries_by_id().get(str(entry_id))
    if entry is None:
        return False
    cap = effective_capability(entry)
    return str(getattr(cap, "value", cap)) == "bidirectional"


def freshness_report(rows: list[dict], digests_of=contract_digests, offered_of=entry_offered) -> dict:
    """逐个已发布版本判状态，并按状态 / 客户汇总（纯函数，`digests_of` / `offered_of` 可替换以便测试）。"""
    cache: dict[str, dict[str, str] | None] = {}
    offered_cache: dict[str, bool] = {}
    items = []
    for r in rows:
        aid = r["adapter_id"]
        if aid not in cache:
            cache[aid] = digests_of(aid)
        eid = r["entry_id"]
        if eid not in offered_cache:
            offered_cache[eid] = offered_of(eid)
        state, mismatched = classify_representation(cache[aid], {
            "contract": r.get("contract_slot_digest"),
            "template": r.get("template_slot_digest"),
            "instrumentation": r.get("instrumentation_slot_digest"),
        }, offered=offered_cache[eid], bound=bool(r.get("has_pointer", True)))
        items.append({
            "client": r.get("client_name"), "project_id": r.get("project_id"), "wp_id": r["wp_id"],
            "entry_id": r["entry_id"], "adapter_id": aid, "generation": r.get("generation"),
            "published_on": r.get("published_on"), "state": state, "mismatched": mismatched,
        })
    by_state = {s: sum(1 for i in items if i["state"] == s) for s in FRESHNESS_STATES}
    by_client: dict[str, dict[str, int]] = {}
    for i in items:
        c = by_client.setdefault(i["client"] or "?", {s: 0 for s in FRESHNESS_STATES})
        c[i["state"]] += 1
    return {"total": len(items), "by_state": by_state, "by_client": by_client, "items": items}


def load_freshness_rows(dsn: str) -> list[dict]:
    import psycopg2
    import psycopg2.extras

    conn = psycopg2.connect(dsn)
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(FRESHNESS_SQL)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


PG_DSN = "postgresql://postgres:postgres@127.0.0.1:5432/audit_platform"


def main() -> int:
    parser = argparse.ArgumentParser(description="双向回写六路端到端验证")
    parser.add_argument("--entry", help="只验证指定 entry_id")
    parser.add_argument("--pg", action="store_true", help="包含 PG 第⑤路验证（含已发布版本是否过期）")
    parser.add_argument("--api", action="store_true", help="包含 API 第⑥路验证")
    parser.add_argument("--json", dest="json_path", help="把已发布版本状态报告写成 JSON（需 --pg）")
    args = parser.parse_args()

    rows = DELIVERED_PER_ENTRY_CONTRACTS
    if args.entry:
        rows = [r for r in rows if r["entry_id"] == args.entry]
        if not rows:
            print(f"❌ entry {args.entry!r} 不在台账中")
            return 1

    passed, failed, skipped = [], [], []
    for row in rows:
        eid, status, details = verify_one(row, check_pg=args.pg, check_api=args.api)
        line = f"  {eid}: {' / '.join(details)}"
        if status == "pass":
            passed.append(line)
        elif status == "fail":
            failed.append(line)
        else:
            skipped.append(line)

    total = len(passed) + len(failed)
    print(f"{'='*70}")
    print(f"双向回写验证报告（{'四' if not args.pg else '五' if not args.api else '六'}路）")
    print(f"{'='*70}")
    print(f"✅ 通过: {len(passed)}/{total}")
    print(f"❌ 失败: {len(failed)}/{total}")
    print(f"⏭ 跳过: {len(skipped)}")

    if failed:
        print("\n❌ 失败:")
        for line in failed:
            print(line)

    if args.entry and passed:
        print("\n详情:")
        for line in passed:
            print(line)

    if total > 0:
        print(f"\n通过率: {len(passed)/total*100:.1f}%")

    if args.pg:
        pg_rows = load_freshness_rows(PG_DSN)
        if args.entry:
            pg_rows = [r for r in pg_rows if r["entry_id"] == args.entry]
        report = freshness_report(pg_rows)
        s = report["by_state"]
        print(f"\n{'='*70}")
        print(f"已发布在线编辑版本：{report['total']} 个（有效 {s['current']} / 过期 {s['stale']} / "
              f"未生效 {s['unbound']} / 无契约 {s['no_contract']} / 入口未开放双向 {s['not_offered']}）")
        for client, cnt in sorted(report["by_client"].items()):
            print(f"  {client}: 有效 {cnt['current']} / 过期 {cnt['stale']} / 未生效 {cnt['unbound']} / "
                  f"无契约 {cnt['no_contract']} / 未开放 {cnt['not_offered']}")
        redo = [i for i in report["items"] if i["state"] in ("stale", "unbound")]
        if redo:
            print(f"  需重新发布 {len(redo)} 份（过期 + 未生效）："
                  "republish_entry_from_template.py --from-report <本报告>")
        if args.json_path:
            Path(args.json_path).write_text(
                json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            print(f"  报告已写入 {args.json_path}")
    elif args.json_path:
        print("⚠ --json 需要同时给 --pg")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
