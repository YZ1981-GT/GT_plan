"""CCR 端点 addr_id 一致性守卫（spec cross-wp-edge-addr-id 波次 3，design §六）。

真实数据不 mock：读仓库里的 ``cross_wp_references.json`` / ``global_catalog.json`` /
``sources/acknowledgements.json``，与 ``test_ccr_resolve.py`` 同目录同风格。三件：

1. 命中性：每个非 null addr_id 经 exact_identity 反查命中——cell_of(wp_code, sheet, A1 尾段) ok
   且反算 == 该 addr_id，或表级 addr_id 时 sheet_of 命中同一表段，或整串就是目录 sheet/cell 条目。
   源端点同口径。🔴 判据必须同时核对「反算结果 == 字段值」：只看反算 ok 会让「改坏 addr_id
   字符串」变异恒绿（原三元组仍解析成功）；只看目录条目集合会让「表段在目录 + A1 合法」放行一切。
2. 自洽性：kind=wp 必有非空 addr_id 且其表段 == sheet_of(wp_code, sheet) 的 entry.addr_id；
   unresolved 必有非空 identity_reason 且 addr_id 为 null；cross_module 必有 addr_id 为 null 且
   有 target_type / note_section_code / report_row_code / target_module / 虚拟 wp_code 之一
   （虚拟码——NOTE/REPORT/BS/PL/TB/disclosure——本身即域内身份，见生成器 VIRTUAL_WP_CODES）；
   source 侧只有 wp | unresolved 两态，同口径。
3. 棘轮：ccr_target_unresolved 豁免条目数只降不升，且与 C 类 unresolved 目标逐条对得上
   （照 test_acnr_bypass_ratchet.py 现算冻结值写法）。

变异验证（design §六，非恒绿）见 tmp_crosswp_addr/mutate3.py：三组变异逐个打红、按内存备份还原
后恢复绿；🔴 变异跑必须 -p no:cacheprovider（默认缓存插件在「写变异→秒跑→还原」序列里读到
过期状态会假绿）。
"""
from __future__ import annotations

import json
from pathlib import Path

from app.services.acnr import exact_identity
from app.services.acnr.catalog import CatalogIndex

_BACKEND = Path(__file__).resolve().parents[2]
_CCR = _BACKEND / "data" / "cross_wp_references.json"
_CATALOG = _BACKEND / "data" / "acnr" / "global_catalog.json"
_ACKS = _BACKEND / "data" / "acnr" / "sources" / "acknowledgements.json"
_ACK_KIND_TARGET = "ccr_target_unresolved"

#: 虚拟 wp_code（不是目录里的底稿编码），与生成器 gen_ccr_addr_ids.py 的 VIRTUAL_WP_CODES 同集合。
#: 虚拟码即 cross_module 目标的域内身份（wp_code 本身就说明「这不是底稿域」），
#: 故自洽性判据里虚拟码等价于 target_type / note_section_code / report_row_code / target_module。
_VIRTUAL_WP_CODES = frozenset({"NOTE", "REPORT", "disclosure", "BS", "PL", "TB"})


def _json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _load():
    index = CatalogIndex(_json(_CATALOG))
    refs = _json(_CCR)["references"]
    acks = _json(_ACKS)
    return index, refs, acks


def _targets(refs):
    for r in refs:
        for t_idx, t in enumerate(r.get("targets") or []):
            if isinstance(t, dict):
                yield r, t_idx, t


def _split_addr(aid: str) -> tuple[str, str]:
    """addr_id → (表段, 尾段)。表段 = 前两段（wp_code / sheet_code，可含连字符如 A17-5-5）；
    尾段 = 第三段（A1 地址或空，表级 addr_id 无第三段）。"""
    parts = aid.split("/")
    head = "/".join(parts[:2])
    tail = parts[2] if len(parts) > 2 else ""
    return head, tail


# ─── 1. 命中性 ─────────────────────────────────────────────────────────────────


def test_every_non_null_addr_id_hits_catalog():
    """每个非 null addr_id 必须被 exact_identity 反查命中：cell_of(wp_code, sheet, A1 尾段) ok，
    或表级 addr_id（无尾段）时 sheet_of(wp_code, sheet) ok 且命中其表段，或整串直接是目录条目。

    cell_of / sheet_of 的判定输入用 target 自带的 wp_code/sheet（与生成器 gen_ccr_addr_ids 同源），
    并断言反算出的 addr_id == 字段值（防「输入可解析但 addr_id 写了别的表」）。
    🔴 目录未登记格（in_catalog=False）按设计合法（design §3.2 生成器同款判定），不算不命中。

    变异（内存）：把一条 target 的 wp_code/sheet 改成不存在的表 → cell_of 解析失败 → 必红；
    只改 addr_id 字符串不改判定输入 → 自洽性用例（第 2 件）的 sheet_of 逆推比对打红。
    """
    index, refs, _ = _load()
    sheet_ids = {s["addr_id"] for s in index.sheets_by_addr_id.values()}
    cell_ids = set(index.cells_by_addr_id)
    problems: list[str] = []
    for r, t_idx, t in _targets(refs):
        aid = t.get("addr_id")
        if not aid:
            continue
        tag = f"{r.get('ref_id')} target[{t_idx}] {aid}"
        if aid in sheet_ids or aid in cell_ids:
            continue  # 整串就是目录条目
        head, tail = _split_addr(aid)
        wp_code, sheet = str(t.get("wp_code") or ""), str(t.get("sheet") or "")
        if tail:
            cm = exact_identity.cell_of(wp_code, sheet, tail, index=index)
            if cm.ok and cm.addr_id == aid:
                continue  # cell_of 反算一致（含目录未登记格，in_catalog 不作判据）
            problems.append(f"{tag}: cell_of 反算 {cm.addr_id or cm.state}")
        else:
            sm = exact_identity.sheet_of(wp_code, sheet, index=index)
            if sm.ok and sm.entry is not None and sm.entry["addr_id"] == head:
                continue  # 表级 addr_id：sheet_of 命中同一表段
            got = sm.entry["addr_id"] if sm.ok and sm.entry else sm.state
            problems.append(f"{tag}: sheet_of 反算 {got}")
    for r in refs:
        sa = r.get("source_addr_id")
        if not sa:
            continue
        tag = f"{r.get('ref_id')} source {sa}"
        if sa in sheet_ids or sa in cell_ids:
            continue
        head, tail = _split_addr(sa)
        wp_code, sheet = str(r.get("source_wp") or ""), str(r.get("source_sheet") or "")
        if tail:
            cm = exact_identity.cell_of(wp_code, sheet, tail, index=index)
            if cm.ok and cm.addr_id == sa:
                continue
            problems.append(f"{tag}: cell_of 反算 {cm.addr_id or cm.state}")
        else:
            sm = exact_identity.sheet_of(wp_code, sheet, index=index)
            if sm.ok and sm.entry is not None and sm.entry["addr_id"] == head:
                continue
            got = sm.entry["addr_id"] if sm.ok and sm.entry else sm.state
            problems.append(f"{tag}: sheet_of 反算 {got}")
    assert problems == [], f"非 null addr_id 反查不命中：{problems}"


