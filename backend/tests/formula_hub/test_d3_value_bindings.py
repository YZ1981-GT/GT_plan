"""D3 值绑定登记守卫（spec d3-formula-center-onboarding-pilot 任务 5.1，R5.1~R5.4）。

``d3_value_bindings.BINDINGS`` 是「元数据 id ↔ 值来源键」的唯一登记。本守卫断言：

1. ``SUBJECTS["D3"]`` 各路径可解析且指向本批实现（design C4）：``sheet_resolver`` / ``shared_sheets`` /
   ``bindings``；D3 无展开维度、不读 checklist；勾稽产出 ``check_producer`` = ``d3_aging_tb_check:subject_checks``
   （spec d3-value-coverage-and-crosscheck 任务 3，方向 a 账龄↔试算表口径，两侧同源已核实）；
   ``item_prefixes=("D3-",)``（R4.1）；
2. 每条 ``meta_id`` 在 ``backend/data/formula_meta/d3.json`` 里存在；D3 全部 id = 值绑定 ∪ 勾稽绑定 ∪
   ``REALTIME``，三者两两不相交（绑定完备性，公式中心每条 id 要么有值要么有明确理由）（R5.1 / R5.3）；
3. 每条绑定 ``(item, row, field)`` 在真实值来源键里有记录（R5.2「钉死真实键」）：键清单 :data:`EXISTING_KEYS`
   取自任务 1 只读采集 ``tmp_d3_formula_onboarding/d3_keys.txt``（Host_WP wp 域去重）；另用
   :func:`d3_value_sources.all_records` 对同一夹具产出做双重验证（产出 ⊇ 真实键的三元组）；键清单现存
   ``tests/fixtures/d3_value_source_keys.txt``（守卫不读 tmp 目录）；
4. 段名与页面权威文案一致（``_NATURE_LABELS`` = ``d3_adjudication.NATURE_ROWS`` 的 label）；
5. 全部 ``labels_source=False``（来源标签由写入方自拼，登记不改标签）（R5.2）；
6. 组装形状（design C5 表）：8 段 / 4 段 / 单值 / 逐行，组装出的 current_values 段名与 label 一致、
   无记录的段 value 为 None（R5.4）；
7. ``REALTIME`` 与绑定不相交、全部理由非空（变异点名）；
8. 模块只依赖标准库与同包纯标准库模块（ast 断言）。

变异全部在进程内构造改过的绑定传入（``dataclasses.replace``），不改磁盘。
"""
from __future__ import annotations

import ast
import dataclasses
import json
import uuid
from collections import Counter
from pathlib import Path

import pytest

from app.services.formula_hub import d3_adjudication as adjm
from app.services.formula_hub import d3_checklist_records as dcr
from app.services.formula_hub import d3_value_bindings as vb
from app.services.formula_hub import d3_value_sources as dvs
from app.services.formula_hub import formula_instance as gi
from app.services.formula_hub import formula_subjects as fs
from app.services.formula_hub.formula_meta import meta_index
from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, EACH_ROW
from tests.formula_hub.test_d1_value_bindings import missing_meta_ids, part_out_of_range

BACKEND = Path(__file__).resolve().parents[2]
META_PATH = BACKEND / "data" / "formula_meta" / "d3.json"
MODULE_PATH = BACKEND / "app" / "services" / "formula_hub" / "d3_value_bindings.py"
#: 真实值来源键快照（入库夹具）。原先读 ``tmp_d3_formula_onboarding/d3_keys.txt``，tmp 目录不入库、用完即删 ⇒
#: 收集阶段 FileNotFoundError、CI 恒红；2026-12-15 按同一口径（Host_WP wp 域 item:row:field 去重）重采入夹具
KEYS_TXT = BACKEND / "tests" / "fixtures" / "d3_value_source_keys.txt"
#: 允许 import 的同包纯标准库模块（本模块只 import ``formula_value_bindings``）
SAME_PACKAGE_PURE_MODULES = frozenset({"app.services.formula_hub.formula_value_bindings"})
STDLIB_WHITELIST = frozenset({"__future__", "dataclasses", "typing"})

WP = "af38d218-0000-0000-0000-000000000000"  # 夹具 wp_id（形状校验不读库）

#: 任务 1 只读采集的 Host_WP wp 域值来源键（item:row:field），守卫钉死真实键。
#: 生成：``GET /api/projects/{pid}/formula-hub/sources?wp_id=af38d218…`` 去重 → ``d3_keys.txt``。
EXISTING_KEYS = frozenset(tuple(line.strip().split(":"))
                          for line in KEYS_TXT.read_text(encoding="utf-8").splitlines() if line.strip())

