"""全链路一致性校验服务

spec dashboard-consistency-gate-source：检查项来自一致性门禁 ``ConsistencyGate.run_all_checks``
（五态：通过 / 失败 / 未执行 / 不适用 / 异常），不再自判「有数据就通过」的假项；
另保留「调整额快照→实时」一项真比对（门禁没有同类检查，见 requirements R2.3）。

原先的四个假判定（四表→试算表 / 试算表→报表 / 报表→附注 / 附注→底稿）与
只看 ``prefill_stale`` 的试算表→底稿已删除——门禁的试算平衡 / 报表平衡 /
利润表勾稽 / 附注完整性 / 数据新鲜度等检查覆盖同一环节且是真比对。
异常也不再「降级通过」：任一项异常按 ``error`` 返回，不计入通过。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

#: 调整额检查项的固定名与 branch_id（形状与门禁项一致）
_ADJ_CHECK_NAME = "调整额快照→实时"
_ADJ_BRANCH_ID = "adj_snapshot_vs_realtime"


def _counts_of(checks: list[dict]) -> dict[str, int]:
    """按五态现算计数（含调整额一项；不复用门禁 status_counts 免得两处口径漂移）。"""
    counts = {"passed": 0, "failed": 0, "not_executed": 0, "not_applicable": 0, "error": 0}
    for c in checks:
        status = c.get("status")
        if status in counts:
            counts[status] += 1
        else:  # 老形状兜底（不应出现）：按字段推断，认不出记异常
            counts["error"] += 1
    return counts


class ConsistencyCheckService:
    """全链路一致性校验"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def check_full_chain(self, project_id: UUID, year: int) -> dict:
        """一次性校验全链路：门禁全部检查项 + 调整额快照→实时一项。

        门禁整体调用异常不吞（交给路由 500，前端按「未执行」显示）；单项异常由
        门禁 ``@_guarded`` / 本服务自己的 try 落成 ``error`` 状态，不计入通过。
        """
        from app.services.consistency_gate import ConsistencyGate

        gate = ConsistencyGate(self.db)
        result = await gate.run_all_checks(project_id, year)

        checks: list[dict] = [
            {
                "check_name": c.check_name,
                "passed": c.passed,
                "status": c.status,
                "reason": c.reason,
                "branch_id": c.branch_id,
                "details": c.details,
                "severity": c.severity,
            }
            for c in result.checks
        ]
        checks.append(await self._adjustment_snapshot_item(project_id, year))

        counts = _counts_of(checks)
        # 只有每一项都是「通过」或「不适用」时才算全部一致（error / not_executed 都不算一致）
        all_consistent = bool(checks) and all(
            c["status"] in ("passed", "not_applicable") for c in checks
        )
        return {
            "project_id": str(project_id),
            "year": year,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "all_consistent": all_consistent,
            "counts": counts,
            "total": len(checks),
            "checks": checks,
        }

    async def _adjustment_snapshot_item(self, project_id: UUID, year: int) -> dict:
        """调整额**持久化快照** vs **实时汇总**（五态同形；异常 ⇒ error 不吞成通过）。

        spec: tb-adjustment-column-formula-closure Phase 1 Task 1.11

        两个口径：
        - 快照 = ``trial_balance.aje_adjustment`` / ``rje_adjustment``
          （由 ``recalc_adjustments`` 落列，是 ``TB(code,'AJE调整')`` 在报表域读到的值）
        - 实时 = ``adjustment_amount_source.adj_net_batch``
          （按当前 approved 分录现算，是 ``ADJ(code,'aje_net')`` 读到的值）

        🔴 **本检查不做自动 recalc**（需求 3.3 明确不承诺）。它只让不一致
        **可被发现** —— 改造前两个口径的差异是完全静默的：界面显示快照值（可能
        全 0），而公式引擎按实时值算，没有任何地方报告二者不等。

        口径与试算平衡表调整列一致（口径矩阵第 4 行）：仅 approved + 排除 workpaper。
        """
        try:
            return await self._check_adjustment_snapshot_vs_realtime(project_id, year)
        except Exception as e:  # noqa: BLE001 —— 异常是结论（error），不是通过
            logger.warning("调整额快照→实时检查异常: project=%s year=%s: %s", project_id, year, e)
            return {
                "check_name": _ADJ_CHECK_NAME,
                "passed": False,
                "status": "error",
                "reason": f"检查异常：{e}",
                "branch_id": _ADJ_BRANCH_ID,
                "details": "",
                "severity": "warning",
            }

    async def _check_adjustment_snapshot_vs_realtime(
        self, project_id: UUID, year: int
    ) -> dict:
        """校验: 调整额快照 vs 实时汇总（五态同形字典）。"""
        from app.models.audit_platform_models import TrialBalance
        from app.services.adjustment_amount_source import (
            DEFAULT_INCLUDE_STATUSES,
            adj_net_batch,
        )

        tb_q = sa.select(
            TrialBalance.standard_account_code,
            TrialBalance.account_name,
            TrialBalance.aje_adjustment,
            TrialBalance.rje_adjustment,
        ).where(
            TrialBalance.project_id == project_id,
            TrialBalance.year == year,
            TrialBalance.is_deleted == sa.false(),
        )
        tb_rows = (await self.db.execute(tb_q)).all()
        if not tb_rows:
            return {
                "check_name": _ADJ_CHECK_NAME,
                "passed": False,
                "status": "not_executed",
                "reason": "试算表无数据，无法核对调整额",
                "branch_id": f"{_ADJ_BRANCH_ID}.missing_tb",
                "details": "",
                "severity": "warning",
                "total_items": 0,
                "passed_items": 0,
                "failed_items": [],
            }

        # 快照按科目聚合（同一科目可能多 company_code 行）
        snapshot: dict[str, dict[str, Decimal]] = {}
        names: dict[str, str] = {}
        for r in tb_rows:
            code = r.standard_account_code
            if not code:
                continue
            bucket = snapshot.setdefault(
                code, {"aje": Decimal("0"), "rje": Decimal("0")}
            )
            bucket["aje"] += r.aje_adjustment or Decimal("0")
            bucket["rje"] += r.rje_adjustment or Decimal("0")
            names.setdefault(code, r.account_name or "")

        realtime = await adj_net_batch(
            self.db,
            project_id=project_id,
            year=year,
            account_codes=set(snapshot.keys()),
            include_statuses=DEFAULT_INCLUDE_STATUSES,
            exclude_origins=frozenset({"workpaper"}),
        )

        # 容差与既有各层一致（0.01），避免 Decimal 尾差刷告警
        tolerance = Decimal("0.01")
        failed: list[dict] = []
        for code, snap in sorted(snapshot.items()):
            live = realtime.get(code, {})
            for kind, snap_key in (("aje", "aje_net"), ("rje", "rje_net")):
                snap_val = snap[kind]
                live_val = live.get(snap_key, Decimal("0"))
                if abs(snap_val - live_val) > tolerance:
                    failed.append({
                        "entity_type": "account",
                        "entity_id": code,
                        "message": (
                            f"{names.get(code, code)} 的{kind.upper()}调整："
                            f"试算表持久化列 {snap_val} 与实时汇总 {live_val} 不一致"
                            f"（差额 {snap_val - live_val}）。"
                            f"重算调整额后可消除；本检查不自动重算。"
                        ),
                    })

        total = len(snapshot) * 2  # 每科目两类调整
        if failed:
            logger.warning(
                "调整额快照与实时汇总不一致：project=%s year=%s 不一致项=%d/%d",
                project_id, year, len(failed), total,
            )
        shown = failed[:5]
        return {
            "check_name": _ADJ_CHECK_NAME,
            "passed": not failed,
            "status": "failed" if failed else "passed",
            "reason": (
                f"{len(failed)} 项不一致：" + "；".join(
                    f["message"] for f in shown
                ) + ("…" if len(failed) > len(shown) else "")
            ) if failed else "",
            "branch_id": _ADJ_BRANCH_ID,
            "details": f"不一致 {len(failed)} / 总数 {total}",
            "severity": "warning",
            # 兼容旧消费方的逐条明细字段
            "total_items": total,
            "passed_items": total - len(failed),
            "failed_items": failed[:20],
        }

    async def get_tb_wp_consistency(self, project_id: UUID, year: int) -> list[dict]:
        """获取试算表每行的底稿一致性状态（供 TrialBalance.vue 使用）

        Phase 9 Task 9.16
        """
        from app.models.audit_platform_models import TrialBalance
        from app.models.workpaper_models import WorkingPaper, WpIndex

        # 获取试算表
        tb_q = sa.select(
            TrialBalance.standard_account_code,
            TrialBalance.audited_amount,
        ).where(
            TrialBalance.project_id == project_id,
            TrialBalance.year == year,
            TrialBalance.is_deleted == False,  # noqa: E712
        )
        tb_rows = (await self.db.execute(tb_q)).all()

        # 获取底稿（通过 wp_code 前缀匹配科目循环）
        wp_q = (
            sa.select(WpIndex.wp_code, WpIndex.audit_cycle, WorkingPaper.id, WorkingPaper.parsed_data, WorkingPaper.prefill_stale)
            .join(WorkingPaper, WorkingPaper.wp_index_id == WpIndex.id)
            .where(
                WpIndex.project_id == project_id,
                WpIndex.is_deleted == False,  # noqa: E712
                WorkingPaper.is_deleted == False,  # noqa: E712
            )
        )
        wps = (await self.db.execute(wp_q)).all()
        wp_map = {w.wp_code: w for w in wps}

        results = []
        for tb in tb_rows:
            # 简化：暂时返回 not_linked 状态
            results.append({
                "account_code": tb.standard_account_code,
                "wp_id": None,
                "wp_code": None,
                "status": "not_linked",
                "diff_amount": None,
            })

        return results

    async def update_workpaper_consistency(self, wp_id: str, project_id: UUID) -> dict | None:
        """底稿保存后：比对审定数与试算表，写入 wp_consistency 状态到 parsed_data。

        从 event_handlers._on_workpaper_saved 提取，便于独立测试。

        Returns
        -------
        dict | None
            写入的 wp_consistency 字典，或 None（无需更新时）
        """
        from app.models.audit_platform_models import TrialBalance
        from app.models.workpaper_models import WorkingPaper, WpIndex
        import json

        # 1. 查找底稿及其 parsed_data
        wp_result = await self.db.execute(
            sa.select(WorkingPaper).where(
                WorkingPaper.id == wp_id,
                WorkingPaper.is_deleted == sa.false(),
            )
        )
        wp = wp_result.scalar_one_or_none()
        if not wp or not wp.parsed_data:
            return None

        # 2. 从 parsed_data 提取审定数
        wp_audited = wp.parsed_data.get("audited_amount")
        if wp_audited is None:
            return None

        # 3. 查找底稿编码
        idx_result = await self.db.execute(
            sa.select(WpIndex.wp_code).where(WpIndex.id == wp.wp_index_id)
        )
        wp_code = idx_result.scalar_one_or_none()
        if not wp_code:
            return None

        # 4. 通过 wp_account_mapping.json 查找关联科目
        from pathlib import Path
        mapping_file = Path(__file__).parent.parent.parent / "data" / "wp_account_mapping.json"
        if not mapping_file.exists():
            return None
        with open(mapping_file, "r", encoding="utf-8-sig") as f:
            mappings = json.load(f).get("mappings", [])
        mapping = next((m for m in mappings if m.get("wp_code") == wp_code), None)
        if not mapping:
            return None

        codes = mapping.get("account_codes", [])
        if not codes:
            return None

        # 5. 从试算表取审定数比对
        tb_result = await self.db.execute(
            sa.select(
                sa.func.coalesce(sa.func.sum(TrialBalance.audited_amount), 0)
            ).where(
                TrialBalance.project_id == project_id,
                TrialBalance.standard_account_code.in_(codes),
                TrialBalance.is_deleted == sa.false(),
            )
        )
        tb_total = Decimal(str(tb_result.scalar() or 0))
        wp_val = Decimal(str(wp_audited))
        diff = abs(tb_total - wp_val)

        # 6. 写入一致性状态
        consistency = {
            "status": "consistent" if diff < Decimal("0.01") else "inconsistent",
            "tb_amount": str(tb_total),
            "wp_amount": str(wp_val),
            "diff_amount": str(diff),
        }
        wp.parsed_data = {**wp.parsed_data, "wp_consistency": consistency}
        await self.db.flush()

        logger.info(
            "wp_consistency updated: wp=%s status=%s diff=%s",
            wp_id, consistency["status"], diff,
        )
        return consistency
