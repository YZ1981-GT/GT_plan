"""Property-based test for the LinkageGraph build invariant (P10).

Spec: .kiro/specs/acnr-consumer-wiring (design.md Correctness Properties, P10;
tasks.md task 3.4).

Property 10: Graph Build Invariant — WP Nodes Use addr_id
  When ``LinkageGraphBuilder`` constructs its node set from the JSON data
  sources (prefill_formula_mapping / cross_wp_references /
  address_registry_l3_dependencies), every node whose ``module == "WP"`` SHALL
  have a URI in ACNR addr_id form — i.e. it contains a ``/`` separator and does
  NOT carry a ``WP:`` prefix — while every non-WP-domain node (TB/REPORT/NOTE/
  MAPPING/ADJ) SHALL retain its original domain-prefixed URI unchanged.
  **Validates: Requirements 3.11**

Hermetic strategy
  The full ``build()`` coroutine writes an output file and fans out to DB /
  downstream engines. To keep the property fast and DB-free (as task 3.4
  prescribes), we mock the three JSON data sources with random well-formed WP
  entries plus random non-WP (TB) entries, point the module-level ``DATA_DIR``
  at a throwaway directory, and drive the synchronous ``_from_*`` node builders
  that ``build()`` itself calls. The invariant is asserted on the resulting
  ``builder._nodes`` map — the exact structure ``build()`` serialises.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests")

from hypothesis import given, settings
from hypothesis import strategies as st

import app.services.linkage_graph_builder as lgb


# ─── Strategies (well-formed WP / non-WP components, no ':' or '/') ──────────

# Legal wp_code: single clean segment, no ':' / '/'.
_wp_code = st.from_regex(r"\A[A-N]\d{1,2}(?:-\d)?[A-Z]?\Z")

# Sheet code recognised by the builder's _SHEET_CODE_PATTERN.
_sheet_code = st.from_regex(r"\A[A-Z]\d{1,2}(?:-\d{1,2})?[A-Z]?\Z")

# Chinese display prefixes seen in real prefill/cross-wp data (no latin A-Z).
_sheet_prefix = st.sampled_from(["明细表", "审定表", "分析表", "汇总表", ""])

# Cell reference / label: non-empty, no ':' / '/'.
_cell = st.from_regex(r"\A[A-Z]{1,3}\d{1,4}\Z")

# Non-WP (TB) source components fed through prefill formulas.
_tb_code = st.from_regex(r"\A\d{3,4}\Z")
_tb_label = st.sampled_from(["期末余额", "期初余额", "本期发生额", "审定数"])


@st.composite
def _wp_ref(draw: Any) -> dict[str, str]:
    """A single well-formed WP coordinate (wp_code + display sheet + cell)."""
    return {
        "wp_code": draw(_wp_code),
        "sheet": draw(_sheet_prefix) + draw(_sheet_code),
        "cell": draw(_cell),
    }


@st.composite
def _scenario(draw: Any) -> dict[str, Any]:
    """Random content for the three WP-producing JSON data sources."""
    prefill_refs = draw(st.lists(_wp_ref(), min_size=1, max_size=6))
    # Optional TB source per prefill cell (non-WP domain entries).
    tb_refs = draw(
        st.lists(st.tuples(_tb_code, _tb_label), min_size=0, max_size=6)
    )
    cross_refs = draw(
        st.lists(st.tuples(_wp_ref(), _wp_ref()), min_size=0, max_size=5)
    )
    l3_refs = draw(
        st.lists(
            st.tuples(_wp_code, _sheet_code, _cell, _sheet_code, _cell),
            min_size=0,
            max_size=5,
        )
    )

    # prefill_formula_mapping.json
    mappings = []
    for i, ref in enumerate(prefill_refs):
        tb = tb_refs[i] if i < len(tb_refs) else None
        formula = f"=TB('{tb[0]}','{tb[1]}')" if tb else ""
        mappings.append(
            {
                "wp_code": ref["wp_code"],
                "sheet": ref["sheet"],
                "cells": [
                    {"cell_ref": ref["cell"], "formula": formula, "formula_type": "tb"}
                ],
            }
        )
    prefill = {"mappings": mappings}

    # cross_wp_references.json
    references = []
    for src, tgt in cross_refs:
        references.append(
            {
                "source_wp": src["wp_code"],
                "source_sheet": src["sheet"],
                "source_cell_label": src["cell"],
                "severity": "warning",
                "targets": [
                    {
                        "wp_code": tgt["wp_code"],
                        "sheet": tgt["sheet"],
                        "cell_label": tgt["cell"],
                    }
                ],
            }
        )
    cross = {"references": references}

    # address_registry_l3_dependencies.json
    dependencies = []
    for wp_code, s_sheet, s_cell, t_sheet, t_cell in l3_refs:
        dependencies.append(
            {
                "source_wp": wp_code,
                "source_sheet": s_sheet,
                "source_cell": s_cell,
                "target_sheet": t_sheet,
                "target_cell": t_cell,
            }
        )
    l3 = {"dependencies": dependencies}

    return {"prefill": prefill, "cross": cross, "l3": l3}


def _build_nodes(scenario: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Write mocked sources to a temp DATA_DIR and run the sync node builders."""
    tmp = Path(tempfile.mkdtemp(prefix="lgb_p10_"))
    (tmp / "prefill_formula_mapping.json").write_text(
        json.dumps(scenario["prefill"], ensure_ascii=False), encoding="utf-8"
    )
    (tmp / "cross_wp_references.json").write_text(
        json.dumps(scenario["cross"], ensure_ascii=False), encoding="utf-8"
    )
    (tmp / "address_registry_l3_dependencies.json").write_text(
        json.dumps(scenario["l3"], ensure_ascii=False), encoding="utf-8"
    )

    original_data_dir = lgb.DATA_DIR
    lgb.DATA_DIR = tmp
    try:
        builder = lgb.LinkageGraphBuilder(db=None)
        # These are exactly the synchronous JSON sources build() invokes.
        builder._from_prefill_mapping()
        builder._from_cross_wp_references()
        builder._from_l3_dependencies()
        return dict(builder._nodes)
    finally:
        lgb.DATA_DIR = original_data_dir
        shutil.rmtree(tmp, ignore_errors=True)