# ── D3 夹具：能产出全部 6 个绑定条目的最小 checklist 响应 ─────────────────────

_NATURES = [label for _k, label in adjm.NATURE_ROWS]


def _detail_row(nature: str, *, e=10.0, q=20.0, aging=None) -> dict:
    return {"rowId": f"r-{nature}", "customerName": f"客户-{nature}", "nature": nature,
            "priorUnadjusted": e, "priorAdjustment": 0, "priorReclass": 0, "priorAudited": e,
            "endUnadjusted": q, "endAje": 0, "endRje": 0, "endAudited": q,
            "agingPrior": aging or {"within1": 5.0}, "agingAudited": aging or {"within1": 8.0}}


#: 项目账龄段（key, 显示名）——取自真实库项目配置（within1 / y1to2 / y2to3 / over3，旧段名经
#: ``d3_adjudication.aging_row_key`` 映射成审定表 row key ``within-1-year`` / ``1-to-2-years`` 等）
SEGMENTS = (("within1", "1年以内"), ("y1to2", "1-2年"), ("y2to3", "2-3年"), ("over3", "3年以上"))
#: 四类性质各一行 + 审定账龄覆盖全部 4 段，产出 = 真实键三元组（除「为 0 不写」的 R/S/G/F 列）
DETAIL_ROWS = [_detail_row(n, aging={k: float(i + 2) for i, (k, _n) in enumerate(SEGMENTS)})
               for n in _NATURES]
#: ``d3_value_sources.all_records`` 的 ``remarks`` = {条目: 裸 JSON 字符串}（``linkage_d3`` 的
#: ``_read_entries`` 快照去掉版本元组后原样传入；不是 checklist 的 {remark, conclusion} 包装）
RESPONSES = {"D3-det-rows": json.dumps(DETAIL_ROWS, ensure_ascii=False)}


def _checklist_resp(**items) -> dict:
    """批 B/C/D 伴生模块（``d3_checklist_records.records``）的 checklist 响应形状
    （同 ``checklist_value_sources.records`` 的入参：{条目: {remark, conclusion}}）。"""
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


#: 批 B/C/D 夹具：调整分录 2 行（借 3 万+1 万 = 贷 2 万+2 万，平）/ 借贷分拆各 2 行 + 试算表总计格 /
#: 关联方 1 行 / 凭证检查两区块 3 行（1 行「跨期疑点」+ 1 行空标记）+ 抽样参数
CHECKLIST_RESPONSES = _checklist_resp(
    **{
        "D3-aje-rows": [{"rowId": "a1", "debitAmount": 30000, "creditAmount": 20000},
                        {"rowId": "a2", "debitAmount": 10000, "creditAmount": 20000}],
        "D3-ana-debit-rows": [{"rowId": "d1", "amount": 600.0}, {"rowId": "d2", "amount": 400.0}],
        "D3-ana-credit-rows": [{"rowId": "c1", "amount": 700.0}, {"rowId": "c2", "amount": 300.0}],
        "D3-ana-tb-debit-total": "1000",
        "D3-ana-tb-credit-total": "900",
        "D3-rp-rows": [{"rowId": "p1", "partyName": "关联方甲", "priorBalance": 100.0, "credit": 30.0,
                        "debit": 10.0}],
        "D3-vc-current-rows": [{"rowId": "v1", "debitAmount": 100, "creditAmount": 60, "isAbnormal": "跨期疑点",
                                "checkItems": ["a", "b", "c", "d", "e"]},
                               {"rowId": "v2", "debitAmount": 50, "creditAmount": 0, "isAbnormal": ""}],
        "D3-vc-post-rows": [{"rowId": "v3", "debitAmount": 40, "creditAmount": 10, "isAbnormal": "金额不符"}],
        "D3-vc-params": {"targetSampleSize": 4},
    })

#: 真实键里「为 0 不写」的字段 ⇒ 夹具全 0 时不产出，属设计（R5.2 不绑多段非 unadj 列）
ZERO_OMITTED = frozenset({("D3-adj", "nature-other", "current-aje"), ("D3-det-rows", "nature-other", "R")})


def _triples(records) -> set[tuple[str, str, str]]:
    out = set()
    for rec in records:
        parts = rec[0].split(":")
        assert len(parts) == 5 and parts[0] == "wp", f"值键不是 wp:{{wp}}:{{条目}}:{{行}}:{{字段}}：{rec[0]}"
        out.add((parts[2], parts[3], parts[4]))
    return out


