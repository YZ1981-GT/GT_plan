"""报表减值准备表错码与应收类净额列示（全局发布，幂等）。

spec: .kiro/specs/d5-d6-d7-formula-hub-linkage/ §9 G3 / §10

- 资产减值准备表（国企两准则 soe_standalone / soe_consolidated）按平台标准科目表改码：
  合同资产减值准备 1412（不存在）→ 1142 + 1231-05；债权投资减值准备 1321（代理业务资产）→ 1505；
  投资性房地产减值准备 1522（不存在）→ 1527；存货跌价准备 1471（合同取得成本）→ 1416 + 1461（两套变体）；
  应收账款坏账准备 1231.02（点号写法取不到）/ 整个 1231 → 1231-02；坏账准备扣掉已在合同资产行的 1231-05；
  使用权资产减值准备补另一族 1653；持有待售资产减值准备两准则同为 1482；合计两准则同为各行之和。
  在建工程 / 生产性生物资产 / 油气资产减值准备在标准科目表没有科目（原写 1604 在建工程原值、1623 公益性生物资产、
  1632 累计折耗）⇒ 置空，需要的项目在本项目公式里按客户科目配置。
- 资产负债表（四个准则）应收票据 / 应收账款 / 预付款项 / 合同资产按净额列示（原值 − 对应坏账 / 减值准备）：
  原先只有 soe_standalone 的票据、账款扣了坏账，listed_standalone 的账款扣整个 1231（连其他应收款 / 票据的坏账一起扣），
  两个合并准则都不扣；合同资产四个准则都不扣（D6-1 与试算表核对的假差异即此）。

经公式同步内核发布（``publish_global``，来源 ``seed``）：全局行版本 +1；**跟随全局的项目随之更新，本项目改过的公式
（项目自身的科目适配）进待确认、不覆盖**。发布后对有效定义变化的项目按审计年度标报表过期并重算。

用法（cwd = backend）::

    ..\\.venv\\Scripts\\python.exe scripts/fix/fix_report_impairment_and_net_receivables.py            # 预览（只读）
    ..\\.venv\\Scripts\\python.exe scripts/fix/fix_report_impairment_and_net_receivables.py --apply --backup <留底.json>

幂等：每个准则固定 ``request_id``，重跑走发布记录回放；已是目标值的公式位不再发布。
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DB_DISABLE_SSL", "True")

DOMAIN = "report"
SOE = ("soe_consolidated", "soe_standalone")
ALL = ("soe_consolidated", "soe_standalone", "listed_consolidated", "listed_standalone")


def _tb(*codes: str, minus: tuple[str, ...] = ()) -> str:
    plus = " + ".join(f"TB('{c}','期末余额')" for c in codes)
    return plus + "".join(f" - TB('{c}','期末余额')" for c in minus)


_IMP_TOTAL = " + ".join(f"ROW('IMP-{n:03d}')" for n in (1, *range(3, 19)))

#: 公式位 → (各准则必须是的行名, 目标定义, 适用准则)。只给要改的字段，其余沿用现行全局（补丁语义）
TARGETS: dict[str, tuple[str, dict, tuple[str, ...]]] = {
    "impairment_provision:IMP-001": ("一、坏账准备", {
        "formula": _tb("1231", minus=("1231-05",)),
        "formula_description": "坏账准备（不含已列在合同资产减值准备行的 1231-05 坏账准备-合同资产）",
    }, SOE),
    "impairment_provision:IMP-002": ("其中：应收账款坏账准备", {
        "formula": _tb("1231-02"), "formula_description": "坏账准备-应收账款",
    }, SOE),
    "impairment_provision:IMP-003": ("二、存货跌价准备", {
        "formula": _tb("1416", "1461"), "formula_description": "存货跌价准备（两套标准科目变体 1416 / 1461）",
    }, SOE),
    "impairment_provision:IMP-004": ("三、合同资产减值准备", {
        "formula": _tb("1142", "1231-05"), "formula_description": "合同资产减值准备 + 坏账准备-合同资产",
    }, SOE),
    "impairment_provision:IMP-007": ("六、持有待售资产减值准备", {
        "formula": _tb("1482"), "formula_description": "持有待售资产减值准备",
    }, SOE),
    "impairment_provision:IMP-008": ("七、债权投资减值准备", {
        "formula": _tb("1505"), "formula_description": "债权投资减值准备",
    }, SOE),
    "impairment_provision:IMP-010": ("九、投资性房地产减值准备", {
        "formula": _tb("1527"), "formula_description": "投资性房地产减值准备",
    }, SOE),
    "impairment_provision:IMP-012": ("十一、在建工程减值准备", {
        "formula": None, "formula_description": "标准科目表没有在建工程减值准备科目，需要的项目在本项目公式里按客户科目配置",
    }, SOE),
    "impairment_provision:IMP-013": ("十二、生产性生物资产减值准备", {
        "formula": None,
        "formula_description": "标准科目表没有生产性生物资产减值准备科目，需要的项目在本项目公式里按客户科目配置",
    }, SOE),
    "impairment_provision:IMP-014": ("十三、油气资产减值准备", {
        "formula": None, "formula_description": "标准科目表没有油气资产减值准备科目，需要的项目在本项目公式里按客户科目配置",
    }, SOE),
    "impairment_provision:IMP-015": ("十四、使用权资产减值准备", {
        "formula": _tb("1643", "1653"), "formula_description": "使用权资产减值准备（两套标准科目变体 1643 / 1653）",
    }, SOE),
    "impairment_provision:IMP-019": ("合计", {
        "formula": _IMP_TOTAL, "formula_description": "各类减值准备之和（不含「其中」行）",
    }, SOE),
    "balance_sheet:BS-005": ("应收票据", {
        "formula": _tb("1121", minus=("1231-01",)), "formula_description": "应收票据 − 坏账准备-应收票据",
    }, ALL),
    "balance_sheet:BS-006": ("应收账款", {
        "formula": _tb("1122", minus=("1231-02",)), "formula_description": "应收账款 − 坏账准备-应收账款",
    }, ALL),
    "balance_sheet:BS-008": ("预付款项", {
        "formula": _tb("1123", minus=("1231-04",)), "formula_description": "预付账款 − 坏账准备-预付账款",
    }, ALL),
    "balance_sheet:BS-011": ("合同资产", {
        "formula": _tb("1141", minus=("1142", "1231-05")),
        "formula_description": "合同资产 − 合同资产减值准备 − 坏账准备-合同资产",
    }, ALL),
}
NOTE = "减值准备表按标准科目表改码、应收类与合同资产按净额列示（spec d5-d6-d7-formula-hub-linkage §10）"
STANDARDS = ALL


def _same_formula(a: str | None, b: str | None) -> bool:
    return (a or "").replace(" ", "") == (b or "").replace(" ", "")


def request_id(standard: str) -> str:
    return f"d567-imp-net-receivables-{standard}"


async def _current_rows(db, standard: str) -> dict[str, object]:
    from app.services.formula_settings.stores import get_store

    return await get_store(DOMAIN).list_global_exact(db, standard)


def build_changes(standard: str, current: dict) -> list[dict]:
    """按现行全局行生成发布变更；行缺失或行名不符即中止（行次编码漂移时不改错行）。"""
    changes = []
    for slot, (row_name, definition, standards) in TARGETS.items():
        if standard not in standards:
            continue
        rec = current.get(slot)
        if rec is None:
            raise SystemExit(f"[{standard}] 找不到 {slot}，中止")
        name = (rec.structure or {}).get("row_name")
        if (name or "").strip() != row_name:
            raise SystemExit(f"[{standard}] {slot} 的行名是 {name!r}，不是 {row_name!r}，中止（行次编码可能漂移）")
        current_formula = (rec.definition or {}).get("formula")
        if _same_formula(current_formula, definition["formula"]):
            continue  # 只差空格（TB('1482', '期末余额')）不算改动，不升版本
        changes.append({"slot_key": slot, "label": rec.label, "definition": dict(definition),
                        "expected_version": rec.version})
    return changes


def _print_preview(standard: str, preview: dict) -> None:
    print(f"\n=== {standard} ===")
    for c in preview["changes"]:
        old = (c.get("old") or {}).get("formula")
        new = (c.get("new") or {}).get("formula")
        print(f"  {c['slot_key']}  v{c['old_version']} → v{c['new_version']}\n    旧：{old}\n    新：{new}")
    if not preview["changes"]:
        print("  已是目标定义，无需发布")
    if preview["version_problems"]:
        print("  版本问题：", preview["version_problems"])
    summary = preview.get("summary") or {}
    print("  项目影响：", summary.get("counts"), "待确认", summary.get("pending_total"))
    for it in preview.get("items") or []:
        print(f"    - {it.get('project_name') or it.get('project_id')}  {it.get('slot_key')}  {it.get('category')}")


async def _propagate(events: list[dict]) -> None:
    """与发布接口同一传播函数：按项目审计年度标报表过期并重算。"""
    import uuid

    from app.services.formula_settings.propagation import PropagationIncomplete, propagate_report
    from app.services.project_audit_year import fetch_project_audit_year_standalone

    for ev in events:
        pid = uuid.UUID(str(ev["project_id"]))
        year = await fetch_project_audit_year_standalone(pid)
        try:
            result = await propagate_report(pid, year, list(ev["slot_keys"]))
        except PropagationIncomplete as exc:
            print(f"  {pid} {year}: 标过期 {exc.detail.get('marked')} 行，重算失败：{exc}")
            continue
        recalculated = result.get("recalculated") or {}
        print(f"  {pid} {year}: 标过期 {result.get('marked')} 行，重算 {recalculated.get('recalculated_count')} 行，"
              f"失败 {recalculated.get('failed_count')} 行"
              + (f"，出错：{result['error']}" if result.get("error") else "")
              + (f"，跳过：{result['skipped']}" if result.get("skipped") else ""))


async def backup(path: Path) -> None:
    """发布前留底（PG ``row_to_json`` 原文）：涉及公式位在全部准则 / 项目层的 report_config 行 +
    全部未删项目的资产负债表 / 减值准备表 financial_report 行（重算会改写其中受影响的行）。"""
    import json

    import sqlalchemy as sa

    from app.core.database import async_session

    pairs = [slot.split(":", 1) for slot in TARGETS]
    async with async_session() as db:
        config = (await db.execute(sa.text(
            "SELECT row_to_json(r)::text FROM report_config r WHERE (r.report_type::text, r.row_code) IN "
            "(SELECT * FROM unnest(CAST(:types AS text[]), CAST(:codes AS text[]))) "
            "ORDER BY r.applicable_standard, r.report_type, r.row_code"),
            {"types": [p[0] for p in pairs], "codes": [p[1] for p in pairs]})).scalars().all()
        reports = (await db.execute(sa.text(
            "SELECT row_to_json(f)::text FROM financial_report f JOIN projects p ON p.id = f.project_id "
            "WHERE p.is_deleted = false AND f.report_type::text IN ('balance_sheet', 'impairment_provision') "
            "ORDER BY f.project_id, f.year, f.report_type, f.row_code"))).scalars().all()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"report_config": [json.loads(t) for t in config],
                                "financial_report": [json.loads(t) for t in reports]},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已留底 {path}：report_config {len(config)} 行，financial_report {len(reports)} 行")


async def main(apply: bool, backup_path: Path | None = None) -> int:
    from app.core.database import async_session, engine
    from app.services.formula_settings.publish import preview_global, publish_global

    if apply and backup_path is None:
        raise SystemExit("--apply 必须同时给 --backup <文件>（发布会重算各项目报表，先留底）")
    try:
        plans: list[tuple[str, list[dict], bool]] = []
        for standard in STANDARDS:
            async with async_session() as db:
                changes = build_changes(standard, await _current_rows(db, standard))
                preview = await preview_global(db, domain=DOMAIN, scope=standard, changes=changes)
                await db.rollback()
            _print_preview(standard, preview)
            if preview["version_problems"]:
                return 2
            plans.append((standard, changes, bool(preview["changes"])))
        if not apply:
            print("\n（预览，未写库；加 --apply --backup <文件> 发布）")
            return 0
        if not any(needed for _s, _c, needed in plans):
            print("\n各准则都已是目标定义，无需发布")
            return 0
        await backup(backup_path)
        events: list[dict] = []
        for standard, changes, needed in plans:
            if not needed:
                continue
            async with async_session() as db:
                result = await publish_global(db, domain=DOMAIN, scope=standard, changes=changes, user_id=None,
                                              request_id=request_id(standard), source="seed", note=NOTE)
                await db.commit()
            events.extend(result.get("events") or [])
            print(f"  [{standard}] 已发布 publish_id={result['publish_id']} 回放={result['idempotent']} "
                  f"版本={result['versions']} 有效定义变化的项目 {len(result.get('events') or [])} 个")
        if events:
            print("\n传播：")
            await _propagate(events)
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="发布并传播（默认只预览）")
    parser.add_argument("--backup", type=Path, help="--apply 时必填：发布前留底文件（JSON）")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.apply, args.backup)))
