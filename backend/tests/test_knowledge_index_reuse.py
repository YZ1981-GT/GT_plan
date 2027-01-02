"""索引复用：相同正文不重新嵌入，换模型或换字才嵌入。"""

from app.services.knowledge_index_reuse import StoredChunk, plan_index_writes, signature_matches


def test_exact_signature_and_model_prefix():
    assert signature_matches("qwen@1024", "qwen", 1024)
    assert not signature_matches("qwen@768", "qwen", 1024)
    assert signature_matches("qwen@1024", "qwen", None)
    assert not signature_matches("bge@1024", "qwen", None)
    assert not signature_matches(None, "qwen", 1024)


def test_same_slot_is_unchanged_until_version_moves():
    stored = [StoredChunk(0, "甲", "t@2", "0.1,0.2", 3)]
    same = plan_index_writes([(0, "甲")], stored, model_name="t", dimensions=2, doc_version=3)
    assert same[0].unchanged
    assert same[0].reused_vector == "0.1,0.2"
    moved = plan_index_writes([(0, "甲")], stored, model_name="t", dimensions=2, doc_version=4)
    assert not moved[0].unchanged
    assert moved[0].reused_vector == "0.1,0.2"


def test_shifted_text_reuses_vector_and_new_text_embeds():
    stored = [StoredChunk(0, "旧块", "t@2", "9,8", 1)]
    writes = plan_index_writes(
        [(0, "新块"), (1, "旧块")], stored, model_name="t", dimensions=2, doc_version=1,
    )
    assert writes[0].reused_vector is None
    assert writes[1].reused_vector == "9,8"
    assert not writes[1].unchanged


def test_other_model_or_missing_vector_does_not_reuse():
    stored = [
        StoredChunk(0, "甲", "other@2", "1,2", None),
        StoredChunk(1, "乙", "t@2", "", None),
    ]
    writes = plan_index_writes(
        [(0, "甲"), (1, "乙")], stored, model_name="t", dimensions=2,
    )
    assert all(item.reused_vector is None for item in writes)