def row_matches(pattern: str, row: str) -> bool:
    if pattern == EACH_ROW:
        return row != AGGREGATE_ROW
    if pattern.endswith(EACH_ROW) and "{k}" not in pattern:
        return row != AGGREGATE_ROW and row.startswith(pattern[:-1]) and len(row) > len(pattern) - 1
    if "{k}" in pattern:
        pre, post = pattern.split("{k}", 1)
        return row.startswith(pre) and row.endswith(post) and len(row) > len(pre) + len(post)
    return row == pattern


def produced_triples() -> set[tuple[str, str, str]]:
    """写入方产出：``d3_value_sources.all_records`` 对夹具（明细有行 → 审定表 SUMIF 有数）。"""
    return _triples(dvs.all_records(WP, RESPONSES, None, SEGMENTS))


def unproduced(bindings, produced: set[tuple[str, str, str]]) -> list[str]:
    return [f"{b.item}:{b.row}:{b.field}（{b.meta_id}）" for b in bindings
            if not any(item == b.item and field == b.field and row_matches(b.row, row)
                       for item, row, field in produced)]


def duplicate_label_sources(bindings) -> list[tuple[str, str]]:
    """labels_source=True 的 (item, field) 不唯一（label_ref 反查会歧义）——D3 全 False，恒空但保留通道。"""
    from collections import Counter

    counts = Counter((b.item, b.field) for b in bindings if b.labels_source)
    return sorted(k for k, n in counts.items() if n > 1)


def missing_part_labels(bindings, meta) -> list[str]:
    """一条元数据登记多条非逐行绑定（多段）且 name 只有 1 段 ⇒ 每条绑定必须有 label，
    否则 parts 段名全部退化成同一个 name（段名不可辨识）。"""
    out = []
    by_meta: dict[str, list] = {}
    for b in bindings:
        if b.meta_id in meta and not b.row.endswith("*") and "{k}" not in b.row:
            by_meta.setdefault(b.meta_id, []).append(b)
    for meta_id, group in sorted(by_meta.items()):
        if len(group) > 1 and len(str(meta[meta_id].get("name") or "").split(" / ")) == 1:
            out += [f"{meta_id}[{b.field}]：多段绑定须有 label（name 只有 1 段）"
                    for b in group if not b.label]
    return out


def _no_record(bindings) -> list[str]:
    """绑定在真实键清单里一条记录都匹配不到。后续批次新增的键（真实键采集在写入方落地之前）
    改由写入方产出验证：第二档 5 id 走 :func:`test_second_tier_bindings_match_writer_keys`，
    任务 2 转正 9 id 走 :func:`test_task2_bindings_match_writer_keys`（spec d3-value-coverage-and-crosscheck）。"""
    later = {"d3-2.prior-audited", "d3-2.end-balance", "d3-2.end-audited", "d3-2.recalc-row",
             "d3-1.nature-aging-diff",
             # 任务 2 批 A~D（写入方本轮新增，真实键夹具待任务 4 统一刷新重采）
             "d3-1.change-amount", "d3-3.debit-credit-balance", "d3-4.debit-split-total",
             "d3-4.credit-split-total", "d3-4.split-diff", "d3-6.related-party-end-balance",
             "d3-7.anomaly-rate", "d3-7.anomaly-summary", "d3-7.coverage-feedback",
             # 变动率转正小修（同批产出，走 test_change_rate_writer_values 验证）
             "d3-1.change-rate"}
    first = {b.meta_id for b in bindings} - later
    return [f"{b.meta_id} → {b.item}:{b.row}:{b.field}" for b in bindings
            if b.meta_id in first
            and not any(item == b.item and f == b.field and row_matches(b.row, row)
                        for item, row, f in EXISTING_KEYS)]


def load_meta() -> dict[str, dict]:
    doc = json.loads(META_PATH.read_text(encoding="utf-8"))
    return {str(e["id"]): e for e in doc.get("entries") or [] if e.get("id")}


def non_stdlib_imports(source: str) -> list[str]:
    bad = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            bad += [a.name for a in node.names if a.name.split(".")[0] not in STDLIB_WHITELIST]
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in STDLIB_WHITELIST:
                if not node.level and (node.module or "") in SAME_PACKAGE_PURE_MODULES:
                    continue
                bad.append("." * node.level + (node.module or ""))
    return bad


# ── 1. 登记（design C4） ──────────────────────────────────────────────────────


