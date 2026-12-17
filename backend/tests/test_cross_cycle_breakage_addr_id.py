"""跨循环断裂清单——addr_id 优先判定测试（spec cross-wp-edge-addr-id 波次 2 任务 2.1/2.4）。

从 test_cross_cycle_breakage.py 拆出：原文件加本类后 962 行 > pre-commit 800 行门禁。
**不加 file_size_whitelist** —— 白名单表头写明「仅历史大文件」，新增文件套用属滥用。
"""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.cross_cycle_breakage_service import get_cross_cycle_breakage


def _make_cwr_json(references: list[dict]) -> str:
    """生成 CWR JSON 字符串（与主测试文件同构，保持本文件独立可运行）。"""
    import json

    return json.dumps({"references": references})


def _make_reference(
    ref_id: str = "CW-TEST-01",
    source_wp: str = "H1",
    severity: str = "blocking",
    targets: list[dict] | None = None,
) -> dict:
    """生成单条 CWR reference（与主测试文件同构）。"""
    if targets is None:
        targets = [{"wp_code": "K8", "sheet": "审定表K8-1", "cell": "D1"}]
    return {
        "ref_id": ref_id,
        "source_wp": source_wp,
        "targets": targets,
        "severity": severity,
        "category": "other",
    }


# ---------------------------------------------------------------------------
# Unit Tests: addr_id 优先判定（spec cross-wp-edge-addr-id 波次 2 任务 2.1/2.4）
# ---------------------------------------------------------------------------


