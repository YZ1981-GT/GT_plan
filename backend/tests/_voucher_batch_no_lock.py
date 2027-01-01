"""一键抽凭路由测试的公共夹具：按固定顺序回放 db.execute 的假会话里，没有编辑锁可查。

路由写入前会查底稿编辑锁（spec voucher-sampling-batch-hardening R9）；假会话按调用次序回放结果，
多一次查询就会错位 ⇒ 这些用例把锁查询换成「没有锁」。真锁的行为在 test_voucher_sampling_batch_lock.py。
"""
from unittest.mock import AsyncMock

import pytest


@pytest.fixture(autouse=True)
def no_editing_lock(monkeypatch):
    from app.routers import voucher_sampling_batch as batch

    monkeypatch.setattr(batch, "find_active_lock", AsyncMock(return_value=None))