def test_d3_registration_points_to_this_task():
    spec = fs.SUBJECTS["D3"]
    from app.routers.wp_surfaced_d import D3_SHARED_SHEETS
    from app.services.formula_hub.d3_formula_instance import resolve_d3_sheet_code

    assert fs.resolve(spec.sheet_resolver) is resolve_d3_sheet_code
    assert fs.resolve(spec.shared_sheets) is D3_SHARED_SHEETS
    assert fs.resolve(spec.bindings) is vb.SUBJECT_BINDINGS
    from app.services.formula_hub import d3_aging_tb_check
    assert fs.resolve(spec.check_producer) is d3_aging_tb_check.subject_checks  # spec d3-value-coverage-and-crosscheck
    assert (spec.expand_plugins, spec.facts_loader) == ((), None)
    assert spec.item_prefixes == ("D3-",) and spec.own_node_sheets == ()
    assert "D3" in fs.META_SUBJECTS and all(fs.subject_for_item(b.item) == "D3" for b in vb.BINDINGS)


# ── 2. 绑定完备性 ──────────────────────────────────────────────────────────────


def test_bindings_reference_d3_meta():
    meta = load_meta()
    assert missing_meta_ids(vb.BINDINGS, meta) == []
    assert part_out_of_range(vb.BINDINGS, meta) == []


def test_meta_ids_partition_into_bindings_realtime_check():
    """D3 全部 id = 绑定 ∪ 勾稽 ∪ REALTIME，两两不相交（公式中心没有「既无值也无理由」的 id）。"""
    ids = set(load_meta())
    bound = {b.meta_id for b in vb.BINDINGS}
    chk = set(vb.CHECK_BINDINGS)
    rt = set(vb.REALTIME)
    assert bound & rt == set() and bound & chk == set() and chk & rt == set()
    assert bound | chk | rt == ids
    # 第一档 6 + 第二档 5（B1 / B2）+ 任务 2 转正 9 id（spec d3-value-coverage-and-crosscheck，批 A~D）
    # + 变动率转正 1 id（change-rate 小修，写入方与 change-amount 同批产出）；勾稽 = 账龄↔试算表两条（同 spec 任务 3）
    assert len(bound) == 21
    assert chk == {"d3-1.tb-diff", "d3-1.tb-diff-prior"}


def test_second_tier_bindings_match_writer_keys():
    """第二档 5 id 的绑定键 = 写入方 B1 / B2 产出键（真实产出对夹具逐条验证）。"""
    produced = produced_triples()
    second = [b for b in vb.BINDINGS if b.meta_id in ("d3-2.prior-audited", "d3-2.end-balance", "d3-2.end-audited",
                                                      "d3-2.recalc-row", "d3-1.nature-aging-diff")]
    assert unproduced(second, produced) == []
    # d3-2.recalc-row 4 段（H/O/Q/T），段名全部 label 覆盖
    rr = [b for b in second if b.meta_id == "d3-2.recalc-row"]
    assert [(b.field, b.label, b.part) for b in rr] == [
        ("H", "期初审定", None), ("O", "期末余额", None), ("Q", "期末未审", None), ("T", "期末审定", None)]


