"""试算平衡口径识别测试（需求 16.1，ADR-FHIC-15）。

4 口径夹具（debit_positive / v2_positive × 已结转 / 未结转）
+ 资不抵债 + 医疗器械 / 华氏真 PG 只读。
"""
from __future__ import annotations

from decimal import Decimal

import pytest
import pytest_asyncio

from app.services.consistency_gate._tb_sign import (
    EXPECTED_CATEGORIES,
    BalanceVerdict,
    balance_diff,
)

D = Decimal

# ---------------------------------------------------------------------------
# 纯函数单测：balance_diff
# ---------------------------------------------------------------------------


class TestBalanceDiffPure:
    """4 口径 + 资不抵债 + 口径未知"""

    def test_v2_positive_settled(self):
        """v2 口径、已结转（收入 / 费用 = 0）：asset − liability − equity"""
        sums = {
            "asset": D("1000"), "liability": D("600"), "equity": D("400"),
            "revenue": D("0"), "expense": D("0"),
        }
        v = balance_diff(sums)
        assert v.convention == "v2_positive"
        assert v.diff == D("0")
        assert v.warning == ""

    def test_v2_positive_unsettled(self):
        """v2 口径、未结转（收入/费用非 0）"""
        sums = {
            "asset": D("1500"), "liability": D("600"), "equity": D("400"),
            "revenue": D("800"), "expense": D("300"),
        }
        # diff = 1500 − 600 − 400 − (800 − 300) = 1500 − 600 − 400 − 500 = 0
        v = balance_diff(sums)
        assert v.convention == "v2_positive"
        assert v.diff == D("0")

    def test_debit_positive_settled(self):
        """借正贷负口径、已结转：五类之和"""
        sums = {
            "asset": D("1000"), "liability": D("-600"), "equity": D("-400"),
            "revenue": D("0"), "expense": D("0"),
        }
        v = balance_diff(sums)
        assert v.convention == "debit_positive"
        assert v.diff == D("0")
        assert "借正贷负" in v.warning

    def test_debit_positive_unsettled(self):
        """借正贷负口径、未结转"""
        sums = {
            "asset": D("1500"), "liability": D("-600"), "equity": D("-400"),
            "revenue": D("-800"), "expense": D("300"),
        }
        # diff = 1500 + (-600) + (-400) + (-800) + 300 = 0
        v = balance_diff(sums)
        assert v.convention == "debit_positive"
        assert v.diff == D("0")

    def test_v2_insolvent(self):
        """v2 资不抵债：权益 < 0、负债 > 0 → 仍按 v2"""
        sums = {
            "asset": D("100"), "liability": D("200"), "equity": D("-100"),
            "revenue": D("0"), "expense": D("0"),
        }
        # diff = 100 − 200 − (−100) − 0 = 0
        v = balance_diff(sums)
        assert v.convention == "v2_positive"
        assert v.diff == D("0")

    def test_sign_unknown(self):
        """负债与权益都为 0 → convention=None"""
        sums = {
            "asset": D("100"), "liability": D("0"), "equity": D("0"),
            "revenue": D("0"), "expense": D("0"),
        }
        v = balance_diff(sums)
        assert v.convention is None
        assert "无法识别" in v.warning

    def test_liability_zero_equity_positive(self):
        """负债 = 0、权益 > 0 → v2"""
        sums = {
            "asset": D("500"), "liability": D("0"), "equity": D("500"),
            "revenue": D("0"), "expense": D("0"),
        }
        v = balance_diff(sums)
        assert v.convention == "v2_positive"

    def test_liability_zero_equity_negative(self):
        """负债 = 0、权益 < 0 → 借正贷负"""
        sums = {
            "asset": D("500"), "liability": D("0"), "equity": D("-500"),
            "revenue": D("0"), "expense": D("0"),
        }
        v = balance_diff(sums)
        assert v.convention == "debit_positive"

    def test_nonzero_diff(self):
        """差额非 0"""
        sums = {
            "asset": D("1100"), "liability": D("600"), "equity": D("400"),
            "revenue": D("0"), "expense": D("0"),
        }
        v = balance_diff(sums)
        assert v.convention == "v2_positive"
        assert v.diff == D("100")  # 1100 − 600 − 400 = 100

    def test_missing_category_defaults_zero(self):
        """缺失的类别按 0 处理"""
        sums = {"asset": D("100"), "liability": D("100")}
        v = balance_diff(sums)
        assert v.convention == "v2_positive"
        assert v.diff == D("0")

    def test_settled_books_use_settled_basis(self):
        """年末已结账：权益已含本年利润，收入 / 费用仍带本期发生额 ⇒ 取已结转口径（原先多减一次净利润误报）。"""
        sums = {"asset": D("1000"), "liability": D("600"), "equity": D("400"),
                "revenue": D("500"), "expense": D("400")}
        v = balance_diff(sums)
        assert (v.basis, v.diff, v.diff_unsettled, v.diff_settled) == ("settled", D("0"), D("-100"), D("0"))

    def test_v2_uses_natural_sums_for_contra_accounts(self):
        """正数口径：资产类备抵（累计折旧 100，正数存）在 natural_sums 里已取负，差额按它算。"""
        raw = {"asset": D("1100"), "liability": D("500"), "equity": D("400"), "revenue": D("0"), "expense": D("0")}
        natural = {**raw, "asset": D("900")}
        assert balance_diff(raw).diff == D("200")
        v = balance_diff(raw, natural)
        assert v.convention == "v2_positive" and v.diff == D("0")

    def test_debit_positive_ignores_natural_sums(self):
        """借正贷负口径：备抵本身带负号，差额只按原样合计算。"""
        raw = {"asset": D("900"), "liability": D("-500"), "equity": D("-400"), "revenue": D("0"), "expense": D("0")}
        v = balance_diff(raw, {**raw, "asset": D("123")})
        assert v.convention == "debit_positive" and v.diff == D("0")

    def test_real_imbalance_still_reported(self):
        """两种口径都不平 ⇒ 如实给较小的差额，不掩盖问题。"""
        sums = {"asset": D("1000"), "liability": D("600"), "equity": D("300"),
                "revenue": D("50"), "expense": D("0")}
        v = balance_diff(sums)
        assert v.diff == D("50") and v.basis == "unsettled" and v.diff_settled == D("100")