# ─── Property 10: Graph Build Invariant — WP Nodes Use addr_id ───────────────

@settings(max_examples=150, deadline=None)
@given(scenario=_scenario())
def test_p10_wp_nodes_use_addr_id_non_wp_unchanged(scenario: dict[str, Any]) -> None:
    """Property 10: WP nodes are addr_id keyed; non-WP nodes keep original URI.

    **Validates: Requirements 3.11**
    """
    nodes = _build_nodes(scenario)

    saw_wp = False
    for uri, node in nodes.items():
        # The dict key and the node's own uri field agree.
        assert node["uri"] == uri, f"node key/uri mismatch: {uri!r} vs {node!r}"

        if node["module"] == "WP":
            saw_wp = True
            # addr_id form: contains a '/' separator ...
            assert "/" in node["uri"], (
                f"WP node URI missing '/': {node['uri']!r}"
            )
            # ... and NO surviving 'WP:' prefix anywhere in the id.
            assert "WP:" not in node["uri"], (
                f"WP node URI still carries WP: prefix: {node['uri']!r}"
            )
        else:
            # Non-WP domains (TB/REPORT/NOTE/MAPPING/ADJ) keep their original,
            # domain-prefixed URI unchanged.
            assert node["uri"].startswith(node["module"] + ":"), (
                f"non-WP node lost its domain prefix: "
                f"module={node['module']!r} uri={node['uri']!r}"
            )

    # A prefill mapping always yields >=1 WP target node, so the WP branch of
    # the invariant is never vacuously satisfied.
    assert saw_wp, "expected at least one WP-domain node from prefill mappings"


# ─── Concrete example (unit) ─────────────────────────────────────────────────

def test_p10_example_mixed_domains_from_design() -> None:
    """Design example: a WP target fed by a TB source yields one addr_id WP
    node and one unchanged TB node."""
    scenario = {
        "prefill": {
            "mappings": [
                {
                    "wp_code": "D2",
                    "sheet": "明细表D2-2",
                    "cells": [
                        {
                            "cell_ref": "E100",
                            "formula": "=TB('1122','期末余额')",
                            "formula_type": "tb",
                        }
                    ],
                }
            ]
        },
        "cross": {"references": []},
        "l3": {"dependencies": []},
    }
    nodes = _build_nodes(scenario)

    # WP target normalised to addr_id.
    assert "D2/D2-2/E100" in nodes
    assert nodes["D2/D2-2/E100"]["module"] == "WP"

    # TB source retained unchanged.
    assert "TB:1122::期末余额" in nodes
    assert nodes["TB:1122::期末余额"]["module"] == "TB"

    for uri, node in nodes.items():
        if node["module"] == "WP":
            assert "/" in uri and "WP:" not in uri
        else:
            assert uri.startswith(node["module"] + ":")