def test_task2_bindings_match_writer_keys():
    """任务 2 转正 9 id 的绑定键 = 写入方产出键（批 A 审定表写入方 + 批 B/C/D 伴生模块，对同一夹具逐条验证）。

    真实键夹具 ``d3_value_source_keys.txt`` 采集早于本批写入方 ⇒ 这 9 条不进 :func:`_no_record`，
    改在这里用写入方产出验证「登记键 = 写入方键」（同第二档 5 id 的验证方式）。
    变动率 ``d3-1.change-rate`` 是同批之后的转正小修，写入方与 change-amount 同一函数、同一键族 ⇒
    一并进本用例（不占批 A~D 的 9 id 名额，单独断言）。
    """
    task2 = [b for b in vb.BINDINGS if b.meta_id in {
        "d3-1.change-amount", "d3-3.debit-credit-balance", "d3-4.debit-split-total",
        "d3-4.credit-split-total", "d3-4.split-diff", "d3-6.related-party-end-balance",
        "d3-7.anomaly-rate", "d3-7.anomaly-summary", "d3-7.coverage-feedback"}]
    assert len(task2) == 18  # 批 A 1 + 批 B 4 + 批 C 4 + 批 D 10（行级 1 + 汇总 9：rate 1 + count 2 + coverage 5 + 汇总计数已含）
    # 批 A：审定表写入方（对 D3 明细夹具产出，性质 / 账龄分类行都带 change）
    assert unproduced([b for b in task2 if b.meta_id == "d3-1.change-amount"], produced_triples()) == []
    # 变动率：同一批产出（nature-other 期初 10 → 期末 10 全零 ⇒ 不记；见下方专测），键族与 change 一致 ⇒ 逐行通配命中
    rate = [b for b in vb.BINDINGS if b.meta_id == "d3-1.change-rate"]
    assert len(rate) == 1 and rate[0].unit == "ratio"
    assert unproduced(rate, produced_triples()) == []
    # 批 B/C/D：伴生模块 records（检查表条目夹具）
    checklist_recs = dcr.records(WP, CHECKLIST_RESPONSES)
    checklist_produced = _triples(checklist_recs)
    rest = [b for b in task2 if b.meta_id != "d3-1.change-amount"]
    assert unproduced(rest, checklist_produced) == []
    # 比率字段 unit=ratio 存小数（同 D1-pledge / D1-13 先例）：3 行 1 行「跨期疑点」+ 1 行「金额不符」
    # ⇒ anomalyRate = 2/3（round 4）；已检查金额 = 260
    by_key = {r[0]: r for r in checklist_recs}
    key = lambda field: f"wp:{WP}:D3-vc-current-rows:_aggregate:{field}"  # noqa: E731
    assert by_key[key("anomalyRate")][1] == round(2 / 3, 4)
    assert by_key[key("checkedAmount")][1] == 260.0
    assert by_key[key("countCoverageRate")][1] == 0.75  # 3 行 / 目标 4
    # D3-3 借贷平衡：借 3 万+1 万 = 贷 2 万+2 万 ⇒ 平（精确相等口径）
    aje = lambda field: f"wp:{WP}:D3-aje-rows:_aggregate:{field}"  # noqa: E731
    assert by_key[aje("isBalanced")][1] == 1.0
    # D3-4 分拆：借 600+400=1000 与试算表总计 1000 相等 ⇒ 差异 0；贷 700+300=1000 vs 总计 900 ⇒ 差异 −100
    assert by_key["wp:" + f"{WP}:D3-ana-debit-rows:_aggregate:splitDiff"][1] == 0.0
    assert by_key["wp:" + f"{WP}:D3-ana-credit-rows:_aggregate:splitDiff"][1] == -100.0
    # D3-6 行级期末 = 100 + 30 − 10 = 120
    assert by_key[f"wp:{WP}:D3-rp-rows:p1:endBalance"][1] == 120.0


def test_change_rate_writer_values():
    """变动率转正专测（写入方 adjudication_records 的 change-rate 键族）。

    口径 = D 循环模板 ``calcTemplateChangeRate``（同 D1-1 先例复用 ``template_change_rate``）：
    期初、期末都 0 ⇒ 不记；期初 0、期末正 ⇒ 1；期初 0、期末负 ⇒ 不记（页面 N/A）；其余 = 变动额 ÷ 期初，
    round 4 位。用非对称夹具（性质行不同 期初/期末）让 change 与 change-rate 可区分。
    """
    rows = [
        # nature-other：期初 100 → 期末 150 ⇒ 变动 50、变动率 0.5
        {"rowId": "r1", "customerName": "甲", "nature": "其他", "priorUnadjusted": 100.0,
         "priorAdjustment": 0, "priorReclass": 0, "priorAudited": 100.0,
         "endUnadjusted": 150.0, "endAje": 0, "endRje": 0, "endAudited": 150.0,
         "agingPrior": {"within1": 100.0}, "agingAudited": {"within1": 150.0}},
        # nature-fixed-asset-sales：期初 0 → 期末 0 ⇒ 变动率不记（页面显示空）
        {"rowId": "r2", "customerName": "乙", "nature": "预收销售固定资产款", "priorUnadjusted": 0.0,
         "priorAdjustment": 0, "priorReclass": 0, "priorAudited": 0.0,
         "endUnadjusted": 0.0, "endAje": 0, "endRje": 0, "endAudited": 0.0,
         "agingPrior": {"within1": 0.0}, "agingAudited": {"within1": 0.0}},
        # nature-land-use-right：期初 0 → 期末 80 ⇒ 变动率 1（100%）
        {"rowId": "r3", "customerName": "丙", "nature": "预收销售土地使用权款", "priorUnadjusted": 0.0,
         "priorAdjustment": 0, "priorReclass": 0, "priorAudited": 0.0,
         "endUnadjusted": 80.0, "endAje": 0, "endRje": 0, "endAudited": 80.0,
         "agingPrior": {"within1": 0.0}, "agingAudited": {"within1": 80.0}},
    ]
    resp = {"D3-det-rows": json.dumps(rows, ensure_ascii=False)}
    recs = dvs.all_records(WP, resp, None, SEGMENTS)
    by_key = {r[0]: r for r in recs}
    # 其他：50 / 100 = 0.5（round 4 位）
    assert by_key[f"wp:{WP}:D3-adj:nature-other:change-rate"][1] == 0.5
    # 固定资产款全零 ⇒ 不记（宁缺勿造）
    assert f"wp:{WP}:D3-adj:nature-fixed-asset-sales:change-rate" not in by_key
    # 土地使用权款：期初 0、期末正 ⇒ 1.0
    assert by_key[f"wp:{WP}:D3-adj:nature-land-use-right:change-rate"][1] == 1.0
    # 变动额仍 0 也写（不受变动率影响）
    assert by_key[f"wp:{WP}:D3-adj:nature-fixed-asset-sales:change"][1] == 0.0
    # 绑定 unit=ratio（库内存小数、前端 ×100 显示）
    rate = [b for b in vb.BINDINGS if b.meta_id == "d3-1.change-rate"]
    assert len(rate) == 1 and rate[0].unit == "ratio" and rate[0].field == "change-rate"
    # 从 REALTIME 移出（完备性判据要求不相交，这里显式钉住）
    assert "d3-1.change-rate" not in vb.REALTIME


