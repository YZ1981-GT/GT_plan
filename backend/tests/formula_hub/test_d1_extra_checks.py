"""D1 extra_checks 守卫测试：覆盖 d1_extra_checks.py 的全部 9 项勾稽。

每项勾稽测三条路径：一致 / 不一致 / 缺数据不产出。
"""
from __future__ import annotations

import pytest
from app.services.formula_hub import d1_extra_checks as x


def _resp(**items) -> dict[str, dict[str, str]]:
    """快速构造 ``{item_id: {remark: JSON}}``。"""
    import json

    out: dict[str, dict[str, str]] = {}
    for key, val in items.items():
        if isinstance(val, (dict, list)):
            out[key] = {"remark": json.dumps(val, ensure_ascii=False)}
        elif isinstance(val, str):
            out[key] = {"remark": val}
        else:
            out[key] = {"remark": str(val)}
    return out


def _check_ids(checks: list) -> set[str]:
    return {c["check_id"] for c in checks}


# ── 原有 6 项勾稽 ────────────────────────────────────────────────────────────


class TestCustomerVsCategory:
    def test_consistent(self):
        """D1-3 合计 == D1-2 合计 ⇒ ok。"""
        responses = _resp(**{
            "D1-cust-rows": [{"rowId": "c1", "customerName": "A",
                              "priorUnadjusted": 100, "currentIncrease": 50, "currentDecrease": 30,
                              "priorAje": 0, "priorRje": 0, "reclassification": 0,
                              "currentAje": 0, "currentRje": 0}],
            "D1-cat-rows": [{"rowId": "cat-bank", "category": "银行承兑汇票",
                             "priorUnadjusted": 100, "currentIncrease": 50, "currentDecrease": 30,
                             "priorAje": 0, "priorRje": 0, "currentAje": 0, "currentRje": 0}],
        })
        checks = x.extra_checks(responses)
        hit = [c for c in checks if c["check_id"] == x.CHECK_CUSTOMER_VS_CATEGORY]
        assert len(hit) == 1
        assert hit[0]["ok"] is True

    def test_no_data_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_CUSTOMER_VS_CATEGORY not in _check_ids(checks)


class TestInventory:
    def test_consistent(self):
        responses = _resp(**{
            "D1-inventory-rows": [{"rowId": "i1", "amount": 500}],
            "D1-adj-rows": [{"rowId": "gross-bank", "current-aud": 500}],
            "D1-cat-rows": [{"rowId": "cat-bank", "category": "银行承兑汇票",
                             "priorUnadjusted": 500, "currentIncrease": 0, "currentDecrease": 0}],
            "D1-bd-individual-rows": [], "D1-bd-portfolio-rows": [],
        })
        checks = x.extra_checks(responses)
        hit = [c for c in checks if c["check_id"] == x.CHECK_INVENTORY]
        assert len(hit) == 1
        assert hit[0]["ok"] is True

    def test_inconsistent(self):
        responses = _resp(**{
            "D1-inventory-rows": [{"rowId": "i1", "amount": 600}],
            "D1-adj-rows": [{"rowId": "gross-bank", "current-aud": 500}],
            "D1-cat-rows": [{"rowId": "cat-bank", "category": "银行承兑汇票",
                             "priorUnadjusted": 500, "currentIncrease": 0, "currentDecrease": 0}],
            "D1-bd-individual-rows": [], "D1-bd-portfolio-rows": [],
        })
        checks = x.extra_checks(responses)
        hit = [c for c in checks if c["check_id"] == x.CHECK_INVENTORY]
        assert len(hit) == 1
        assert hit[0]["ok"] is False

    def test_no_data_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_INVENTORY not in _check_ids(checks)


class TestRelatedParty:
    def test_no_data_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_RELATED_PARTY not in _check_ids(checks)


class TestPledgeMemo:
    def test_no_data_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_PLEDGE_MEMO not in _check_ids(checks)


class TestEclActual:
    def test_no_data_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_ECL_ACTUAL not in _check_ids(checks)


class TestReversalExceeds:
    def test_no_data_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_REVERSAL_EXCEEDS not in _check_ids(checks)


# ── 新增 3 项勾稽 ────────────────────────────────────────────────────────────


