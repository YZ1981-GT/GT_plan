"""知识库检索融合与切块：RRF 按名次融合、markdown 表格按行切块。

从 ``test_enterprise_embedding_rerank.py`` 拆出（该文件已到 800 行上限）。
"""
from __future__ import annotations


# ── RRF 融合 ──────────────────────────────────────────────────────────────────


def test_rrf_fuse_ranks_by_position_not_by_raw_score():
    """向量分数量级 1e-3、BM25 是另一个量级：按原始分数合并会让一路系统性压掉另一路。"""
    from app.services.knowledge_vector_support import rrf_fuse

    def key(hit):
        return hit["id"]

    vector = [{"id": "a", "score": 0.004}, {"id": "b", "score": 0.003}]
    lexical = [{"id": "b", "score": 12.5}, {"id": "c", "score": 9.1}]
    fused = rrf_fuse([vector, lexical], key=key)
    # b 两路都命中 ⇒ 融合分最高；a 与 c 各命中一路且名次相同 ⇒ 并列
    assert [hit["id"] for hit in fused] == ["b", "a", "c"]
    assert fused[0]["rrf_score"] > fused[1]["rrf_score"]
    assert fused[0]["recall_score"] == 0.003  # 原分保留
    assert fused[0]["score"] == fused[0]["rrf_score"]


def test_rrf_fuse_keeps_single_run_order_and_handles_empty_runs():
    from app.services.knowledge_vector_support import rrf_fuse

    def key(hit):
        return hit["id"]

    only = [{"id": "x", "score": 0.9}, {"id": "y", "score": 0.1}]
    assert [h["id"] for h in rrf_fuse([only], key=key)] == ["x", "y"]
    assert rrf_fuse([], key=key) == []
    assert rrf_fuse([[], []], key=key) == []


# ── 表格感知切块（替代按字符硬切）─────────────────────────────────────────────


def _table(rows: int) -> str:
    lines = ["| 科目 | 未审金额 |", "| --- | --- |"]
    lines += [f"| 1122-{i:03d} | {i * 1000} |" for i in range(rows)]
    return "\n".join(lines)


def test_chunk_markdown_table_splits_by_rows_and_repeats_the_header():
    from app.services.knowledge_vector_support import chunk_markdown_table

    chunks = chunk_markdown_table(_table(20), 120)
    assert chunks and len(chunks) > 1
    for chunk in chunks:
        lines = chunk.splitlines()
        # 每块都带表头 + 分隔行，否则切出来的块没有列含义
        assert lines[0] == "| 科目 | 未审金额 |" and lines[1] == "| --- | --- |"
        # 每行都是完整的一行，不会被从中间劈开
        assert all(line.startswith("| 1122-") for line in lines[2:])
    # 所有数据行恰好出现一次，不丢不重
    joined = "\n".join(chunks)
    assert all(f"| 1122-{i:03d} |" in joined for i in range(20))


def test_chunk_markdown_table_declines_non_table_and_short_input():
    from app.services.knowledge_vector_support import chunk_markdown_table

    # 混合正文：按行切会丢掉表格之外的行，所以交回固定切分
    assert chunk_markdown_table("说明文字\n| a | b |\n| --- | --- |\n| 1 | 2 |", 100) is None
    # 只有表头 + 分隔行，没有数据行
    assert chunk_markdown_table("| a | b |\n| --- | --- |", 100) is None
    assert chunk_markdown_table("试算表 2025 年 001，科目 1122 应收账款", 100) is None


def test_chunk_text_only_uses_table_chunking_for_pure_tables():
    from app.services.knowledge_index_service import _chunk_text

    # 纯表格 → 按行切，表头重复
    table_chunks = _chunk_text(_table(20), chunk_size=120)
    assert len(table_chunks) > 1
    assert all(c.startswith("| 科目 | 未审金额 |") for c in table_chunks)

    # 现有语料形态（单行短句）→ 仍是 1 块，行为不变
    single = "试算表 2025 年 001，科目 1122 应收账款（asset），未审金额 100，审定金额 100。"
    assert _chunk_text(single) == [single]

    # 长正文 → 固定切分（不因含个别竖线而误判为表格）
    prose = "审计说明。" * 200
    assert len(_chunk_text(prose, chunk_size=500)) > 1
