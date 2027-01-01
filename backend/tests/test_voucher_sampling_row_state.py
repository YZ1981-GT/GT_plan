"""一键抽凭「引擎原样」判据（spec voucher-sampling-batch-hardening R1）：目录 100 张表逐张、逐样式逐字段。"""

from __future__ import annotations

import copy
import json
import uuid

import pytest

from app.services.voucher_sampling_batch import merge_sheet_rows
from app.services.voucher_sampling_batch_targets import BATCH_TARGETS
from app.services.voucher_sampling_batch_undo import strip_node
from app.services.voucher_sampling_ledger_rows import fill_evidence, is_checked
from app.services.voucher_sampling_row_state import (
    DIGEST_KEY,
    engine_pristine,
    leaves,
    normalize,
    style_for_container,
    style_profile,
)
from app.services.voucher_sampling_rows import build_sample_row

STYLES = sorted({t.row_style for t in BATCH_TARGETS} | {"e1_debit", "e1_credit", "g6", "g10"})


def _sample(no: str, side: str, date: str, account: str = "6602.01") -> dict:
    amount = 1234.5 if side == "D" else None
    return {
        "voucher_key": f'["2025","C1","{date}","记","{no}"]', "line_fp": f"fp-{no}-{side}-{date}",
        "voucher_no": no, "voucher_date": date, "summary": f"摘要{no}", "account_code": account,
        "account_name": "测试科目", "debit_amount": amount, "credit_amount": None if side == "D" else 876.25,
        "counterpart_account": "1002", "counterpart_account_name": "银行存款",
        "party_name": "甲公司", "party_aux_type": "客户", "why": "mus",
    }


SAMPLES = [
    _sample("0001", "D", "2025-06-30"), _sample("0002", "C", "2025-07-31"),
    _sample("0003", "D", "2026-01-15"), _sample("0004", "C", "2026-01-20"),
]


def _written(target, batch: str) -> dict | list:
    text, stats = merge_sheet_rows(
        None, [dict(s) for s in SAMPLES], shape="array" if target.shape == "indexed" else target.shape,
        row_style=target.row_style, phase="final", batch_id=batch, write_mode="append", side=target.side,
        period=target.period, period_end="2025-12-31", post_key=target.post_key, debit_key=target.debit_key,
        anchors=[],
    )
    assert stats["added"] >= 1, target.item_id
    return json.loads(text)


@pytest.mark.parametrize("target", BATCH_TARGETS, ids=lambda t: t.item_id)
def test_every_catalog_table_undoes_all_engine_rows(target):
    batch = str(uuid.uuid4())
    payload = _written(target, batch)
    _new, removed, kept = strip_node(payload, batch, lambda c: style_for_container(target, c))
    assert removed and not kept, f"{target.item_id} 写入后直接撤销仍留下 {len(kept)} 行"


def _rows_of(style: str) -> list[dict]:
    return [build_sample_row(dict(s), style=style, phase="final", batch_id="b1", index=i) for i, s in enumerate(SAMPLES)]


def _set_path(row: dict, path: str, value) -> None:
    node = row
    parts = path.split(".")
    for part in parts[:-1]:
        node = node[part]
    node[parts[-1]] = value


def _user_value(default):
    if default is None:
        return "用户填写"
    return "用户改写"


@pytest.mark.parametrize("style", STYLES)
def test_fresh_rows_are_pristine_and_carry_content_digest(style):
    for row in _rows_of(style):
        assert engine_pristine(row, style), style
        assert isinstance(row["_gt"].get(DIGEST_KEY), dict) and row["_gt"][DIGEST_KEY], style


@pytest.mark.parametrize("style", STYLES)
def test_any_constant_field_filled_by_user_keeps_the_row(style):
    profile = style_profile(style)
    assert profile is not None
    for path, default in profile.defaults.items():
        row = _rows_of(style)[0]
        _set_path(row, path, _user_value(default))
        assert not engine_pristine(row, style), f"{style}.{path} 填了也被当成原样"


@pytest.mark.parametrize("style", STYLES)
def test_clearing_a_default_is_not_user_content(style):
    profile = style_profile(style)
    for path, default in profile.defaults.items():
        if default is None:
            continue
        row = _rows_of(style)[0]
        _set_path(row, path, "")
        assert engine_pristine(row, style), f"{style}.{path} 改回空就被当成已填写"


