"""知识库文档词法检索 —— 纯函数单测 + PBT（spec knowledge-base-retrieval-and-authz-closure P7）。

覆盖：检索词规则（Req 2.2）、LIKE 转义、打分单调性（Req 2.5）、逐块打分（R1.6）、
同义词覆盖率（R2.2）、jieba 缺失时的分词降级（Req 1.4）。
SQL 与判定面的行为由文末 SQLite 夹具和 ``test_knowledge_doc_search_pg`` 覆盖。
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

from app.models.base import Base  # noqa: E402
from app.models.core import User  # noqa: E402
from app.models.knowledge_models import KnowledgeAccessLevel as L  # noqa: E402
from app.models.knowledge_models import KnowledgeDocument, KnowledgeFolder  # noqa: E402
from app.services import _zh_tokenize as zt  # noqa: E402
from app.services.knowledge_access_policy import (  # noqa: E402
    KnowledgeAccessSubject,
    KnowledgeRetrievalMode,
)
from app.services.knowledge_chunking import chunk_document, index_text  # noqa: E402
from app.services.knowledge_doc_search import (  # noqa: E402
    LEXICAL_CHUNKS_PER_DOC,
    _ilike_any,
    escape_like,
    score_document,
    score_lexical_chunks,
    DocSearchRequest,
    KnowledgeDocSearch,
)


# ── 检索词 ──────────────────────────────────────────────────────────────────


def test_escape_like_escapes_all_wildcards():
    assert escape_like("100%") == "100\\%"
    assert escape_like("a_b") == "a\\_b"
    assert escape_like("c:\\x") == "c:\\\\x"
    assert escape_like("普通文本") == "普通文本"


def test_query_terms_drops_punctuation_and_stopwords():
    assert zt.query_terms("") == []
    assert zt.query_terms("   ") == []
    assert zt.query_terms("%") == []
    assert zt.query_terms("，。！") == []
    terms = zt.query_terms("关于 应收账款 以及 坏账准备")
    assert "关于" not in terms and "以及" not in terms
    assert terms, terms


def test_query_terms_keeps_single_char_query_but_drops_singles_among_words():
    assert zt.query_terms("税") == ["税"]
    terms = zt.query_terms("应收账款 的 审计")
    assert all(len(t) > 1 for t in terms)


def test_query_terms_cap_keeps_longest_in_original_order():
    words = [f"词{i:02d}" + "长" * (i % 4) for i in range(20)]
    terms = zt.query_terms(" ".join(words), max_terms=5)
    assert len(terms) <= 5
    # 输出保持原始相对顺序（确定性）
    positions = [" ".join(words).find(t) for t in terms]
    assert positions == sorted(positions)
    assert zt.query_terms(" ".join(words), max_terms=5) == terms


def test_fallback_tokenizer_without_jieba(monkeypatch):
    monkeypatch.setattr(zt, "JIEBA_AVAILABLE", False)
    assert zt.zh_tokenize("应收账款 AR-2024") == ["应收", "收账", "账款", "ar-2024"]
    assert zt.zh_tokenize("税") == ["税"]
    assert zt.query_terms("坏账准备") == ["坏账", "账准", "准备"]


# ── 打分 ────────────────────────────────────────────────────────────────────


def test_score_coverage_dominates_term_frequency():
    terms = ["收入", "确认", "五步法"]
    full = score_document(terms, "准则.md", "收入 确认 五步法")[0]
    partial_high_tf = score_document(terms, "准则.md", "收入" * 50)[0]
    assert full > partial_high_tf


def test_score_name_hit_and_bonus_and_bounds():
    terms = ["坏账"]
    plain = score_document(terms, "a.md", "坏账")[0]
    named = score_document(terms, "坏账政策.md", "坏账")[0]
    boosted = score_document(terms, "a.md", "坏账", in_category=True)[0]
    assert named > plain and boosted > plain
    assert score_document(terms, "坏账.md", "坏账" * 100, in_category=True, boost_terms=["坏账"] * 9)[0] <= 1.0
    assert score_document([], "a.md", "x") == (0.0, ())
    assert score_document([], "a.md", "x", in_category=True)[0] > 0
    assert score_document(terms, "a.md", "无关")[0] == 0.0


def test_score_counts_tags_toward_coverage():
    score, matched = score_document(["函证"], "a.md", "正文无关", tags=["函证", "银行"])
    assert matched == ("函证",) and score > 0


def test_synonym_groups_include_confirmation_and_credit_loss():
    groups = zt.load_synonym_groups()
    assert {"询证函", "函证"} <= set(groups["询证函"])
    assert set(groups["函证"]) == set(groups["询证函"])
    assert {"坏账", "信用减值", "预期信用损失"} <= set(groups["坏账"])
    assert "企业会计准则" in groups["准则"]
    assert "实际执行的重要性" in groups["重要性"]


def test_score_synonym_counts_coverage_and_frequency():
    groups = zt.load_synonym_groups()
    assert score_document(["询证函"], "a.md", "已发函证")[1] == ()
    score, matched = score_document(["询证函"], "a.md", "已发函证", synonyms=groups)
    assert matched == ("询证函",) and score > 0
    once = score_document(["询证函"], "a.md", "只写函证一次", synonyms=groups)[0]
    twice = score_document(["询证函"], "a.md", "函证以及询证函", synonyms=groups)[0]
    assert twice > once
    bad, matched_bad = score_document(["坏账"], "a.md", "采用预期信用损失模型", synonyms=groups)
    assert matched_bad == ("坏账",) and bad > 0
    assert score_document(["坏账"], "a.md", "采用预期信用损失模型")[1] == ()
    named = score_document(["询证函"], "函证政策.md", "无关", synonyms=groups)[0]
    body = score_document(["询证函"], "a.md", "函证", synonyms=groups)[0]
    both = score_document(["询证函"], "函证政策.md", "函证", synonyms=groups)[0]
    assert named > 0 and both > body and both > named


def test_expand_query_terms_restores_split_synonym():
    groups = zt.load_synonym_groups()
    raw = "询证函"
    expanded = zt.expand_query_terms(zt.query_terms(raw), raw, groups)
    assert expanded == ["询证函"]
    assert score_document(expanded, "a.md", "银行函证已回", synonyms=groups)[1] == ("询证函",)


def test_synonym_like_pattern_is_a_bound_parameter():
    clause = _ilike_any(KnowledgeDocument.content_text, ["函证", "100%"])
    compiled = clause.compile()
    assert "函证" not in str(compiled)
    assert any("函证" in str(value) for value in compiled.params.values())
    assert any("100\\%" in str(value) for value in compiled.params.values())


# ── 逐块打分 ────────────────────────────────────────────────────────────────


def test_lexical_chunks_short_content_is_the_only_chunk():
    content = "短文本"
    chunks = chunk_document(content)
    picked = score_lexical_chunks(["短"], "a.md", content)
    assert len(picked) == 1
    assert picked[0][2] == chunks[0].index == 0
    assert picked[0][3] == index_text(chunks[0])
    assert score_lexical_chunks(["x"], "a.md", "")[0][2:] == (0, "")


def test_lexical_chunks_prefers_the_block_covering_more_terms():
    content = "# 甲\n" + "甲" * 300 + "\n# 乙\n" + "甲乙丙" + "乙" * 300
    chunks = chunk_document(content)
    picked = score_lexical_chunks(["甲", "乙", "丙"], "笔记.md", content)
    owner = next(c for c in chunks if "甲乙丙" in c.body)
    assert picked[0][2] == owner.index
    assert picked[0][3] == index_text(owner)
    assert picked[0][1] == ("甲", "乙", "丙")


def test_second_chunk_requires_coverage():
    content = "# 甲\n" + "函证" + "甲" * 300 + "\n# 乙\n" + "乙" * 300
    chunks = chunk_document(content)
    picked = score_lexical_chunks(["函证"], "笔记.md", content)
    assert len(chunks) >= 2 and len(picked) == 1
    assert picked[0][3] == index_text(chunks[picked[0][2]])
    assert "函证" in picked[0][3]


def test_two_covering_chunks_are_kept():
    content = "# 甲\n" + "函证" + "甲" * 300 + "\n# 乙\n" + "函证" + "乙" * 300
    chunks = chunk_document(content)
    picked = score_lexical_chunks(["函证"], "笔记.md", content)
    assert len(chunks) >= 2
    assert len(picked) == LEXICAL_CHUNKS_PER_DOC == 2
    for _score, matched, idx, snippet in picked:
        assert matched == ("函证",)
        assert snippet == index_text(chunks[idx])


def test_no_match_returns_first_chunk():
    content = "# 开头\n" + "无关" * 300 + "\n# 后段\n" + "其他" * 300
    chunks = chunk_document(content)
    picked = score_lexical_chunks(["不存在"], "a.md", content)
    assert len(picked) == 1
    assert picked[0][2] == chunks[0].index
    assert picked[0][3] == index_text(chunks[0])
    assert picked[0][1] == ()


@settings(max_examples=5, deadline=None)
@given(
    prefix=st.integers(min_value=0, max_value=3000),
    suffix=st.integers(min_value=0, max_value=3000),
    term=st.text(alphabet="应收账款坏账ABC", min_size=1, max_size=6),
)
def test_pbt_lexical_chunks_align_with_chunk_document(prefix, suffix, term):
    content = "填" * prefix + term + "充" * suffix
    chunks = chunk_document(content)
    picked = score_lexical_chunks([term], "文档.md", content)
    assert chunks
    assert 1 <= len(picked) <= LEXICAL_CHUNKS_PER_DOC
    by_index = {c.index: c for c in chunks}
    scores = []
    for score, matched, idx, snippet in picked:
        assert idx in by_index
        assert snippet == index_text(by_index[idx])
        scores.append(score)
        if term.lower() in matched:
            assert term in snippet or term.lower() in snippet
    assert scores == sorted(scores, reverse=True)
    if len(picked) == 2:
        assert picked[1][1]
    if any(term in index_text(c) for c in chunks):
        assert term in picked[0][3]
        assert term.lower() in picked[0][1]


# ── SQLite：同义词召回 + DocMeta 六列（不写共享库）────────────────────────


@pytest.mark.asyncio
async def test_search_recalls_synonym_and_fills_docmeta(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'kb.db'}")
    tables = [User.__table__, KnowledgeFolder.__table__, KnowledgeDocument.__table__]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    folder_id, hit_id, miss_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    published, effective, expired = date(2020, 5, 1), date(2021, 1, 1), date(2030, 12, 31)
    content = "# 说明\n" + ("背景" * 200) + "\n# 回函\n" + "已收到银行函证。" + ("完" * 200)
    async with factory() as session:
        session.add(KnowledgeFolder(id=folder_id, name="公开", access_level=L.public))
        await session.flush()
        session.add(KnowledgeDocument(
            id=hit_id, folder_id=folder_id, name="回函说明.md", content_text=content,
            file_size=len(content), authority_level="law", published_on=published,
            effective_on=effective, expired_on=expired,
            source_url="https://example.com/cas", author="财政部",
        ))
        session.add(KnowledgeDocument(
            id=miss_id, folder_id=folder_id, name="其他.md",
            content_text="只写了询证两个字，没有同组写法", file_size=10,
        ))
        await session.commit()
        subject = KnowledgeAccessSubject(user_id=uuid.uuid4())
        search = KnowledgeDocSearch(session)
        hits = await search.search(DocSearchRequest(
            query="询证函", mode=KnowledgeRetrievalMode.global_, subject=subject, top_k=10,
        ))
        assert [h.meta.doc_id for h in hits] == [hit_id]
        hit = hits[0]
        chunks = chunk_document(content)
        owner = next(c for c in chunks if "函证" in index_text(c))
        assert hit.chunk_index == owner.index
        assert hit.snippet == index_text(owner)
        meta = hit.meta
        assert meta.authority_level == "law"
        assert meta.published_on == published
        assert meta.effective_on == effective
        assert meta.expired_on == expired
        assert meta.source_url == "https://example.com/cas"
        assert meta.author == "财政部"
        assert "content_text" not in meta.__dataclass_fields__
        visible = await search.visible_documents(
            [hit_id, miss_id],
            mode=KnowledgeRetrievalMode.global_,
            subject=subject,
            project_id=None,
        )
        assert visible[hit_id].authority_level == "law"
        assert visible[hit_id].author == "财政部"
        assert visible[hit_id].published_on == published
        assert visible[miss_id].authority_level is None
        assert visible[miss_id].published_on is None
        assert visible[miss_id].effective_on is None
        assert visible[miss_id].expired_on is None
        assert visible[miss_id].source_url is None
        assert visible[miss_id].author is None
    await engine.dispose()
