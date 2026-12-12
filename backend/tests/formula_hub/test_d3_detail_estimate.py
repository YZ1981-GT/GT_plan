"""D3-2 款项性质预填 + 序时账先进先出预计账龄（services/formula_hub/d3_detail_estimate.py）。"""
from __future__ import annotations

import json
from datetime import date

from app.services.formula_hub import d3_detail_estimate as E

SEGS = [E.Segment("within1", 0, 365), E.Segment("y1to2", 366, 730), E.Segment("y2to3", 731, 1095),
        E.Segment("over3", 1096, None)]
BASE, START = date(2025, 12, 31), date(2025, 1, 1)


def _row(name, *, prior=0.0, debit=0.0, credit=0.0, reclass=0.0, aje=0.0, nature="", aging=None, prior_aging=None):
    return {"rowId": f"r-{name}", "customerName": name, "nature": nature, "priorUnadjusted": prior,
            "debit": debit, "credit": credit, "entityReclass": reclass, "endAje": aje,
            "agingPrior": prior_aging or {s.key: 0 for s in SEGS}, "agingAudited": aging or {s.key: 0 for s in SEGS}}


def test_nature_keywords_and_default():
    assert E.classify_nature("某公司", ["预收设备转让款"]) == "预收销售固定资产款"
    assert E.classify_nature("某土地储备中心") == "其他"
    assert E.classify_nature("甲公司", ["土地使用权转让定金"]) == "预收销售土地使用权款"
    assert E.classify_nature("乙公司", ["合同解除退款"]) == "合同不成立时已收取的对价"
    assert E.classify_nature("丙医院", ["预收货款"]) == "其他"


def test_fifo_debits_consume_oldest_layer_then_reverse():
    moves = [E.Movement(date(2025, 6, 1), debit=120, credit=0), E.Movement(date(2025, 11, 1), debit=0, credit=50)]
    assert E.fifo_layers([(400, 100.0)], moves, BASE) == [(60, 30.0)]
    assert E.fifo_layers([(400, 100.0)], [E.Movement(date(2025, 3, 1), 0, 40)], BASE) == [(400, 100.0), (305, 40.0)]


def test_estimate_fills_blanks_only_and_buckets_sum_to_audited():
    rows = [
        _row("甲", prior=100, credit=40, debit=30),            # 期初层 100 被借方冲 30 → 70（1~2 年）+ 本年贷方 40
        _row("乙", prior=50, reclass=10, nature="其他"),         # 无序时账：期初层顺延，按期末审定 60 缩放
        _row("丙", prior=10, aging={"within1": 5, "y1to2": 5, "y2to3": 0, "over3": 0}),  # 已填账龄不动
        _row("丁"),                                              # 0 余额
    ]
    ledger = {"甲": [E.Movement(date(2025, 4, 1), 0, 40, "预收货款"), E.Movement(date(2025, 5, 1), 30, 0)]}
    out, report = E.estimate(rows, ledger, SEGS, BASE, START)
    a, b, c, d = out
    assert a["nature"] == "其他" and b["nature"] == "其他"
    assert a["agingPrior"] == {"within1": 100.0, "y1to2": 0.0, "y2to3": 0.0, "over3": 0.0}
    assert a["agingAudited"] == {"within1": 40.0, "y1to2": 70.0, "y2to3": 0.0, "over3": 0.0}
    assert sum(b["agingAudited"].values()) == 60.0 and b["agingAudited"]["y1to2"] == 60.0
    assert c["agingAudited"] == rows[2]["agingAudited"]
    assert d["agingAudited"] == {s.key: 0.0 for s in SEGS}
    assert report["rows"]["r-甲"] == {"nature": "default_other", "agingPrior": "assumed_first_segment",
                                      "agingAudited": "ledger_fifo"}
    assert report["rows"]["r-乙"]["agingAudited"] == "opening_only"
    assert "nature" not in report["rows"]["r-乙"] and report["kept_aging"] == 1
    for row in out:
        assert round(sum(row["agingAudited"].values()), 2) == round(E.row_totals(row)[1], 2)


def test_scaled_allocation_keeps_cents_exact_and_opposite_sign_goes_to_first_segment():
    aging, how = E.allocate([(400, 33.33), (10, 66.67)], 100.01, SEGS)
    assert how == "ledger_fifo_scaled" and round(sum(aging.values()), 2) == 100.01
    # 三段各 1/3：逐段四舍五入后只有 0.99，尾差 0.01 必须补到金额最大的段
    aging, how = E.allocate([(400, 1.0), (10, 1.0), (800, 1.0)], 1.0, SEGS)
    assert round(sum(aging.values()), 2) == 1.0
    assert sorted(aging.values()) == [0.0, 0.33, 0.33, 0.34]
    aging, how = E.allocate([(400, 50.0)], -20.0, SEGS)
    assert how == "first_segment" and aging["within1"] == -20.0


def test_meta_lists_assumptions_and_rows():
    _out, report = E.estimate([_row("甲", prior=10)], {}, SEGS, BASE, START)
    meta = json.loads(E.meta_json(report, BASE))
    assert meta["base_date"] == "2025-12-31" and "r-甲" in meta["rows"] and len(meta["assumptions"]) == 3