@pytest.mark.parametrize("style", STYLES)
def test_content_edits_are_detected_with_digest_and_ignored_on_legacy_rows(style):
    profile = style_profile(style)
    editable = sorted(p for p in profile.content if p.split(".")[0] not in {"id", "rowId", "rowKey", "seq", "seqNo", "index", "attSlot"})
    assert editable, style
    for path in editable:
        row = _rows_of(style)[0]
        _set_path(row, path, "用户改过的内容")
        assert not engine_pristine(row, style), f"{style}.{path} 改了内容没认出来"
        legacy = copy.deepcopy(row)
        legacy["_gt"].pop(DIGEST_KEY, None)
        assert engine_pristine(legacy, style), f"{style}.{path} 旧行（无 ch）不该按内容判"


def _page_normalized(value):
    """模拟页面读入再保存：整数浮点改整数、数字改字符串、空串改 null。"""
    if isinstance(value, dict):
        return {k: _page_normalized(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_page_normalized(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if value == "":
        return None
    return value


@pytest.mark.parametrize("style", STYLES)
def test_page_round_trip_normalization_keeps_rows_pristine(style):
    for row in _rows_of(style):
        meta = row.pop("_gt")
        page = _page_normalized(row)
        page.update({"attachments": [], "pageOnlyFlag": "", "extraChecks": [False, False]})
        page["_gt"] = meta
        assert engine_pristine(page, style), style


@pytest.mark.parametrize("meta_patch", [
    {"src": ["engine", "attach"]}, {"src": ["manual"]}, {"ai_adopt": {"check1": {"by": "u", "at": "t"}}},
    {"sv": {"ackAt": "2027-01-01T10:00:00"}},
])
def test_user_actions_recorded_in_meta_keep_the_row(meta_patch):
    row = _rows_of("k1")[0]
    row["_gt"].update(meta_patch)
    assert not engine_pristine(row, "k1")


def test_ai_suggestion_without_adoption_does_not_count():
    row = _rows_of("k1")[0]
    row["_gt"]["ai"] = {"check1": {"v": "yes"}}
    assert engine_pristine(row, "k1")


def test_unknown_or_missing_style_is_never_pristine():
    row = _rows_of("k1")[0]
    assert not engine_pristine(row, None)
    assert not engine_pristine({"voucherNo": "1"}, "k1")


@pytest.mark.parametrize("style", STYLES)
def test_ledger_evidence_fill_keeps_the_row(style):
    row = _rows_of(style)[0]
    if fill_evidence(row, "凭证.pdf", "[电子凭证] 凭证.pdf") == "no_column":
        return
    assert not engine_pristine(row, style), f"{style} 挂了电子凭证说明还被当成原样"


def test_normalize_treats_empty_and_numeric_forms_alike():
    assert normalize(None) is None and normalize("") is None and normalize(False) is None
    assert normalize(0) is None and normalize("0.00") is None and normalize([False, None]) is None
    assert normalize(1234.5) == normalize("1234.50") == normalize(1234.50)
    assert normalize([False, True]) != normalize([True, False])
    assert normalize({"a": "", "b": 1}) == normalize({"b": "1"})


def test_leaves_flatten_nested_objects_and_skip_meta():
    row = {"a": 1, "voucher": {"date": "2025-01-01", "amount": 2}, "checks": [False], "_gt": {"b": "x"}}
    assert dict(leaves(row)) == {"a": 1, "voucher.date": "2025-01-01", "voucher.amount": 2, "checks": [False]}


def test_is_checked_reads_marks_inside_lists_and_skips_k10_labels():
    d3 = _rows_of("d3")[0]
    assert not is_checked(d3)
    d3["checkItems"][2] = True
    assert is_checked(d3)
    k10 = _rows_of("k10")[0]
    assert not is_checked(k10)
    assert is_checked({"checks": {"check1": True}}) and not is_checked({"checks": {"check1": False}})


def test_replace_swaps_only_pristine_engine_rows():
    first, _ = merge_sheet_rows(None, [dict(SAMPLES[0]), dict(SAMPLES[1])], shape="array", row_style="l2",
                                phase="final", batch_id="b1", write_mode="append")
    rows = json.loads(first)
    rows[1]["remark"] = rows[1]["remark"] + "；已与合同核对"
    text, stats = merge_sheet_rows(json.dumps(rows), [dict(SAMPLES[2])], shape="array", row_style="l2",
                                   phase="final", batch_id="b2", write_mode="replace")
    merged = json.loads(text)
    assert stats == {"added": 1, "kept": 1, "replaced": 1}
    assert [r["voucherNo"] for r in merged] == ["0002", "0003"]