class TestAddrIdPriorityDetection:
    """target.addr_id 优先判定与回退测试。

    「删表后能报断裂」核心用例：项目里有该底稿（wp_code 在 existing 集合），
    但 addr_id 指向的表不在项目 sheet 集合 ⇒ target_sheet_missing。
    """

    @pytest.fixture
    def mock_db(self):
        db = AsyncMock()
        return db

    def _setup_db_mock(self, db, existing_codes: set[str], stale_codes: set[str],
                       sheet_pairs: set[tuple[str, str]]):
        from unittest.mock import MagicMock

        existing_result = MagicMock()
        existing_result.all.return_value = [(code,) for code in existing_codes]
        stale_result = MagicMock()
        stale_result.all.return_value = [(code,) for code in stale_codes]
        # 分类目录给前一半、项目 override 给后一半，两条查询路径都被走到
        pairs = sorted(sheet_pairs)
        split = len(pairs) // 2
        sheet_result = MagicMock()
        sheet_result.all.return_value = pairs[:split]
        override_result = MagicMock()
        override_result.all.return_value = pairs[split:]
        db.execute = AsyncMock(
            side_effect=[existing_result, stale_result, sheet_result, override_result]
        )

    @pytest.mark.asyncio
    async def test_deleted_sheet_reports_target_sheet_missing(
        self, mock_db, monkeypatch, tmp_path
    ):
        """删表后 breakage 报 target_sheet_missing：底稿在、表没了。"""
        refs = [
            _make_reference(
                ref_id="CW-DEL-01",
                severity="blocking",
                targets=[{
                    "wp_code": "K8",
                    "sheet": "审定表K8-2",
                    "cell": "D1",
                    "addr_id": "K8/K8-2/D1",
                    "identity_kind": "wp",
                    "identity_reason": None,
                }],
            )
        ]
        cwr_file = tmp_path / "cwr.json"
        cwr_file.write_text(_make_cwr_json(refs), encoding="utf-8")
        monkeypatch.setenv("CROSS_WP_REF_PATH", str(cwr_file))

        # 项目里有 K8 底稿，sheet 目录只有 K8-1（K8-2 被删）
        self._setup_db_mock(
            mock_db,
            existing_codes={"K8"},
            stale_codes=set(),
            sheet_pairs={("K8", "审定表K8-1")},
        )

        result = await get_cross_cycle_breakage(db=mock_db, project_id=uuid4())

        assert len(result.items) == 1
        assert result.items[0].reason == "target_sheet_missing"
        assert result.items[0].target_wp_code == "K8"
        assert result.summary.blocking == 1

    @pytest.mark.asyncio
    async def test_sheet_present_via_project_override_not_breakage(
        self, mock_db, monkeypatch, tmp_path
    ):
        """表在项目级 override 里（自定义表）不算断裂——两条查询路径合并生效。"""
        refs = [
            _make_reference(
                ref_id="CW-OVR-01",
                severity="warning",
                targets=[{
                    "wp_code": "K8",
                    "sheet": "自定义表K8-9",
                    "addr_id": "K8/K8-9",
                    "identity_kind": "wp",
                }],
            )
        ]
        cwr_file = tmp_path / "cwr.json"
        cwr_file.write_text(_make_cwr_json(refs), encoding="utf-8")
        monkeypatch.setenv("CROSS_WP_REF_PATH", str(cwr_file))

        # override 路径提供该表（落在 split 之后的后一半）
        self._setup_db_mock(
            mock_db,
            existing_codes={"K8", "Z9"},  # 两个 wp_code 保证 split>0
            stale_codes=set(),
            sheet_pairs={("K8", "自定义表K8-9"), ("Z9", "审定表Z9-1")},
        )

        result = await get_cross_cycle_breakage(db=mock_db, project_id=uuid4())

        assert len(result.items) == 0

    @pytest.mark.asyncio
    async def test_addr_id_target_wp_missing_still_target_missing(
        self, mock_db, monkeypatch, tmp_path
    ):
        """addr_id 存在但底稿本身不在项目里 ⇒ 仍是 target_missing（不误报表缺失）。"""
        refs = [
            _make_reference(
                ref_id="CW-GONE-01",
                severity="required",
                targets=[{
                    "wp_code": "GONE",
                    "sheet": "审定表GONE-1",
                    "addr_id": "GONE/GONE-1/D1",
                    "identity_kind": "wp",
                }],
            )
        ]
        cwr_file = tmp_path / "cwr.json"
        cwr_file.write_text(_make_cwr_json(refs), encoding="utf-8")
        monkeypatch.setenv("CROSS_WP_REF_PATH", str(cwr_file))

        self._setup_db_mock(
            mock_db, existing_codes={"K8"}, stale_codes=set(), sheet_pairs=set()
        )

        result = await get_cross_cycle_breakage(db=mock_db, project_id=uuid4())

        assert len(result.items) == 1
        assert result.items[0].reason == "target_missing"

    @pytest.mark.asyncio
    async def test_addr_id_present_and_sheet_exists_no_breakage(
        self, mock_db, monkeypatch, tmp_path
    ):
        """addr_id 存在且表在 ⇒ 无断裂（sheet 判定不误伤）。"""
        refs = [
            _make_reference(
                ref_id="CW-OK-01",
                severity="blocking",
                targets=[{
                    "wp_code": "K8",
                    "sheet": "审定表K8-1",
                    "cell": "D1",
                    "addr_id": "K8/K8-1/D1",
                    "identity_kind": "wp",
                }],
            )
        ]
        cwr_file = tmp_path / "cwr.json"
        cwr_file.write_text(_make_cwr_json(refs), encoding="utf-8")
        monkeypatch.setenv("CROSS_WP_REF_PATH", str(cwr_file))

        self._setup_db_mock(
            mock_db,
            existing_codes={"K8"},
            stale_codes=set(),
            sheet_pairs={("K8", "审定表K8-1")},
        )

        result = await get_cross_cycle_breakage(db=mock_db, project_id=uuid4())

        assert len(result.items) == 0

    @pytest.mark.asyncio
    async def test_null_addr_id_falls_back_to_wp_code_check(
        self, mock_db, monkeypatch, tmp_path
    ):
        """addr_id 为 null（unresolved / cross_module 有 wp_code）回退 wp_code 判定不漏报。"""
        refs = [
            _make_reference(
                ref_id="CW-FB-01",
                severity="warning",
                targets=[{
                    "wp_code": "MISSING2",
                    "sheet": "某表MISSING2-1",
                    "addr_id": None,
                    "identity_kind": "unresolved",
                    "identity_reason": "在「MISSING2」下找不到名称或编码为「某表MISSING2-1」的表",
                }],
            )
        ]
        cwr_file = tmp_path / "cwr.json"
        cwr_file.write_text(_make_cwr_json(refs), encoding="utf-8")
        monkeypatch.setenv("CROSS_WP_REF_PATH", str(cwr_file))

        self._setup_db_mock(
            mock_db, existing_codes={"K8"}, stale_codes=set(), sheet_pairs=set()
        )

        result = await get_cross_cycle_breakage(db=mock_db, project_id=uuid4())

        assert len(result.items) == 1
        assert result.items[0].reason == "target_missing"
        # 回退路径不查 sheet 判定 → 不产出 target_sheet_missing
        assert result.items[0].reason != "target_sheet_missing"

    @pytest.mark.asyncio
    async def test_addr_id_target_stale_still_target_stale(
        self, mock_db, monkeypatch, tmp_path
    ):
        """addr_id 存在、表在、但底稿 prefill_stale ⇒ target_stale（原语义不破坏）。"""
        refs = [
            _make_reference(
                ref_id="CW-ST-01",
                severity="warning",
                targets=[{
                    "wp_code": "K8",
                    "sheet": "审定表K8-1",
                    "addr_id": "K8/K8-1/D1",
                    "identity_kind": "wp",
                }],
            )
        ]
        cwr_file = tmp_path / "cwr.json"
        cwr_file.write_text(_make_cwr_json(refs), encoding="utf-8")
        monkeypatch.setenv("CROSS_WP_REF_PATH", str(cwr_file))

        self._setup_db_mock(
            mock_db,
            existing_codes={"K8"},
            stale_codes={"K8"},
            sheet_pairs={("K8", "审定表K8-1")},
        )

        result = await get_cross_cycle_breakage(db=mock_db, project_id=uuid4())

        assert len(result.items) == 1
        assert result.items[0].reason == "target_stale"