def test_bindings_have_records_in_existing_keys():
    assert _no_record(vb.BINDINGS) == []


def test_writer_covers_existing_key_triples():
    """写入方产出 ⊇ 真实键三元组（真实键都能由写入方再生，钉死「登记键=写入方键」）；
    例外 = 「为 0 不写」的字段（夹具全 0 不产出，属设计）。"""
    produced = produced_triples()
    real = {t for t in EXISTING_KEYS if t[0].startswith(("D3-adj", "D3-det-rows"))}
    assert real - ZERO_OMITTED <= produced, sorted(real - ZERO_OMITTED - produced)


def test_bindings_do_not_change_source_labels():
    from app.services.formula_hub.formula_value_bindings import label_ref

    assert not any(b.labels_source for b in vb.BINDINGS)
    assert all(label_ref("D3", b.item, b.field) is None for b in vb.BINDINGS)


def test_nature_labels_match_page_copy():
    """段名 = 前端款项性质权威文案（变异「合同无效转销」的教训：标签会出现在公式中心 parts 段名里）。"""
    assert vb._NATURE_LABELS == dict(adjm.NATURE_ROWS)
    assert vb._NATURE_ROWS == tuple(k for k, _ in adjm.NATURE_ROWS)


def test_realtime_reasons_present_and_disjoint():
    bound = {b.meta_id for b in vb.BINDINGS}
    assert bound.isdisjoint(vb.REALTIME)
    for meta_id, reason in vb.REALTIME.items():
        assert isinstance(reason, str) and reason.strip(), f"REALTIME[{meta_id}] 理由为空"
    # 第二档 5 id 已从 REALTIME 移出（任务 5.2 完成）；tb-diff 两条已转结构化勾稽移出（spec d3-value-coverage-and-crosscheck）
    for meta_id in ("d3-2.prior-audited", "d3-2.end-balance", "d3-2.end-audited", "d3-2.recalc-row",
                    "d3-1.nature-aging-diff", "d3-1.tb-diff", "d3-1.tb-diff-prior"):
        assert meta_id not in vb.REALTIME


# ── 3. 组装形状（design C5 表） ───────────────────────────────────────────────


def _snapshot(values: dict[str, float]) -> gi.Snapshot:
    return gi.Snapshot(subject="D3", wp_id=WP, sheets=frozenset({"D3-1", "D3-2"}), values=values,
                       checks={}, checks_at="2026-12-14T00:00:00")


def _by_id(values: dict[str, float]) -> dict[str, dict]:
    meta = gi.load_meta(fs.meta_path("D3"))
    out = gi.build_entries(fs.SUBJECTS["D3"], meta, _snapshot(values), sheet_codes_of=lambda t: [t])
    return {e["id"].split(":")[2]: e for e in out}


