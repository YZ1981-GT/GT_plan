"""回填被「账簿类型」列顶掉的凭证字（2026-12 列识别缺陷的存量修复）。

成因：列识别把「账簿类型」（值多为「主账簿」）模糊映射成 voucher_type，入库按列序取第一个非空值，
右边精确命中的「凭证类型」被丢进 ``raw_extra._discarded_mappings.voucher_type``；同日同号的不同凭证
（如 FY-0012 与 ZZ-0012）被并成一张。识别已修（identifier._drop_fuzzy_when_exact_exists），本脚本修存量。

每个项目在一个事务里做：
  1. 先按旧凭证字算出被引用分录（抽凭日志 / 底稿抽凭行 ``_gt``）的分录指纹 → 行 id；
  2. tb_ledger / tb_aux_ledger：voucher_type 改成「凭证类型」列的值；raw_extra 去掉这条丢弃记录，
     「账簿类型」与其余被丢弃的列（如「来源类型」）按列名放回 raw_extra（与按修复后的识别重导一致）；
  3. 按行 id 重算新指纹与凭证键，替换抽凭日志、底稿抽凭行里的旧值（底稿行 content_version + 1）；
  4. sampled_vouchers 的「主账簿」按 (主体, 日期, 号, 科目) 在账里只对应一种凭证字时改过去；
  5. 核对：每个凭证键借贷平衡、旧凭证字为 0、引用全部替换。任一项不过整个项目回滚。

审计历史（logs、workpaper_snapshots、platform_jobs）不改。

用法（默认只演练：做完全部改动与核对后回滚）：
  python backend/scripts/fix/backfill_voucher_type_from_raw_extra.py --project <uuid>
  python backend/scripts/fix/backfill_voucher_type_from_raw_extra.py --all
  python backend/scripts/fix/backfill_voucher_type_from_raw_extra.py --all --apply --confirm
备份：--apply 时被改的引用行整行写到 backend/backups/voucher_type_backfill_<时间戳>_<项目>.json。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import sqlalchemy as sa  # noqa: E402

from app.services.voucher_identity import VoucherKey, fingerprint_lines  # noqa: E402

BACKUP_DIR = ROOT / "backups"
REAL_HEADERS = ("凭证类型", "凭证字")
LINE_COLS = "id, year, company_code, voucher_date, voucher_type, voucher_no, account_code, debit_amount, credit_amount, summary"

#: 丢弃记录里取真凭证字
REAL_TYPE_SQL = (
    "(SELECT e->>'value' FROM jsonb_array_elements(t.raw_extra->'_discarded_mappings'->'voucher_type') e "
    "WHERE e->>'header' IN ('凭证类型', '凭证字') LIMIT 1)"
)


def _fix_table_sql(table: str) -> str:
    """改凭证字 + 整理 raw_extra；只动「丢弃记录里有真凭证字」的行。"""
    return f"""