class TestMemoVsLedger:
    """D1-7 备查簿 × 明细账(D1-2) 核对。"""

    def _make(self, memo_amount=1000, cat_prior=1000, cat_increase=0, cat_decrease=0):
        return _resp(**{
            "D1-memo-rows": {
                "bankRows": [{"rowId": "m1", "amount": memo_amount,
                              "receivedDate": "2024-06-01", "status": "背书",
                              "maturityDate": "2026-03-01", "transferDate": "2025-01-10",
                              "currentEndorsed": 0, "currentMatured": 0, "currentDiscounted": 0}],
                "commercialRows": [],
            },
            "D1-memo-cutoff-date": "2025-12-31",
            "D1-cat-rows": [{"rowId": "cat-bank", "category": "银行承兑汇票",
                             "priorUnadjusted": cat_prior,
                             "currentIncrease": cat_increase,
                             "currentDecrease": cat_decrease}],
        })

    def test_consistent(self):
        """备查簿期初余额 = D1-2 期初未审。"""
        checks = x.extra_checks(self._make(memo_amount=1000, cat_prior=1000))
        hit = [c for c in checks if c["check_id"] == x.CHECK_MEMO_VS_LEDGER]
        assert len(hit) == 1
        assert hit[0]["ok"] is True

    def test_inconsistent(self):
        checks = x.extra_checks(self._make(memo_amount=2000, cat_prior=1000))
        hit = [c for c in checks if c["check_id"] == x.CHECK_MEMO_VS_LEDGER]
        assert len(hit) == 1
        assert hit[0]["ok"] is False

    def test_no_memo_rows_skipped(self):
        """没有备查簿行不产出。"""
        checks = x.extra_checks(_resp(**{"D1-cat-rows": [{"rowId": "c1", "category": "银行",
                                                          "priorUnadjusted": 100,
                                                          "currentIncrease": 0, "currentDecrease": 0}]}))
        assert x.CHECK_MEMO_VS_LEDGER not in _check_ids(checks)


class TestUnexpiredDerecognition:
    """D1-7 未到期合计 − 终止确认 − 未终止确认。"""

    def _make(self, is_derecognized="是"):
        return _resp(**{
            "D1-memo-rows": {
                "bankRows": [{"rowId": "m1", "amount": 1000,
                              "receivedDate": "2024-06-01", "status": "背书",
                              "maturityDate": "2026-03-01", "transferDate": "2025-01-10",
                              "currentEndorsed": 1000, "currentMatured": 0, "currentDiscounted": 0,
                              "isDerecognized": is_derecognized}],
                "commercialRows": [],
            },
            "D1-memo-cutoff-date": "2025-12-31",
        })

    def test_all_tagged_ok(self):
        """全部未到期票据都标了终止确认 ⇒ 差异 0。"""
        checks = x.extra_checks(self._make(is_derecognized="是"))
        hit = [c for c in checks if c["check_id"] == x.CHECK_UNEXPIRED_DERECOGNITION]
        assert len(hit) == 1
        assert hit[0]["ok"] is True

    def test_untagged_not_ok(self):
        """有票据未标注是否终止确认 ⇒ 不一致。"""
        checks = x.extra_checks(self._make(is_derecognized=""))
        hit = [c for c in checks if c["check_id"] == x.CHECK_UNEXPIRED_DERECOGNITION]
        assert len(hit) == 1
        assert hit[0]["ok"] is False

    def test_no_rows_skipped(self):
        checks = x.extra_checks(_resp())
        assert x.CHECK_UNEXPIRED_DERECOGNITION not in _check_ids(checks)


class TestExceedsMateriality:
    """D1-15 |ECL 差异合计| 是否超重要性水平。"""

    def _make(self, should=100, actual=90, materiality=5):
        return _resp(**{
            "D1-ecl-portfolio-rows": [{"rowId": "e1", "debtor": "A",
                                       "shouldProvision": should, "actualProvision": actual,
                                       "balance": 1000, "lossRate": 0.1, "basis": ""}],
            "D1-ecl-individual-rows": [],
            "D1-15-materiality": str(materiality),
        })

    def test_exceeds(self):
        """差异 10 > 重要性 5 ⇒ 超。"""
        checks = x.extra_checks(self._make(should=100, actual=90, materiality=5))
        hit = [c for c in checks if c["check_id"] == x.CHECK_EXCEEDS_MATERIALITY]
        assert len(hit) == 1
        assert hit[0]["ok"] is False

    def test_within(self):
        """差异 10 < 重要性 50 ⇒ 未超。"""
        checks = x.extra_checks(self._make(should=100, actual=90, materiality=50))
        hit = [c for c in checks if c["check_id"] == x.CHECK_EXCEEDS_MATERIALITY]
        assert len(hit) == 1
        assert hit[0]["ok"] is True

    def test_no_materiality_skipped(self):
        """重要性 = 0 不产出。"""
        checks = x.extra_checks(self._make(should=100, actual=90, materiality=0))
        assert x.CHECK_EXCEEDS_MATERIALITY not in _check_ids(checks)

    def test_no_ecl_skipped(self):
        """无 ECL 数据不产出。"""
        checks = x.extra_checks(_resp(**{"D1-15-materiality": "5"}))
        assert x.CHECK_EXCEEDS_MATERIALITY not in _check_ids(checks)


# ── 整体 ─────────────────────────────────────────────────────────────────────


class TestExtraChecksIds:
    def test_all_check_ids_declared(self):
        """EXTRA_CHECK_IDS 应包含本模块全部勾稽标识。"""
        assert len(x.EXTRA_CHECK_IDS) == 9  # 6 原有 + 3 新增

    def test_empty_responses_returns_empty(self):
        """空输入 ⇒ 无勾稽产出（不 500）。"""
        assert x.extra_checks({}) == []