# ─── addr_id 优先 + 回退（spec cross-wp-edge-addr-id 波次 2 任务 2.3/2.4）────


def _build_cross_nodes(cross_payload: dict[str, Any]) -> tuple[dict, list]:
    """Write a cross_wp_references payload and run _from_cross_wp_references."""
    tmp = Path(tempfile.mkdtemp(prefix="lgb_addrid_"))
    (tmp / "cross_wp_references.json").write_text(
        json.dumps(cross_payload, ensure_ascii=False), encoding="utf-8"
    )
    original_data_dir = lgb.DATA_DIR
    lgb.DATA_DIR = tmp
    try:
        builder = lgb.LinkageGraphBuilder(db=None)
        builder._from_cross_wp_references()
        return dict(builder._nodes), list(builder._edges)
    finally:
        lgb.DATA_DIR = original_data_dir
        shutil.rmtree(tmp, ignore_errors=True)


def test_from_cross_wp_references_prefers_generated_addr_id() -> None:
    """生成产物带 addr_id / source_addr_id 时直接用，不经正则猜测。

    构造：显示名里的「表」与产物 addr_id 的 sheet_code 不同（正则会从显示名猜出
    「明细表D2-2」→ D2-2，但若产物给的是 K8-1 就须以产物为准）。
    """
    payload = {
        "references": [
            {
                "ref_id": "CW-ADDR-01",
                "source_wp": "D2",
                "source_sheet": "应收账款审定表D2-1",
                "source_cell_label": "E100",
                "source_addr_id": "D2/D2-1/E100",
                "severity": "warning",
                "targets": [
                    {
                        "wp_code": "K8",
                        "sheet": "销售费用审定表",
                        "cell_label": "D1",
                        "addr_id": "K8/K8-1/D1",
                        "identity_kind": "wp",
                    }
                ],
            }
        ]
    }
    nodes, edges = _build_cross_nodes(payload)

    # 端点键 = 产物 addr_id（不是正则从显示名猜的 "D2/D2-1/E100"——此例两者恰好同值；
    # 关键是 target：显示名「销售费用审定表」无 [A-Z]\d 模式，正则会回退保留原始显示名，
    # 产物 addr_id 却给出 K8-1 ⇒ 必须用 K8/K8-1/D1）。
    assert "K8/K8-1/D1" in nodes, f"target 未用产物 addr_id：{sorted(nodes)}"
    assert "D2/D2-1/E100" in nodes
    assert any(e["source"] == "D2/D2-1/E100" and e["target"] == "K8/K8-1/D1" for e in edges)
    # 正则猜测形态（保留原始显示名）不应出现
    assert "K8/销售费用审定表/D1" not in nodes


def test_from_cross_wp_references_falls_back_when_addr_id_null() -> None:
    """addr_id 为 null（跨模块 / 未解析）时回退正则，不制造图空洞。"""
    payload = {
        "references": [
            {
                "ref_id": "CW-FB-01",
                "source_wp": "D2",
                "source_sheet": "明细表D2-2",
                "source_cell_label": "E100",
                "source_addr_id": None,
                "severity": "warning",
                "targets": [
                    {
                        "wp_code": "K8",
                        "sheet": "明细表K8-1",
                        "cell_label": "D1",
                        "addr_id": None,
                        "identity_kind": "unresolved",
                        "identity_reason": "在「K8」下找不到名称或编码为「明细表K8-1」的表",
                    }
                ],
            }
        ]
    }
    nodes, edges = _build_cross_nodes(payload)

    # 回退正则路径：D2-2 / K8-1 可从显示名提取
    assert "D2/D2-2/E100" in nodes, f"source 回退失败：{sorted(nodes)}"
    assert "K8/K8-1/D1" in nodes, f"target 回退失败：{sorted(nodes)}"
    assert any(e["source"] == "D2/D2-2/E100" and e["target"] == "K8/K8-1/D1" for e in edges)


def test_from_cross_wp_references_legacy_data_without_addr_id_keys() -> None:
    """旧数据（无 addr_id / source_addr_id 键）行为与改前一致（纯回退）。"""
    payload = {
        "references": [
            {
                "source_wp": "D2",
                "source_sheet": "明细表D2-2",
                "source_cell_label": "E100",
                "severity": "warning",
                "targets": [{"wp_code": "K8", "sheet": "明细表K8-1", "cell_label": "D1"}],
            }
        ]
    }
    nodes, edges = _build_cross_nodes(payload)
    assert "D2/D2-2/E100" in nodes
    assert "K8/K8-1/D1" in nodes
    assert len(edges) == 1