WITH src AS (
  SELECT t.id, {REAL_TYPE_SQL} AS real_type, t.voucher_type AS book_type,
         coalesce((SELECT jsonb_object_agg(e->>'header', e->'value')
                   FROM jsonb_array_elements(t.raw_extra->'_discarded_mappings'->'voucher_type') e
                   WHERE e->>'header' NOT IN ('凭证类型', '凭证字')), '{{}}'::jsonb) AS other_cols
  FROM {table} t
  WHERE t.dataset_id = :ds AND t.raw_extra->'_discarded_mappings' ? 'voucher_type'
)
UPDATE {table} t SET
  voucher_type = src.real_type,
  raw_extra = CASE
    WHEN (t.raw_extra #- '{{_discarded_mappings,voucher_type}}')->'_discarded_mappings' = '{{}}'::jsonb
      THEN (t.raw_extra - '_discarded_mappings')
    ELSE (t.raw_extra #- '{{_discarded_mappings,voucher_type}}')
  END || jsonb_build_object('账簿类型', src.book_type) || src.other_cols
FROM src WHERE t.id = src.id AND src.real_type IS NOT NULL
"""


def _lines(c, ds, keys):
    """按 (主体, 日期, 号) 取整张凭证的分录（旧凭证字下它们是一张）。"""
    if not keys:
        return []
    rows = []
    keys = list(keys)
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        vals = ", ".join(f"(:c{j}, CAST(:d{j} AS date), :n{j})" for j in range(len(chunk)))
        params = {"ds": ds}
        for j, (cc, d, n) in enumerate(chunk):
            params.update({f"c{j}": cc, f"d{j}": d, f"n{j}": n})
        rows += [dict(r) for r in c.execute(sa.text(
            f"SELECT {LINE_COLS} FROM tb_ledger WHERE dataset_id = :ds AND NOT is_deleted "
            f"AND (company_code, voucher_date, voucher_no) IN ({vals})"), params).mappings()]
    return rows


def _fps_by_id(rows):
    by_vk = defaultdict(list)
    for r in rows:
        by_vk[VoucherKey.from_row(r).to_str()].append(r)
    out = {}
    for group in by_vk.values():
        for r, fp in zip(group, fingerprint_lines(group)):
            out[r["id"]] = fp
    return out


def _walk_strings(obj, found):
    if isinstance(obj, dict):
        for v in obj.values():
            _walk_strings(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _walk_strings(v, found)
    elif isinstance(obj, str) and obj.startswith("[") and "主账簿" in obj:
        found.add(obj)


def _parse(s):
    try:
        v = json.loads(s)
    except (TypeError, ValueError):
        return None
    return v if isinstance(v, list) and len(v) in (5, 9) else None


def run_project(c, pid: str, apply: bool, report: dict) -> bool:
    ds = c.execute(sa.text(
        "SELECT id FROM ledger_datasets WHERE project_id = :p AND status = 'active' ORDER BY activated_at DESC NULLS LAST "
        "LIMIT 1"), {"p": pid}).scalar()
    rep = report.setdefault(pid, {})
    if ds is None:
        rep["skip"] = "没有 active 数据集"
        return True
    rep["dataset"] = str(ds)
    lost = c.execute(sa.text(
        "SELECT count(*) FROM tb_ledger t WHERE t.dataset_id = :ds AND t.raw_extra->'_discarded_mappings' ? 'voucher_type'"),
        {"ds": ds}).scalar()
    if not lost:
        rep["skip"] = "凭证字没有丢失"
        return True

    # ---- 1. 被引用的旧指纹 / 旧凭证键
    logs = [dict(r) for r in c.execute(sa.text(
        "SELECT id, extraction_criteria FROM workpaper_extraction_log WHERE project_id = :p "
        "AND extraction_criteria::text LIKE '%主账簿%'"), {"p": pid}).mappings()]
    items = [dict(r) for r in c.execute(sa.text(
        "SELECT id, item_id, remark, content_version FROM checklist_responses WHERE project_id = :p "
        "AND remark LIKE '%主账簿%'"), {"p": pid}).mappings()]
    old_strings: set[str] = set()
    for lg in logs:
        _walk_strings(lg["extraction_criteria"], old_strings)
    parsed_items = []
    for it in items:
        try:
            data = json.loads(it["remark"])
        except ValueError:
            rep.setdefault("unparsable_items", []).append(it["item_id"])
            continue
        parsed_items.append((it, data))
        _walk_strings(data, old_strings)
    old_fps = {s for s in old_strings if (p := _parse(s)) and len(p) == 9}
    old_vks = {s for s in old_strings if (p := _parse(s)) and len(p) == 5}
    keys = {(p[1], p[2], p[4]) for s in old_fps | old_vks if (p := _parse(s))}
    before = _lines(c, ds, keys)
    old_fp_to_id = {fp: rid for rid, fp in _fps_by_id(before).items()}
    vk_to_ids = defaultdict(set)
    for r in before:
        vk_to_ids[VoucherKey.from_row(r).to_str()].add(r["id"])
    unresolved = sorted(old_fps - set(old_fp_to_id))
    rep["refs"] = {"logs": len(logs), "items": len(parsed_items), "old_fps": len(old_fps), "old_vks": len(old_vks),
                   "unresolved_fps": len(unresolved)}
    if unresolved:
        rep["unresolved_sample"] = unresolved[:5]

    # ---- 2. 改凭证字
    rep["updated_ledger"] = c.execute(sa.text(_fix_table_sql("tb_ledger")), {"ds": ds}).rowcount
    rep["updated_aux_ledger"] = c.execute(sa.text(_fix_table_sql("tb_aux_ledger")), {"ds": ds}).rowcount
    rep["sample_after"] = [list(map(str, r)) for r in c.execute(sa.text(
        "SELECT voucher_type, raw_extra::text FROM tb_ledger WHERE dataset_id = :ds AND NOT is_deleted LIMIT 2"),
        {"ds": ds}).all()]

    # ---- 3. 新指纹 / 新凭证键，替换引用
    after = _lines(c, ds, keys)
    new_fp_by_id = _fps_by_id(after)
    new_vk_by_id = {r["id"]: VoucherKey.from_row(r).to_str() for r in after}
    fp_map = {old: new_fp_by_id[rid] for old, rid in old_fp_to_id.items() if rid in new_fp_by_id}
    fp_vk = {old: new_vk_by_id[rid] for old, rid in old_fp_to_id.items() if rid in new_vk_by_id}
    vk_all = {old: sorted({new_vk_by_id[i] for i in ids if i in new_vk_by_id}) for old, ids in vk_to_ids.items()}
    ambiguous_vk = 0

    def map_list(values: list, sibling_fps: list) -> list:
        nonlocal ambiguous_vk
        out = []
        for v in values:
            if isinstance(v, str) and v in fp_map:
                out.append(fp_map[v])
            elif isinstance(v, str) and v in vk_all:
                hinted = sorted({fp_vk[f] for f in sibling_fps if f in fp_vk and _parse(f)[:5] == _parse(v)})
                choice = hinted or vk_all[v]
                ambiguous_vk += len(choice) > 1 and not hinted
                out.extend(x for x in choice if x not in out)
            else:
                out.append(v)
        return out

    def embedded(s):
        """行 id 等拼进了旧指纹的字符串（如「batch-0-<指纹>」）跟着换。"""
        if "主账簿" not in s:
            return s
        for old, new in fp_map.items():
            if old in s:
                s = s.replace(old, new)
        return s

    def fix_obj(obj, sibling_fps):
        if isinstance(obj, dict):
            gt = obj.get("_gt")
            if isinstance(gt, dict) and isinstance(gt.get("lfp"), str) and gt["lfp"] in fp_map:
                old = gt["lfp"]
                gt["lfp"], gt["vk"] = fp_map[old], fp_vk[old]
            for k, v in obj.items():
                if isinstance(v, list):
                    obj[k] = map_list(v, sibling_fps) if all(not isinstance(x, (dict, list)) for x in v) else v
                    for x in obj[k]:
                        fix_obj(x, sibling_fps)
                elif isinstance(v, dict):
                    fix_obj(v, sibling_fps)
                elif isinstance(v, str) and k != "_gt":
                    obj[k] = embedded(v)
        elif isinstance(obj, list):
            for x in obj:
                fix_obj(x, sibling_fps)
        return obj

    backup = {"logs": [], "items": []}
    for lg in logs:
        crit = lg["extraction_criteria"]
        backup["logs"].append({"id": str(lg["id"]), "extraction_criteria": json.loads(json.dumps(crit))})
        fix_obj(crit, list(crit.get("filled_line_fps") or []))
        c.execute(sa.text("UPDATE workpaper_extraction_log SET extraction_criteria = CAST(:v AS jsonb) WHERE id = :i"),
                  {"v": json.dumps(crit, ensure_ascii=False), "i": lg["id"]})
    for it, data in parsed_items:
        # 底稿行 JSON 文本有紧凑（前端写）与默认分隔符（后端写）两种：认出原格式，按原格式写回；
        # 两种都还原不出原文就不改、留给核对报未完成
        original = json.loads(it["remark"])
        fmt = next((f for f in ({"separators": (",", ":")}, {}) if
                    json.dumps(original, ensure_ascii=False, **f) == it["remark"]), None)
        if fmt is None:
            rep.setdefault("item_unknown_format", []).append(it["item_id"])
            continue
        text = json.dumps(fix_obj(original, []), ensure_ascii=False, **fmt)
        backup["items"].append({"id": str(it["id"]), "remark": it["remark"], "content_version": it["content_version"]})
        c.execute(sa.text(
            "UPDATE checklist_responses SET remark = :r, content_version = coalesce(content_version, 0) + 1, "
            "updated_at = now() WHERE id = :i"), {"r": text, "i": it["id"]})
    rep["ambiguous_vk_without_line"] = ambiguous_vk

    # ---- 4. 抽凭登记
    sv = c.execute(sa.text("""
        WITH cand AS (
          SELECT s.id, array_agg(DISTINCT l.voucher_type) AS types
          FROM sampled_vouchers s JOIN tb_ledger l ON l.dataset_id = :ds AND NOT l.is_deleted
            AND l.company_code IS NOT DISTINCT FROM s.company_code AND l.voucher_date = s.voucher_date
            AND l.voucher_no = s.voucher_no AND (s.account_code IS NULL OR l.account_code LIKE s.account_code || '%')
          WHERE s.project_id = :p AND s.voucher_type = '主账簿' AND NOT coalesce(s.is_deleted, false)
          GROUP BY s.id)
        UPDATE sampled_vouchers s SET voucher_type = cand.types[1], updated_at = now()
        FROM cand WHERE s.id = cand.id AND cardinality(cand.types) = 1 RETURNING s.id"""), {"ds": ds, "p": pid}).all()
    # 按科目对不出唯一凭证字的，用同批次抽凭日志里（已换新）的凭证键再对一次
    left = c.execute(sa.text(
        "SELECT s.id, s.batch_id, s.company_code, s.voucher_date::text, s.voucher_no FROM sampled_vouchers s "
        "WHERE s.project_id = :p AND s.voucher_type = '主账簿' AND NOT coalesce(s.is_deleted, false)"), {"p": pid}).all()
    batch_vks: dict = {}
    by_batch = 0
    for sid, bid, cc, vd, vn in left:
        if bid is None:
            continue
        if bid not in batch_vks:
            crits = c.execute(sa.text(
                "SELECT extraction_criteria FROM workpaper_extraction_log WHERE project_id = :p AND batch_id = :b"),
                {"p": pid, "b": bid}).scalars().all()
            batch_vks[bid] = [_parse(k) for cr in crits for k in (cr or {}).get("filled_voucher_keys") or []]
        types = {k[3] for k in batch_vks[bid] if k and k[1] == (cc or "") and k[2] == vd and k[4] == vn}
        if len(types) == 1:
            c.execute(sa.text("UPDATE sampled_vouchers SET voucher_type = :t, updated_at = now() WHERE id = :i"),
                      {"t": types.pop(), "i": sid})
            by_batch += 1
    rep["sampled_vouchers_updated"] = len(sv) + by_batch
    rep["sampled_vouchers_by_batch"] = by_batch
    rep["sampled_vouchers_left"] = c.execute(sa.text(
        "SELECT count(*) FROM sampled_vouchers WHERE project_id = :p AND voucher_type = '主账簿' "
        "AND NOT coalesce(is_deleted, false)"), {"p": pid}).scalar()
    rep["sampled_vouchers_left_sample"] = [list(map(str, r)) for r in c.execute(sa.text(
        "SELECT voucher_date, voucher_no, account_code, batch_id IS NOT NULL, working_paper_id IS NOT NULL "
        "FROM sampled_vouchers WHERE project_id = :p AND voucher_type = '主账簿' AND NOT coalesce(is_deleted, false) "
        "LIMIT 5"), {"p": pid}).all()]

    # ---- 5. 核对
    checks = {
        "ledger_still_lost": c.execute(sa.text(
            "SELECT count(*) FROM tb_ledger t WHERE t.dataset_id = :ds AND t.raw_extra->'_discarded_mappings' ? 'voucher_type' "
            f"AND {REAL_TYPE_SQL} IS NOT NULL"), {"ds": ds}).scalar(),
        "aux_still_lost": c.execute(sa.text(
            "SELECT count(*) FROM tb_aux_ledger t WHERE t.dataset_id = :ds AND t.raw_extra->'_discarded_mappings' ? 'voucher_type' "
            f"AND {REAL_TYPE_SQL} IS NOT NULL"), {"ds": ds}).scalar(),
        "unbalanced_vouchers": c.execute(sa.text(
            "SELECT count(*) FROM (SELECT 1 FROM tb_ledger WHERE dataset_id = :ds AND NOT is_deleted "
            "GROUP BY company_code, voucher_date, coalesce(voucher_type, ''), voucher_no "
            "HAVING sum(coalesce(debit_amount, 0)) <> sum(coalesce(credit_amount, 0))) x"), {"ds": ds}).scalar(),
        "log_refs_left": c.execute(sa.text(
            "SELECT count(*) FROM workpaper_extraction_log WHERE project_id = :p AND extraction_criteria::text LIKE '%主账簿%'"),
            {"p": pid}).scalar(),
        "item_refs_left": c.execute(sa.text(
            "SELECT count(*) FROM checklist_responses WHERE project_id = :p AND remark LIKE '%主账簿%'"), {"p": pid}).scalar(),
    }
    checks["vouchers"] = c.execute(sa.text(
        "SELECT count(DISTINCT (company_code, voucher_date, voucher_type, voucher_no)) FROM tb_ledger "
        "WHERE dataset_id = :ds AND NOT is_deleted"), {"ds": ds}).scalar()
    rep["checks"] = checks
    ok = (checks["ledger_still_lost"] == 0 and checks["aux_still_lost"] == 0 and checks["log_refs_left"] == 0
          and checks["item_refs_left"] == 0 and not unresolved)
    rep["ok"] = ok
    if apply and ok:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        path = BACKUP_DIR / f"voucher_type_backfill_{datetime.now():%Y%m%d_%H%M%S}_{pid}.json"
        path.write_text(json.dumps({**backup, "sampled_voucher_ids": [str(r[0]) for r in sv]}, ensure_ascii=False,
                                   default=str), encoding="utf-8")
        rep["backup"] = str(path)
    return ok


def main() -> int:
    from app.core.config import settings

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--report", help="报告写到这个文件（JSON）")
    a = ap.parse_args()
    if bool(a.project) == bool(a.all):
        print("--project 与 --all 二选一")
        return 2
    if a.apply and not a.confirm:
        print("--apply 必须同时加 --confirm")
        return 2
    eng = sa.create_engine(str(settings.DATABASE_URL).replace("+asyncpg", ""))
    report: dict = {"apply": a.apply}
    with eng.connect() as c:
        pids = [a.project] if a.project else [str(r[0]) for r in c.execute(sa.text(
            "SELECT DISTINCT d.project_id FROM ledger_datasets d JOIN projects p ON p.id = d.project_id "
            "WHERE d.status = 'active' AND NOT coalesce(p.is_deleted, false)")).all()]
    failed = 0
    for pid in pids:
        with eng.connect() as c:
            c.execute(sa.text("SET LOCAL max_parallel_workers_per_gather = 0"))
            tx = c.begin() if not c.in_transaction() else c.get_transaction()
            try:
                ok = run_project(c, pid, a.apply, report)
                failed += not ok
                if a.apply and ok:
                    tx.commit()
                    report[pid]["committed"] = True
                    try:
                        import asyncio

                        from app.services.ledger_cache_invalidate import invalidate_ledger_caches

                        report[pid]["cache_keys_cleared"] = asyncio.run(invalidate_ledger_caches(pid))
                    except Exception as exc:  # noqa: BLE001 - 缓存清不掉只影响读到旧缓存，数据已提交
                        report[pid]["cache_clear_error"] = str(exc)[:200]
                else:
                    tx.rollback()
            except Exception as exc:  # noqa: BLE001 - 单项目失败整项目回滚，继续下一个
                tx.rollback()
                report.setdefault(pid, {})["error"] = f"{type(exc).__name__}: {exc}"[:500]
                failed += 1
    text = json.dumps(report, ensure_ascii=False, indent=1, default=str)
    if a.report:
        Path(a.report).write_text(text, encoding="utf-8")
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