# ─── 2. 自洽性 ─────────────────────────────────────────────────────────────────


def test_identity_fields_are_self_consistent():
    """addr_id 前两段与 wp_code+sheet 可逆推；unresolved 必有 reason；cross_module 必有域内身份字段。
    变异（内存）：把某条 identity_kind 改成 wp 但 addr_id 留 null → 必红。"""
    index, refs, _ = _load()
    problems: list[str] = []
    for r, t_idx, t in _targets(refs):
        tag = f"{r.get('ref_id')} target[{t_idx}]"
        kind, aid = t.get("identity_kind"), t.get("addr_id")
        if kind == "wp":
            if not aid:
                problems.append(f"{tag}: kind=wp 但 addr_id 为空")
                continue
            sm = exact_identity.sheet_of(t.get("wp_code") or "", t.get("sheet") or "", index=index)
            head, _ = _split_addr(aid)
            if not sm.ok or sm.entry is None:
                problems.append(f"{tag}: sheet_of 反推失败（{sm.state}）但标 kind=wp")
            elif sm.entry["addr_id"] != head:
                problems.append(f"{tag}: sheet_of 反推 {sm.entry['addr_id']} != addr_id 表段 {head}")
        elif kind == "cross_module":
            if aid is not None:
                problems.append(f"{tag}: kind=cross_module 但带 addr_id {aid}")
            if not (t.get("target_type") or t.get("note_section_code") or t.get("report_row_code")
                    or t.get("target_module") or t.get("wp_code") in _VIRTUAL_WP_CODES):
                problems.append(f"{tag}: kind=cross_module 但无 target_type / note_section_code / "
                                "report_row_code / target_module / 虚拟 wp_code 任一域内身份")
        elif kind == "unresolved":
            if aid is not None:
                problems.append(f"{tag}: kind=unresolved 但带 addr_id {aid}")
            if not (t.get("identity_reason") or "").strip():
                problems.append(f"{tag}: kind=unresolved 但 identity_reason 为空")
        else:
            problems.append(f"{tag}: identity_kind 非法或缺失 {kind!r}")
    for r in refs:
        tag = f"{r.get('ref_id')} source"
        identity, sa = r.get("source_identity"), r.get("source_addr_id")
        if identity == "wp":
            if not sa:
                problems.append(f"{tag}: source_identity=wp 但 source_addr_id 为空")
        elif identity == "unresolved":
            if sa is not None:
                problems.append(f"{tag}: source_identity=unresolved 但带 source_addr_id")
            if not (r.get("source_identity_reason") or "").strip():
                problems.append(f"{tag}: source_identity=unresolved 但 source_identity_reason 为空")
        else:
            problems.append(f"{tag}: source_identity 非法或缺失 {identity!r}")
    assert problems == [], "\n".join(problems)


# ─── 3. 棘轮 ───────────────────────────────────────────────────────────────────


def test_ccr_target_unresolved_ratchet_only_decreases():
    """棘轮（2026-12-17 立）：C 类 unresolved 目标必须在豁免清单逐条登记，条目数只降不升。
    冻结于 2026-12-17，现扫 65 条（tmp_crosswp_addr/gen_summary_check.json 的
    ack_target_entries_new=65）。新增无豁免的 unresolved、或删一条豁免使 C 类多于豁免，都打红；
    处置掉一批就同步下调冻结值并注明原因。"""
    FROZEN = 65
    _, refs, acks = _load()
    unresolved = sum(1 for _, _, t in _targets(refs) if t.get("identity_kind") == "unresolved")
    entries = [e for e in acks["entries"] if e.get("kind") == _ACK_KIND_TARGET]
    assert len(entries) <= FROZEN, (
        f"ccr_target_unresolved 豁免条目数 {len(entries)} 超过冻结值 {FROZEN}，"
        "新增 C 类目标须先处置或经用户拍板抬冻结值")
    covered = [c for e in entries for c in e["covers"].get("ccr_ids") or []]
    assert unresolved == len(covered) == len(entries), (
        f"C 类 unresolved 目标 {unresolved} 条 ≠ 豁免覆盖 {len(covered)} 条 ≠ 豁免条目 {len(entries)} 条："
        "新增无豁免的 unresolved 或删豁免都会打红（棘轮，design §六.3）")