# ---------------------------------------------------------------------------
# 真 PG 只读（需求 16.1 后半）
# ---------------------------------------------------------------------------

@pytest.mark.pg_only
class TestTbBalanceSignConventionPG:
    """医疗器械 / 华氏真 PG 只读：生产差额 = 独立 SQL 差额"""

    @pytest_asyncio.fixture()
    async def _projects(self, pg_tx):
        """返回有试算表的活项目列表（只读）"""
        from sqlalchemy import text

        sql = text("""
            SELECT DISTINCT p.id, p.name,
                   COALESCE(p.audit_year, EXTRACT(YEAR FROM p.audit_period_end)::int) AS year
            FROM projects p
            JOIN trial_balance tb ON tb.project_id = p.id AND tb.is_deleted = false
            WHERE p.is_deleted = false
              AND COALESCE(p.audit_year, EXTRACT(YEAR FROM p.audit_period_end)::int) IS NOT NULL
        """)
        result = await pg_tx.execute(sql)
        return result.all()

    async def _gold_diff_for(self, pg_tx, project_id, year):
        """独立 SQL 差额计算（叶子规则与合计不 import 生产代码；方向判定是平台单一来源，直接用）。

        2026-12-22 口径（spec real-project-eval-defect-closure R3）：叶子 = 无更长前缀子码；本级有数、下级全 0 时
        取本级（与报表取数同一规则）；正数口径下方向与类别相反的科目取负。
        """
        from sqlalchemy import text

        from app.services.ledger_import.direction_resolver import resolve_direction_with_project_override

        natural = {"asset": "debit", "expense": "debit", "liability": "credit", "equity": "credit",
                   "revenue": "credit"}
        rows = (await pg_tx.execute(text("""
            SELECT standard_account_code, account_category, audited_amount, account_name
            FROM trial_balance
            WHERE project_id = :pid AND year = :yr AND is_deleted = false
        """), {"pid": project_id, "yr": year})).all()
        if not rows:
            return None
        chart: dict[str, tuple] = {}
        for code, name, direction in (await pg_tx.execute(text("""
            SELECT account_code, account_name, direction FROM account_chart
            WHERE project_id = :pid AND source = 'standard' AND is_deleted = false
        """), {"pid": project_id})).all():
            if code not in chart or len(name or "") < len(chart[code][1] or ""):
                chart[code] = (direction, name)

        by_cat: dict[str, list[tuple[str, Decimal, str]]] = {}
        for code, cat, amt, name in rows:
            c = str(getattr(cat, "value", cat)) if cat else "unknown"
            by_cat.setdefault(c, []).append((str(code or ""), Decimal(str(amt)) if amt is not None else Decimal("0"),
                                             name or ""))

        def _leaves(items):
            amount: dict[str, Decimal] = {}
            for c, a, _n in items:
                amount[c] = amount.get(c, Decimal("0")) + a
            codes = set(amount)
            pure = {c for c in codes if not any(o != c and o.startswith(c) for o in codes)}
            promoted: set[str] = set()
            for p in sorted(codes - pure, key=len):
                if any(p.startswith(q) for q in promoted) or abs(amount[p]) <= Decimal("0.005"):
                    continue
                if all(amount[d] == 0 for d in codes if d != p and d.startswith(p)):
                    promoted.add(p)
            keep = {c for c in pure if not any(c != p and c.startswith(p) for p in promoted)} | promoted
            return [it for it in items if it[0] in keep]

        raw, signed = {}, {}
        for cat, items in by_cat.items():
            if cat not in natural:
                continue
            leaves = _leaves(items)
            raw[cat] = sum((a for _c, a, _n in leaves), Decimal("0"))
            total = Decimal("0")
            for c, a, n in leaves:
                direction, std_name = chart.get(c, (None, None))
                d = resolve_direction_with_project_override(c, n, direction, standard_name=std_name)
                total += a if d == natural[cat] else -a
            signed[cat] = total
        return balance_diff(raw, signed)

    @pytest.mark.asyncio
    async def test_active_projects_diff_matches_gold(self, pg_tx, _projects):
        """每个有试算表的活项目：生产差额 = 独立 SQL 差额"""
        from app.services.consistency_gate._gate import ConsistencyGate

        assert len(_projects) > 0, "快照库无有试算表的活项目"
        gate = ConsistencyGate(pg_tx)

        for row in _projects:
            pid, name, year = row[0], row[1], row[2]
            gold = await self._gold_diff_for(pg_tx, pid, year)
            if gold is None:
                continue
            prod = await gate.check_tb_balance(pid, year)

            if gold.convention is None:
                assert prod.status in ("not_executed",), (
                    f"{name}: 口径未知但生产未标 not_executed"
                )
                continue

            assert prod.status in ("passed", "failed"), (
                f"{name}: 生产状态 {prod.status}"
            )
            assert f"差额={gold.diff:,.2f}" in prod.details, (
                f"{name}: 生产差额与金标准不符\n"
                f"  金标准 diff={gold.diff}, convention={gold.convention}\n"
                f"  生产 details={prod.details}"
            )
            assert f"口径={gold.convention}" in prod.details, (
                f"{name}: 口径不符, 金标准={gold.convention}"
            )



