"""子底稿归一判定纯函数（spec trim-review-followup-closure R4.3，design D5）。"""
from __future__ import annotations

import json

from app.services.wp_sub_merge import Cell, classify, is_derived, merge_sampling, sampling_batches

USER = "b6f8e8d0-8b64-47ab-bbc3-bfaed2b51e98"


def _row(batch: str | None, vno: str, **extra) -> dict:
    meta = {"vk": f'["2025","X","2025-01-02","AR","{vno}"]'}
    if batch:
        meta["b"] = batch
    return {"_gt": meta, "voucherNo": vno, **extra}


class TestClassify:
    def test_blank_values_are_dropped(self):
        for remark in (None, "", "  ", "[]", "{}", "null"):
            assert classify("X-rows", Cell(remark, None, updated_by=USER), None) == "blank"

    def test_same_as_host(self):
        assert classify("X", Cell("1", "是", updated_by=USER), Cell("1", "是")) == "same"

    def test_derived_by_missing_actor_or_cache_name(self):
        """关联自动写入（没有操作人）、缓存类条目（种子元数据 / 披露同步表 / 覆盖 / 试算表快照）以主底稿为准。"""
        assert classify("H1-1-cost-rows", Cell("[1]", None, updated_by=None), Cell("[2]", None)) == "derived"
        for item in ("D2-seed-meta", "D2-disc-soe-synced-tables", "D2-disc-listed-overrides", "I2-tb-data",
                     "note-sync-x"):
            assert is_derived(item, Cell("v", None, updated_by=USER)), item
            assert classify(item, Cell("v", None, updated_by=USER), None) == "derived", "派生条目主底稿没有也不复制"

    def test_missing_in_host_is_copied(self):
        assert classify("F2-29-rows", Cell('[{"a":1}]', None, updated_by=USER), None) == "copy"

    def test_sampling_rows_conflict_merges(self):
        sub = Cell(json.dumps([_row("b1", "0001")]), None, updated_by=USER)
        assert classify("D2-vc-current-rows", sub, Cell("[]", None)) == "merge"

    def test_other_conflict_keeps_host(self):
        """华氏 D2-1：子底稿更新但只剩 6 个字段、行号与主底稿 0 重合 ⇒ 以主底稿为准，不按更新时间取新。"""
        sub = Cell(json.dumps([{"rowId": "new", "customerName": "甲"}]), None, updated_by=USER)
        assert classify("D2-detail-rows", sub, Cell(json.dumps([{"rowId": "old"}]), None)) == "conflict"


class TestSampling:
    def test_batches_require_gt_b(self):
        assert sampling_batches(json.dumps([_row("b1", "1"), _row("b2", "2"), _row(None, "3")])) == {"b1", "b2"}
        assert sampling_batches(json.dumps([_row(None, "1")])) is None
        assert sampling_batches("not json") is None
        assert sampling_batches(json.dumps({"a": 1})) is None

    def test_merge_adds_whole_new_batches_only(self):
        """同一凭证多行分录（批次、凭证键都相同）整批带过来；主底稿已有的批次以主底稿为准。"""
        host = json.dumps([_row("h1", "0006")])
        sub = json.dumps([_row("s1", "0087", line=1), _row("s1", "0087", line=2), _row("h1", "0006", stale=True),
                          _row(None, "9999")])
        merged, batches, manual = merge_sampling(host, sub)
        rows = json.loads(merged)
        assert batches == {"s1"} and manual == 1, "不带批次的手工行不并入，行数报出来"
        assert [r["voucherNo"] for r in rows] == ["0006", "0087", "0087"]
        assert "stale" not in rows[0]

    def test_merge_into_empty_host(self):
        merged, batches, manual = merge_sampling(None, json.dumps([_row("s1", "1")]))
        assert batches == {"s1"} and manual == 0 and len(json.loads(merged)) == 1

    def test_same_compares_wp_ref_too(self):
        assert classify("X", Cell("1", None, wp_ref="D2-1", updated_by=USER), Cell("1", None, wp_ref="D2-2")) \
            == "conflict"