def test_assembled_parts_shapes():
    """8 段（分类行审定）/ 4 段（合计）/ 单值（提示、期末未审合计）按登记组装，无记录段 value=None。"""
    values = {f"wp:{WP}:D3-adj:nature-fixed-asset-sales:prior-aud": 11.0,
              f"wp:{WP}:D3-adj:nature-total:prior-aud": 100.0, f"wp:{WP}:D3-adj:nature-total:current-aud": 200.0,
              f"wp:{WP}:D3-adj:aging-total:prior-aud": 99.0, f"wp:{WP}:D3-adj:aging-total:current-aud": 198.0,
              f"wp:{WP}:D3-adj:nature-other:current-aud": 42.0,
              f"wp:{WP}:D3-det-rows:total:Q": 7.0}
    by_id = _by_id(values)
    # 8 段：4 性质 × 期初 / 期末审定，label = 款项性质文案 · 期初/期末；「其他·期末审定」段与
    # contract-liability-hint 是同一个键 ⇒ 该段取到 42.0（双绑定同键属设计：hint 是单值视图）
    audited = by_id["d3-1.audited"]["current_values"]
    assert [(p["label"], p["value"]) for p in audited] == [
        (f"{lbl} · {p}", 11.0 if (lbl, p) == ("预收销售固定资产款", "期初审定")
         else 42.0 if (lbl, p) == ("其他", "期末审定") else None)
        for lbl in _NATURES for p in ("期初审定", "期末审定")]
    # 4 段：按性质 / 按账龄 × 期初 / 期末
    assert [(p["label"], p["value"]) for p in by_id["d3-1.total"]["current_values"]] == [
        ("按性质 · 期初审定", 100.0), ("按性质 · 期末审定", 200.0),
        ("按账龄 · 期初审定", 99.0), ("按账龄 · 期末审定", 198.0)]
    # 单值
    assert by_id["d3-1.contract-liability-hint"]["current_value"] == 42.0
    assert by_id["d3-2.end-unadjusted"]["current_value"] == 7.0
    # 变动率（转正小修）：逐行绑定 ⇒ 无 current_value；本 values 里没有 change-rate 键 ⇒ 无值不产形状
    assert "current_value" not in by_id["d3-1.change-rate"] and "value_summary" not in by_id["d3-1.change-rate"]


def test_assembled_rows_shape():
    """逐行形状出 value_summary（行数 = 有任一绑定字段记录的不同行），不带 current_value。"""
    rows = [_detail_row(n) for n in _NATURES]
    values = {f"wp:{WP}:D3-det-rows:aging-{seg}:agingAudited": float(i + 1)
              for i, seg in enumerate(("within1", "1-to-2"))}
    values |= {f"wp:{WP}:D3-det-rows:aging-over-3:agingPrior": 9.0}
    snap = gi.Snapshot(subject="D3", wp_id=WP, sheets=frozenset({"D3-1", "D3-2"}), values=values, checks={},
                       checks_at="2026-12-14T00:00:00")
    meta = gi.load_meta(fs.meta_path("D3"))
    by_id = {e["id"].split(":")[2]: e for e in gi.build_entries(fs.SUBJECTS["D3"], meta, snap,
                                                                sheet_codes_of=lambda t: [t])}
    summary = by_id["d3-1.aging-from-d3-2"]["value_summary"]
    # 两个字段合计 3 个不同 (条目, row)：aging-within1 / aging-1-to-2（agingAudited）+ aging-over-3（agingPrior）
    assert summary == {"count": 3, "value_key_prefixes": [f"wp:{WP}:D3-det-rows:aging-"]}
    assert "current_value" not in by_id["d3-1.aging-from-d3-2"]


def test_all_bindings_shapes():
    from app.services.formula_hub.formula_value_bindings import shape_of, value_shape

    assert value_shape("D3", "d3-1.audited") == "parts"
    assert value_shape("D3", "d3-1.nature-from-d3-2") == "parts"
    assert value_shape("D3", "d3-1.total") == "parts"
    assert value_shape("D3", "d3-1.aging-from-d3-2") == "rows"
    assert value_shape("D3", "d3-1.contract-liability-hint") == "single"
    assert value_shape("D3", "d3-2.end-unadjusted") == "single"
    # 第二档
    for meta_id in ("d3-2.prior-audited", "d3-2.end-balance", "d3-2.end-audited", "d3-1.nature-aging-diff"):
        assert value_shape("D3", meta_id) == "single"
    assert value_shape("D3", "d3-2.recalc-row") == "parts"
    assert shape_of(()) == "none"


def test_assembled_second_tier_values():
    """B1 合计（0 也写）与 B2 差额方向 = 性质 − 账龄；全零明细也出 4 条 B1 记录。"""
    # B2 方向：性质 105 > 账龄 24 ⇒ 差 81
    rows = [_detail_row(_NATURES[0], e=100.0, q=100.0) for _ in range(3)]
    rows[0]["nature"] = _NATURES[0]
    resp = {"D3-det-rows": json.dumps([{**r, "agingAudited": {"within1": 8.0}} for r in rows], ensure_ascii=False)}
    recs = dvs.all_records(WP, resp, None, SEGMENTS)
    by_key = {r[0]: r for r in recs}
    # 全零明细也出 4 条 B1 记录（H/O/T + 既有 Q；0 也写）
    zero = {"D3-det-rows": json.dumps([_detail_row(_NATURES[0], e=0.0, q=0.0)], ensure_ascii=False)}
    z_recs = dvs.all_records(WP, zero, None, SEGMENTS)
    b1_keys = [k for k, *_ in z_recs if k.endswith((":total:H", ":total:O", ":total:T", ":total:Q"))]
    assert sorted(k.split(":")[-1] for k in b1_keys) == ["H", "O", "Q", "T"]
    z_by_key = {r[0]: r for r in z_recs}
    assert all(z_by_key[k][1] == 0.0 for k in b1_keys)
    # 无明细不出 B1（也不出 B2 的明细侧差异——模型仍按明细行算，但无行时 all_records 不产 B1）
    no_rows = {"D3-det-rows": "[]"}
    nr = dvs.all_records(WP, no_rows, None, SEGMENTS)
    assert not [k for k, *_ in nr if k.endswith((":total:H", ":total:O", ":total:T"))]