# ---------------------------------------------------------------------------
# unknown_category 分支覆盖（非 PG，mock 查询结果）
# ---------------------------------------------------------------------------

class TestUnknownCategoryBranch:
    """tb_balance.unknown_category 分支：数据含未知科目类别时 → not_executed"""

    def test_unknown_category_returns_not_executed(self):
        """account_category 含 EXPECTED_CATEGORIES 之外的值"""
        import asyncio
        from unittest.mock import AsyncMock, MagicMock

        from app.services.consistency_gate._impl import ConsistencyGate
        from app.services.consistency_gate._models import CheckItem

        # 模拟 db.execute 返回含未知类别的行
        mock_result = MagicMock()
        mock_result.all.return_value = [
            ("9999", "alien_type", D("100")),
            ("1001", "asset", D("100")),
        ]
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)
        # begin_nested 上下文管理器
        mock_nested = AsyncMock()
        mock_nested.__aenter__ = AsyncMock(return_value=None)
        mock_nested.__aexit__ = AsyncMock(return_value=False)
        mock_db.begin_nested = MagicMock(return_value=mock_nested)

        gate = ConsistencyGate(mock_db)

        # asyncio.run 每次新建循环：get_event_loop() 与先跑的用例同进程时报「no current event loop」（2026-10-30 复现）
        item = asyncio.run(
            gate.check_tb_balance("00000000-0000-0000-0000-000000000001", 2025)
        )

        assert isinstance(item, CheckItem)
        assert item.status == "not_executed"
        assert item.branch_id == "tb_balance.unknown_category"
        assert "alien_type" in item.reason
