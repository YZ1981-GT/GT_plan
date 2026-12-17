#!/usr/bin/env python
"""跨底稿引用（CCR）端点 addr_id 生成器（spec cross-wp-edge-addr-id 波次 1，design §三）。

给 ``backend/data/cross_wp_references.json`` 的每条规则就地增补身份字段（只加键、不重排既有键序、
不改任何现有值）：

- 规则级：``source_addr_id`` / ``source_identity``（``wp``|``unresolved``）/ ``source_identity_reason``；
- target 级：``addr_id`` / ``identity_kind``（``wp``|``cross_module``|``unresolved``）/ ``identity_reason``。

身份换算全部经 ``app.services.acnr.ccr_sources``（source 用 ``source_end``；target 逐条经其私有 ``_end``，
因为公开的 ``target_ends`` 会跳过无 ``wp_code`` 的目标——本生成器需要逐 target 判定并给出中文原因），
不自写表名匹配。目录取 ``backend/data/acnr/global_catalog.json``（``CatalogIndex``，与
``scripts/acnr/check_ccr_resolve.py`` 同一读法）。

判定顺序（design §1.4，反序会把带 note_section_code 的跨模块目标误判进 C 类虚增棘轮）：
先 B（``target_type`` ∈ ``CROSS_MODULE_TARGET_TYPES`` 或 无 ``wp_code`` 或 ``wp_code`` ∈ 虚拟码集合
``VIRTUAL_WP_CODES``）→ 再 A（ccr_sources 解析 ok）→ 落空才 C。

C 类目标同时登记进 ``backend/data/acnr/sources/acknowledgements.json`` 的新 kind
``ccr_target_unresolved``（结构照 ``ccr_unresolved``）；B 类跨模块目标是设计内身份，不进豁免。

⚠️ ``wp_code`` 为 ``T1`` 的 3 条 ``ipe_reference`` 目标按 B 类处理（target_type 命中显式集合）：
T1 不在目录属目录未登记，若按 C 类会虚增棘轮；该疑点已在 spec 报告登记。

用法：``--write``（默认）就地增补 + 同步豁免清单；``--check`` 重算比对磁盘，漂移 exit 2；
``--summary-out`` 把 A/B/C 统计与豁免条目数写成 JSON 文件（供棘轮冻结与报告）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.services.acnr import ccr_sources  # noqa: E402
from app.services.acnr.catalog import CatalogIndex  # noqa: E402

CCR_PATH = _BACKEND_ROOT / "data" / "cross_wp_references.json"
ACNR_DIR = _BACKEND_ROOT / "data" / "acnr"
CATALOG_PATH = ACNR_DIR / "global_catalog.json"
ACK_PATH = ACNR_DIR / "sources" / "acknowledgements.json"
REPORT_PATH = ACNR_DIR / "catalog_report.json"

ACK_KIND_TARGET = "ccr_target_unresolved"
ACK_EXPIRES_ON = "2027-04-30"  # 与既有 ccr_unresolved 条目同一到期日惯例
_TODAY = date.today().isoformat()

#: B 类（跨模块）target_type 显式集合（design §1.4，现扫分布为准）。
#: 🔴 新增 target_type 或虚拟码须同批更新此处与 VIRTUAL_WP_CODES，不做「非 A 即 B」兜底。
CROSS_MODULE_TARGET_TYPES: frozenset[str] = frozenset({
    "report_row",          # 报表行（wp_code=REPORT）
    "note_section",        # 附注章节（wp_code=NOTE）
    "ipe_reference",       # IPE 一致性检查（wp_code=T1，目录未登记，按 B 类，见模块文档）
    "disclosure_notes",    # 附注披露（无 wp_code）
    "audit_plan",          # 审计计划
    "audit_report",        # 审计报告
    "trial_balance",       # 试算表
    "financial_report",    # 财务报表
    "adjustments",         # 调整
    "misstatements",       # 错报
    "consolidation",       # 合并
    "cycle_procedures",    # 循环程序
})

#: 虚拟 wp_code（不是目录里的底稿编码）。🔴 新增虚拟码须同批更新此集合。
VIRTUAL_WP_CODES: frozenset[str] = frozenset({"NOTE", "REPORT", "disclosure", "BS", "PL", "TB"})

#: C 类豁免条目 owner：底稿编码首字母 → 循环名（与既有 ccr_unresolved 的 owner 命名法一致）。
_CYCLE_OWNER: dict[str, str] = {
    "A": "A 循环（报表 / 调整）",
    "B": "B 循环（控制了解）",
    "C": "C 循环（控制测试）",
    "D": "D 循环（销售收入）",
    "E": "E 循环（货币资金）",
    "F": "F 循环（采购存货）",
    "G": "G 循环（投资）",
    "H": "H 循环（固定资产）",
    "I": "I 循环（无形资产）",
    "J": "J 循环（职工薪酬）",
    "K": "K 循环（管理费用）",
    "L": "L 循环（筹资）",
    "M": "M 循环（股东权益）",
    "N": "N 循环（税费）",
    "S": "S 循环（专项）",
}

_WP_HEAD_RE = re.compile(r"^([A-Z]+)")

#: 1.5 顺修 4 条自相矛盾的既有 address（design §1.2；编排者 2026-12-17 裁定）：
#: - CW-401：cell 为 null 却写成 ``*`` 三段 → 去掉第三段改两段串；
#: - CW-413：sheet 带尾空格「审定表J1-1 」，address 却少了它 → 按「与三元组逐条一致」口径给 sheet 段补尾空格；
#: - CW-D424-E131 / CW-D424-D27：经核实已是两段串、与三元组（cell=null）一致，design 判「矛盾」的口径不成立，不改值。
#: addr_id 化后 address 是待废弃字段（本批只登记不删，删字段留后续批）。
ADDRESS_FIXES: dict[tuple[str, int], str] = {
    ("CW-401", 0): "D2:审定表D2-1",
    ("CW-413", 0): "J1:审定表J1-1 :现金结算股份支付负债",
}


def _cycle_owner(wp_code: str) -> str:
    m = _WP_HEAD_RE.match(str(wp_code or ""))
    letter = m.group(1)[0] if m else "?"
    return _CYCLE_OWNER.get(letter, f"未归类循环（源底稿 {wp_code}）")


def _end_target(ref_id: str, target: dict, index: CatalogIndex) -> ccr_sources.CcrEnd:
    """逐 target 端点身份：经 ``ccr_sources._end``（公开 ``target_ends`` 会跳过无 wp_code 目标，这里需要逐条判定）。"""
    return ccr_sources._end(ref_id, "target", str(target.get("wp_code") or ""),
                            str(target.get("sheet") or ""), str(target.get("cell") or ""), index)


def _target_kind(target: dict, index: CatalogIndex, ref_id: str) -> tuple[str, str | None, str | None]:
    """单个 target 的 (identity_kind, addr_id, identity_reason)。判定顺序：先 B → 再 A → 落空才 C。"""
    wp_code = str(target.get("wp_code") or "")
    target_type = str(target.get("target_type") or "")
    # ── B 类：跨模块目标（域外身份，不伪造 wp 身份）
    if not wp_code or target_type in CROSS_MODULE_TARGET_TYPES or wp_code in VIRTUAL_WP_CODES:
        return "cross_module", None, "非底稿域目标（跨模块引用，见 target_type / 虚拟底稿编码）"
    # ── A 类：ccr_sources 可解析
    end = _end_target(ref_id, target, index)
    if end.ok and end.addr_id:
        return "wp", end.addr_id, None
    # ── C 类：应为 wp 却解析不出（ccr_sources 中文原因）
    return "unresolved", None, end.reason or ccr_sources.NO_SOURCE_REASON


def _source_identity(ref: dict, index: CatalogIndex) -> tuple[str | None, str, str | None]:
    """源端点身份：source 侧只有 wp | unresolved 两态（无 cross_module）。返回 (addr_id, identity, reason)。"""
    end = ccr_sources.source_end(ref, index)
    if end.ok and end.addr_id:
        return end.addr_id, "wp", None
    return None, "unresolved", end.reason or ccr_sources.NO_SOURCE_REASON


def build(ccr: dict, index: CatalogIndex) -> dict[str, Any]:
    """重算增补后的 CCR 数据（深拷贝，不改入参）。返回 {"data", "stats", "target_unresolved"}。"""
    refs = ccr.get("references") or []
    out_refs: list[dict] = []
    stats = {"rules": 0, "targets": 0, "a_wp": 0, "b_cross_module": 0, "c_unresolved": 0,
             "source_wp": 0, "source_unresolved": 0}
    target_unresolved: list[dict] = []
    for ref in refs:
        r = dict(ref)
        stats["rules"] += 1
        addr_id, identity, reason = _source_identity(ref, index)
        r["source_addr_id"] = addr_id
        r["source_identity"] = identity
        r["source_identity_reason"] = reason
        stats["source_wp" if identity == "wp" else "source_unresolved"] += 1
        new_targets: list[dict] = []
        for t_idx, t in enumerate(ref.get("targets") or []):
            if not isinstance(t, dict):
                new_targets.append(t)
                continue
            stats["targets"] += 1
            kind, t_addr, t_reason = _target_kind(t, index, str(ref.get("ref_id", "?")))
            t2 = dict(t)
            t2["addr_id"] = t_addr
            t2["identity_kind"] = kind
            t2["identity_reason"] = t_reason
            fix = ADDRESS_FIXES.get((str(ref.get("ref_id", "")), t_idx))
            if fix is not None and "address" in t2:
                t2["address"] = fix
            new_targets.append(t2)
            if kind == "wp":
                stats["a_wp"] += 1
            elif kind == "cross_module":
                stats["b_cross_module"] += 1
            else:
                stats["c_unresolved"] += 1
                target_unresolved.append({"ref": ref, "target": t, "reason": t_reason or ""})
        r["targets"] = new_targets
        out_refs.append(r)
    return {"data": {**ccr, "references": out_refs}, "stats": stats, "target_unresolved": target_unresolved}


def build_ack_entries(items: list[dict]) -> list[dict]:
    """C 类豁免条目：结构照 ccr_unresolved（covers.ccr_ids + evidence），id 带 ref 与 target 序号。"""
    entries: list[dict] = []
    for n, item in enumerate(items, start=1):
        ref, tgt = item["ref"], item["target"]
        ref_id = str(ref.get("ref_id", "?"))
        entries.append({
            "covers": {"ccr_ids": [ref_id]},
            "created_on": _TODAY,
            "evidence": {
                "ccr_target": {k: tgt.get(k) for k in ("wp_code", "sheet", "cell", "cell_label")},
                "identity": {"state": "unresolved", "reason": item["reason"]},
                "ccr_source": {k: ref.get(k) for k in ("source_wp", "source_sheet", "source_cell", "source_cell_label")},
            },
            "expires_on": ACK_EXPIRES_ON,
            "id": f"ack-ccr-target-unresolved-{ref_id}-{n}",
            "kind": ACK_KIND_TARGET,
            "owner": _cycle_owner(str(ref.get("source_wp") or "")),
            "reason": f"CCR 目标端点「{tgt.get('wp_code')} / {tgt.get('sheet')}」按统一身份判定不可解析（{item['reason']}）；"
                      "该目标应为底稿目标但目录无法定位（表名不在目录 / 底稿未登记），登记待目录或写法处置（design §3.3）",
        })
    return entries


def _render_json(data: Any) -> bytes:
    """磁盘落盘格式：indent=2 + 不转义中文 + LF + 末尾一个 LF。

    本仓 ``core.autocrlf=true`` 且这两个文件无 .gitattributes eol 规则 ⇒ 磁盘 checkout 呈 CRLF、
    入库 blob 归一为 LF（probe 时看到的 CRLF 即 checkout 形态）。生成器按 LF 写，autocrlf 入库时
    再归一，git diff 干净、--check 幂等（与磁盘 EOL 形态无关，比对时统一读文本）。
    """
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _report_sync(acks: dict) -> dict:
    """catalog_report.json 的 acknowledged 分组镜像豁免清单（只动 acknowledged 组与 summary 计数）。

    发布报告的四组是「已提交时点」的快照；豁免清单增长后若不同步，test_catalog_report_buckets 的
    「acknowledged.items 与清单 entries 逐条相等（含顺序）」会红。顺序 / 字段裁剪口径与
    catalog_report_buckets._acknowledged 完全一致（keep 元组 + sort_keys 序列化排序），其余组逐字节不动。
    """
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    keep = ("id", "kind", "owner", "expires_on", "covers", "head_resolvable_at")
    items = [{k: e[k] for k in keep if k in e} for e in acks["entries"] if isinstance(e, dict)]
    items.sort(key=lambda r: json.dumps(r, ensure_ascii=False, sort_keys=True))
    report["acknowledged"] = {"count": len(items), "items": items}
    report.setdefault("summary", {})["acknowledged"] = len(items)
    return report


def _ensure_ack_description(acks: dict) -> dict:
    """清单 description 里的 kind 枚举须含 ccr_target_unresolved（生成器负责，保证 --write / --check 一致）。"""
    desc = str(acks.get("description") or "")
    if ACK_KIND_TARGET in desc:
        return acks
    old = "seed_semantic_unverified / ccr_unresolved / head_resolvable_errmatch"
    new = "seed_semantic_unverified / ccr_unresolved / ccr_target_unresolved / head_resolvable_errmatch"
    if old not in desc:
        raise RuntimeError("acknowledgements.json 的 description 缺 kind 枚举旧文案，无法自动补 ccr_target_unresolved")
    return {**acks, "description": desc.replace(old, new)}


def run(write: bool, summary_out: Path | None = None) -> int:
    # 统一读文本（universal newlines）：磁盘 EOL 形态受 core.autocrlf 影响（checkout CRLF / 入库 LF），
    # 与落盘内容无关；比对与落盘一律按 _render_json 的 LF 口径。
    ccr_text = CCR_PATH.read_text(encoding="utf-8")
    ack_text = ACK_PATH.read_text(encoding="utf-8")
    index = CatalogIndex(json.loads(CATALOG_PATH.read_text(encoding="utf-8")))
    result = build(json.loads(ccr_text), index)
    stats = result["stats"]

    acks = _ensure_ack_description(json.loads(ack_text))
    old_target_acks = [e for e in acks["entries"] if e.get("kind") == ACK_KIND_TARGET]
    new_entries = build_ack_entries(result["target_unresolved"])
    # 条目顺序与既有发布报告口径一致：先按 catalog_report_buckets._acknowledged 的 keep 字段裁剪 +
    # sort_keys 序列化排序，再把裁剪视图套回完整条目（守卫比的是「报告 items 与清单 entries 的 id 序列相等」）
    keep = ("id", "kind", "owner", "expires_on", "covers", "head_resolvable_at")
    all_entries = [e for e in acks["entries"] if e.get("kind") != ACK_KIND_TARGET] + new_entries
    all_entries.sort(key=lambda e: json.dumps({k: e[k] for k in keep if k in e}, ensure_ascii=False, sort_keys=True))
    ack_out = {**acks, "entries": all_entries}
    # 与磁盘重渲染逐字节比（条目集合的语义比较在「只换顺序、内容相同」时会误判无漂移）
    ack_changed = _render_json(ack_out) != ack_text.encode("utf-8")

    ccr_out = _render_json(result["data"])
    ack_bytes = _render_json(ack_out)
    drift = ccr_out != ccr_text.encode("utf-8") or ack_changed

    summary = {
        "generated_on": _TODAY, "stats": stats,
        "ack_target_entries_new": len(new_entries),
        "ack_target_entries_replaced": len(old_target_acks),
        "ack_entries_total": len(ack_out["entries"]),
        "drift": drift,
    }
    if summary_out:
        summary_out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[gen-ccr-addr] 规则 {stats['rules']} / target {stats['targets']}："
          f"A(wp) {stats['a_wp']} / B(cross_module) {stats['b_cross_module']} / C(unresolved) {stats['c_unresolved']}；"
          f"源 wp {stats['source_wp']} / unresolved {stats['source_unresolved']}")
    print(f"[gen-ccr-addr] 豁免 {ACK_KIND_TARGET}：现清单 {len(old_target_acks)} 条 → 重算 {len(new_entries)} 条"
          f"（清单总条目 {len(ack_out['entries'])}）")

    if not write:
        if not drift:
            print("[gen-ccr-addr] OK — 生成物与磁盘一致（--check 幂等）")
            return 0
        print("[gen-ccr-addr] 漂移：运行 --write 落盘（design §三）", file=sys.stderr)
        return 2

    CCR_PATH.write_bytes(ccr_out)
    ACK_PATH.write_bytes(ack_bytes)
    REPORT_PATH.write_text(
        json.dumps(_report_sync(ack_out), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    print(f"[gen-ccr-addr] 已写出：{CCR_PATH.name} / {ACK_PATH.name} / {REPORT_PATH.name}（报告仅同步 acknowledged 组）")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CCR 端点 addr_id 生成器（spec cross-wp-edge-addr-id）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="就地增补 CCR 与豁免清单（默认）")
    mode.add_argument("--check", action="store_true", help="只校验漂移，漂移 exit 2")
    parser.add_argument("--summary-out", type=Path, default=None,
                        help="把统计与豁免条目数写成 JSON 文件（供棘轮冻结 / 报告）")
    args = parser.parse_args(argv)
    return run(write=not args.check, summary_out=args.summary_out)


if __name__ == "__main__":
    sys.exit(main())