# ── 4. 模块纯度 ────────────────────────────────────────────────────────────────


def test_module_imports_stdlib_only():
    assert non_stdlib_imports(MODULE_PATH.read_text(encoding="utf-8")) == []


# ── 5. 变异：改过的登记必须被检出 ──────────────────────────────────────────────


def _replace(of_meta: str, of_field: str | None = None, /, **changes):
    out, done = [], False
    for b in vb.BINDINGS:
        if not done and b.meta_id == of_meta and (of_field is None or b.field == of_field):
            b, done = dataclasses.replace(b, **changes), True
        out.append(b)
    assert done, f"BINDINGS 里没有 {of_meta} {of_field or ''}"
    return out


MUTATIONS = {
    "meta_id 改错": (lambda: _replace("d3-1.total", meta_id="d3-1.no-such-id"), "meta"),
    "字段改成不产出的名字": (lambda: _replace("d3-2.end-unadjusted", field="Qx"), "produced"),
    # 审定表 8 段绑定的字段换成不存在的期间 ⇒ 产出与真实键都匹配不到
    "审定表字段改成不产出的名字": (lambda: _replace("d3-1.audited", field="next-aud"), "produced"),
    "条目改成不产出的条目": (lambda: _replace("d3-2.end-unadjusted", item="D3-det-rowz"), "produced"),
    "逐行前缀写错": (lambda: _replace("d3-1.aging-from-d3-2", row="agingz-*"), "produced"),
    # 单值条目登记成逐行（前缀写错）⇒ 固定行键不再被逐行 pattern 命中（变异双通道：产出 + 真实键）
    "聚合值登记成逐行": (lambda: _replace("d3-1.contract-liability-hint", row="othr-*"), "produced"),
    "真实键清单里匹配不到": (lambda: _replace("d3-1.total", row="nature-totals"), "keys"),
    # 变动率（转正小修）：字段写错 ⇒ 逐行产出匹配不到
    "变动率字段写错": (lambda: _replace("d3-1.change-rate", field="rate"), "produced"),
    # 第二档：B1 合计键写到不产出的行（total 是固定行）
    "第二档合计行写错": (lambda: _replace("d3-2.prior-audited", row="totals"), "produced"),
    "第二档差额方向字段写错": (lambda: _replace("d3-1.nature-aging-diff", field="prior-diff"), "produced"),
    "第二档 recalc-row 段名缺失": (lambda: _replace("d3-2.recalc-row", "Q", label=None), "partlabel"),
}


def test_mutation_bad_nature_label_detected():
    """段名改回「合同无效转销」必须红（真实缺陷回归：段名会直接显示在公式中心 parts 里）。"""
    assert vb._NATURE_LABELS == dict(adjm.NATURE_ROWS)
    mutated = {**vb._NATURE_LABELS, "contract-invalid": "合同无效转销"}
    assert mutated != dict(adjm.NATURE_ROWS)


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_mutation_is_detected(name):
    build, check = MUTATIONS[name]
    bindings = build()
    meta = load_meta()
    found = {
        "meta": missing_meta_ids(bindings, meta),
        "produced": unproduced(bindings, produced_triples()),
        "keys": _no_record(bindings),
        "labels": duplicate_label_sources(bindings),
        "partlabel": missing_part_labels(bindings, meta),
    }[check]
    assert found, f"变异「{name}」未被检出"


@pytest.mark.parametrize("injected", [
    "from app.services.formula_hub import d3_value_sources\n",
    "import json\n",  # 标准库但不在白名单：新增依赖要显式登记
    "from . import d3_value_sources\n",
])
def test_mutation_import_outside_whitelist_is_detected(injected):
    source = MODULE_PATH.read_text(encoding="utf-8") + "\n" + injected
    assert non_stdlib_imports(source)
