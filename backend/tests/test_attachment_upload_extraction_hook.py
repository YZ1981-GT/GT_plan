"""上传后自动排队挂点单测（spec ocr-unified-source-closure 任务 3，需求 1.1/1.6/2.1）。

直接测 ``AttachmentService._queue_background_extraction``（两个上传入口的成功路径
都收敛到它）：
- 可提取类型 → wake_worker("attachment_ocr_worker") 被调、回执 extraction_queued=True；
- unsupported（zip 等）→ 不唤醒、直接 ocr_status=completed（避免僵尸 pending）。
"""

from __future__ import annotations

import pytest

from app.services import attachment_service as svc_mod


class _FakeWaker:
    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, name):
        self.calls.append(name)


@pytest.fixture
def waker(monkeypatch):
    fake = _FakeWaker()
    import app.core.worker_wakeup as ww

    monkeypatch.setattr(ww, "wake_worker", fake)
    # attachment_service 在函数内 `from app.core.worker_wakeup import wake_worker`，
    # monkeypatch 模块属性即可命中（函数内 import 每次取最新）
    return fake


def _service():
    return svc_mod.AttachmentService.__new__(svc_mod.AttachmentService)


def test_extractable_type_wakes_worker(waker):
    result = _service()._queue_background_extraction({"ocr_status": "pending"}, "合同.pdf")
    assert result["extraction_queued"] is True
    assert waker.calls == ["attachment_ocr_worker"]


def test_unsupported_type_not_queued(waker):
    result = _service()._queue_background_extraction({"ocr_status": "pending"}, "压缩包.zip")
    assert result["extraction_queued"] is False
    assert result["ocr_status"] == "completed"  # 直接终态，不留僵尸 pending
    assert waker.calls == []


def test_text_type_wakes_worker(waker):
    result = _service()._queue_background_extraction({"ocr_status": "pending"}, "明细.csv")
    assert result["extraction_queued"] is True
    assert waker.calls == ["attachment_ocr_worker"]


def test_image_type_wakes_worker(waker):
    result = _service()._queue_background_extraction({"ocr_status": "pending"}, "扫描件.png")
    assert result["extraction_queued"] is True
    assert waker.calls == ["attachment_ocr_worker"]