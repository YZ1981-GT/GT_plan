"""D4-6 指标 / D4-7 月度 / 附注披露表试算表缓存跟随公式管理刷新（spec d3-d4-formula-hub-linkage 续）。纯函数。"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from app.services.formula_hub import d4_analysis_follow as f


def _src(tb: dict, prior: dict | None = None, report: dict | None = None) -> dict:
    return {"tb": lambda code, col: tb.get(code, {}).get(col), "prior": lambda code: (prior or {}).get(code),
            "report": report or {}}


def test_follow_keeps_manual_cells_and_follows_untouched() -> None:
    values, meta, manual = f.follow(
        {"a": 10, "b": 7, "c": None, "d": 0, "e": 5},
        {"a": 20, "b": 30, "c": 1, "d": 2, "e": 9},
        {"a": 10, "b": 8},
    )
    assert values == {"a": 20, "b": 7, "c": 1, "d": 2, "e": 5}, "a 等于上次自动值 ⇒ 跟；b 改过 ⇒ 留；c/d 空 ⇒ 跟；e 无记录且非空 ⇒ 留"
    assert meta == {"a": 20, "b": 8, "c": 1, "d": 2} and manual == ["b", "e"]


def test_indicator_inputs_use_receivable_bad_debt_report_profit_and_opening_ar() -> None:
    src = _src({"1122": {"期末余额": 600.0, "年初余额": 400.0}, "6001": {"本期发生额": 3650.0},
                "1231-02": {"期末余额": 30.0, "年初余额": 20.0}},
               report={"profit": (-100.0, None), "assets": (6000.0, 5000.0)})
    cur, pri, assets_cur, assets_pri = f.indicator_inputs(src)
    assert cur == {"1122": 600.0, "6001": 3650.0, "4103": -100.0, "1231": 30.0}
    assert pri == {"1122": 400.0, "1231": 20.0}, "上年试算表、上期净利润都没有 ⇒ 不出现（不造 0）"
    ind = f.compute_indicators(src)
    assert ind["bad-debt-ratio"] == {"current": 0.05, "prior": 0.05}
    assert ind["ar-to-assets"] == {"current": 0.1, "prior": 0.08}
    assert ind["ar-turnover-days"]["current"] == 50.0, "(400 + 600) / 2 / (3650 / 365)"
    assert ind["net-profit-margin"]["current"] == round(-100 / 3650, 6)


def test_indicator_writes_merge_by_key_and_protect_manual() -> None:
    stored = [{"key": "ar-to-assets", "name": "应收账款/总资产", "current": 0.2, "prior": 0.08, "industryAvg": 0.3,
               "analysis1": "人工分析"}]
    meta = {"ar-to-assets.current": 0.15, "ar-to-assets.prior": 0.08}
    fresh = {"ar-to-assets": {"current": 0.1, "prior": 0.07}, "bad-debt-ratio": {"current": 0.05, "prior": None}}
    writes, manual = f.indicator_writes({f.INDICATORS_ITEM: json.dumps(stored), f.INDICATORS_META: json.dumps(meta)},
                                        fresh)
    rows = {r["key"]: r for r in json.loads(writes[f.INDICATORS_ITEM])}
    assert rows["ar-to-assets"]["current"] == 0.2 and rows["ar-to-assets"]["prior"] == 0.07, "本期改过保留、上期跟随"
    assert rows["ar-to-assets"]["analysis1"] == "人工分析" and rows["ar-to-assets"]["industryAvg"] == 0.3
    assert rows["bad-debt-ratio"] == {"key": "bad-debt-ratio", "current": 0.05, "prior": None}
    assert manual == ["ar-to-assets.current"]
    again, _ = f.indicator_writes({f.INDICATORS_ITEM: writes[f.INDICATORS_ITEM],
                                   f.INDICATORS_META: writes[f.INDICATORS_META]}, fresh)
    assert again == {}, "再刷新一次不写"


def test_monthly_follows_d4_2_revenue_ledger_cost_and_prior_tb() -> None:
    d42 = [{"product": "甲", "months": [10] * 12}, {"product": "乙", "months": [1] * 12}]
    src = _src({}, prior={"6001": 100.0, "6401": None})
    remarks = {"D4-2-rows": json.dumps(d42)}
    fresh = f.monthly_fresh(remarks, [5.0] * 12, src)
    writes, manual = f.monthly_writes(remarks, fresh)
    data = json.loads(writes[f.MONTHLY_ITEM])
    assert data == {"revenue": [11.0] * 12, "cost": [5.0] * 12, "priorRevenue": 100.0, "priorCost": None}
    assert manual == []
    # 人工改了 3 月成本 ⇒ 下次刷新保留，其余跟随
    data["cost"][2] = 99
    d42[0]["months"] = [20] * 12
    remarks = {"D4-2-rows": json.dumps(d42), f.MONTHLY_ITEM: json.dumps(data), f.MONTHLY_META: writes[f.MONTHLY_META]}
    writes2, manual2 = f.monthly_writes(remarks, f.monthly_fresh(remarks, [5.0] * 12, src))
    data2 = json.loads(writes2[f.MONTHLY_ITEM])
    assert data2["revenue"] == [21.0] * 12 and data2["cost"][2] == 99 and data2["cost"][3] == 5.0
    assert manual2 == ["cost.2"]


def test_monthly_without_any_source_writes_nothing() -> None:
    assert f.monthly_fresh({}, None, None) == {}
    assert f.monthly_writes({}, {}) == ({}, [])


def test_disclosure_cache_rewrites_only_when_numbers_change() -> None:
    src = _src({"6001": {"本期发生额": 1200.0}, "6401": {"本期发生额": 900.0}}, prior={"6001": 1000.0})
    t0 = datetime(2026, 12, 11, tzinfo=timezone.utc)
    writes = f.disclosure_cache_writes({}, src, now=t0)
    assert set(writes) == set(f.DISC_CACHE_ITEMS)
    cache = json.loads(writes["D4-disc-soe-tb-balances"])
    assert cache["revenue_6001"] == 1200.0 and cache["cost_6401"] == 900.0 and cache["revenue_6051"] == 0.0
    assert cache["prior_revenue_6001"] == 1000.0 and cache["prior_cost_6401"] is None
    assert f.disclosure_cache_writes(writes, src) == {}, "数没变不写（刷新时间也不动）"
    assert f.disclosure_cache_writes({}, None) == {}


def test_indicator_rows_created_in_template_order_and_match_frontend_defaults() -> None:
    import re
    from pathlib import Path

    writes, _ = f.indicator_writes({}, {"bad-debt-ratio": {"current": 0.05, "prior": None}})
    rows = json.loads(writes[f.INDICATORS_ITEM])
    assert [r["key"] for r in rows] == list(f.INDICATOR_KEYS) and rows[7]["current"] == 0.05
    assert f.indicator_writes({}, {}) == ({}, []), "一项都算不出 ⇒ 不建空行"
    vue = (Path(__file__).resolve().parents[3] / "audit-platform/frontend/src/components/workpaper/d4/analysis/"
           "D4TabIndicator.vue").read_text("utf-8")
    block = vue[vue.index("const DEFAULT_INDICATORS"):vue.index("const indicators = ref")]
    assert tuple(re.findall(r"key: '([^']+)'", block)) == f.INDICATOR_KEYS


def test_customer_structure_fills_blank_then_follows_and_protects_manual() -> None:
    from app.services.formula_hub import d4_customer_follow as c

    blank = json.dumps({"current": {"rows": [{"rowId": "r1", "name": "", "amount": 0}], "totalAmount": 0}})
    w, manual = c.plan(blank, None, [("甲", 500.0), ("乙", 300.0)], 1000.0)
    data = json.loads(w[c.DATA_ITEM])
    assert [(r["name"], r["amount"]) for r in data["current"]["rows"]] == [("甲", 500.0), ("乙", 300.0)]
    assert data["current"]["totalAmount"] == 1000.0 and len(data["prior"]["rows"]) == c.TOP_N and manual == []
    # 人工改乙金额 + 删甲；四表变了：甲 600、丙新进、乙 350
    rows = data["current"]["rows"]
    rows[1]["amount"] = 999
    data["current"]["rows"] = rows[1:]
    w2, manual2 = c.plan(json.dumps(data), w[c.META_ITEM], [("甲", 600.0), ("乙", 350.0), ("丙", 100.0)], 1000.0)
    got = {r["name"]: r["amount"] for r in json.loads(w2[c.DATA_ITEM])["current"]["rows"]}
    assert got == {"乙": 999, "丙": 100.0}, "乙改过保留；甲被人删掉不补回；丙新增"
    assert manual2 == ["乙"]
    # 再刷新一次 ⇒ 不写
    w3, _ = c.plan(w2[c.DATA_ITEM], w2[c.META_ITEM], [("甲", 600.0), ("乙", 350.0), ("丙", 100.0)], 1000.0)
    assert w3 == {}


def test_customer_dropped_out_of_top_is_removed_only_if_untouched() -> None:
    from app.services.formula_hub import d4_customer_follow as c

    w, _ = c.plan(None, None, [("甲", 5.0), ("乙", 3.0)], None)
    w2, _ = c.plan(w[c.DATA_ITEM], w[c.META_ITEM], [("甲", 6.0)], None)
    assert [r["name"] for r in json.loads(w2[c.DATA_ITEM])["current"]["rows"]] == ["甲"]


def test_d4_28_contract_liability_prefix_is_2205() -> None:
    """D4-28 客户核查的「合同负债期末余额」按标准科目表取合同负债科目（原写成 2203 预收账款）。"""
    import json
    from pathlib import Path

    from app.services.auto_data_resolvers import _d4_revenue

    chart = json.loads((Path(__file__).resolve().parents[2] / "data" / "standard_account_chart.json")
                       .read_text("utf-8"))
    rows = chart if isinstance(chart, list) else next(v for v in chart.values() if isinstance(v, list))
    name = {str(r.get("code")): r.get("name") for r in rows if isinstance(r, dict)}
    assert name.get(_d4_revenue._CONTRACT_LIAB_PREFIX) == "合同负债"
