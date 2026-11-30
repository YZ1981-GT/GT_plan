"""附注主表推送：表名 / 行名 / 合计行定位（2026-11-30 浏览器全链路实测，单体国企项目 9 个章节附注与报表不符）。

- 规则表名是章节名、子表键是模板表名（八、27「无形资产情况」、八、40「应付职工薪酬列示」）⇒ 取本节主表
- 子表整表形态 ``{rows, columns, headers}``（八、21「以成本计量」）⇒ 按表头认列
- 账龄表「小 计」没带 is_total ⇒ 账面余额写「小计」、备抵写「减：坏账准备」、最终合计 = 账面价值（八、5）
- 应收票据底稿没打开过 ⇒ 合计行取试算表（八、4）
- 投资性房地产成本模式五段合计、公允价值模式不推（八、21）；固定资产表含「固定资产清理」行（八、22）
- 应收利息 / 应收股利是其他应收款主表的行（八、9）
"""
from __future__ import annotations

from decimal import Decimal

from app.services.formula_push import note_writer, note_total_push
from app.services.formula_push.rules import load_rules


def _rule(rule_id):
    return next(r for r in load_rules() if r.rule_id == rule_id)


def _tb(**codes):
    return {c.replace("_", "-"): {"期末余额": Decimal(str(e)), "年初余额": Decimal(str(o)), "本期发生额": Decimal("0")}
            for c, (e, o) in codes.items()}


# ── 主表定位 ──────────────────────────────────────────────────────────────


def test_main_rule_falls_back_to_first_sub_table_in_template_order():
    cols = [{"key": "label", "label": "项目", "is_label": True}, {"key": "begin", "label": "期初余额"},
            {"key": "end", "label": "期末余额"}]
    td = {
        "_source": "workpaper",
        "sub_table_data": {"短期薪酬列示": [{"label": "合计", "is_total": True}],
                           "应付职工薪酬列示": [{"label": "合计", "is_total": True, "begin": 0, "end": 0}]},
        "_sub_table_columns": {"应付职工薪酬列示": cols, "短期薪酬列示": cols},
        "_tables": [{"name": "应付职工薪酬列示"}, {"name": "短期薪酬列示"}],
    }
    table, reason = note_writer.locate_table(td, "应付职工薪酬")
    assert reason is None
    assert table.rows is td["sub_table_data"]["应付职工薪酬列示"]  # 按 _tables（模板）顺序，不按 dict 顺序
    assert note_writer.cell_key(table, "end_amount") == "end"
    # 子表规则仍只认精确表名
    assert note_writer.locate_table(td, "应付职工薪酬", exact=True)[0] is None


def test_whole_table_sub_table_is_located_by_headers():
    td = {
        "_source": "workpaper",
        "sub_table_data": {"以成本计量": {
            "headers": ["项目", "期初余额", "购置或计提", "处 置", "期末余额"],
            "rows": [{"label": "一、账面原值合计", "values": [0, None, None, 15379488.88], "is_total": True}],
        }},
        "_tables": [{"name": "以成本计量"}],
    }
    table, reason = note_writer.locate_table(td, "以成本计量")
    assert reason is None
    row = table.rows[0]
    note_writer.write_table_cell(table, row, "end_amount", 7689744.44)
    note_writer.write_table_cell(table, row, "prior_amount", 0.0)
    assert row["values"] == [0.0, None, None, 7689744.44]
    assert td["sub_table_data"]["以成本计量"]["rows"][0] is row  # 原地写进存储
    # 规则表名是章节名（不是子表键）时，整表形态的子表也能被取作本节主表
    fallback, reason = note_writer.locate_table(td, "投资性房地产")
    assert reason is None
    assert fallback.rows is td["sub_table_data"]["以成本计量"]["rows"]


# ── 账龄表：小计 / 减：坏账准备 / 账面价值合计 ─────────────────────────────


def test_aging_table_fallback_targets_subtotal_before_provision():
    rows = [{"label": "1年以内"}, {"label": "小 计"}, {"label": "减：坏账准备"},
            {"label": "合 计", "is_total": True}]
    assert note_total_push.pick_fallback_total(rows) == (1, None)


def test_contra_row_also_sets_book_value_total():
    rows = [{"label": "1年以内", "end_amount": 0}, {"label": "小 计", "end_amount": 623025343.06},
            {"label": "减：坏账准备", "end_amount": 0}, {"label": "合 计", "is_total": True, "end_amount": 623025343.06}]
    table = note_writer.NoteTable(rows=rows, value_keys=["end_amount", "prior_amount"], section_locked=False)
    recorded = []

    class Ctx:
        result = type("R", (), {"items": [], "blocked_writes": []})()

        def skip(self, *a):
            recorded.append(("skip", a))

    rule = type("Rule", (), {"rule_id": "D2.note.main", "target": type("T", (), {"fields": ("end_amount",)})()})()
    note_rows = [{"contra": True, "ending": 26901719.77, "ending_resolved": True}]
    wrote = note_total_push.push_contra_row(
        Ctx(), rule=rule, section="八、5", table_name="（1）按账龄披露应收账款", table=table, note_rows=note_rows,
        total_idx=1, paper=None, record=lambda *a: recorded.append(("rec", a[3])),
        note_addr_id=lambda s, t, label, p: f"{s}/{t}/{label}.{p}")
    assert wrote
    assert rows[2]["end_amount"] == 26901719.77
    assert rows[3]["end_amount"] == 596123623.29


def test_single_account_without_contra_still_sets_book_value_total():
    """预付款项 / 长期股权投资只有一个科目、没有备抵科目：准备行不推，合计 = 小计 − 附注现有准备（空 = 0）。"""
    rows = [{"label": "对子公司投资"}, {"label": "小  计", "is_total": True, "end_amount": 500000},
            {"label": "减：长期股权投资减值准备", "end_amount": None},
            {"label": "合  计", "is_total": True, "end_amount": None}]
    table = note_writer.NoteTable(rows=rows, value_keys=["end_amount", "prior_amount"], section_locked=False)

    class Ctx:
        result = type("R", (), {"items": [], "blocked_writes": []})()

        def skip(self, *a):
            pass

    rule = type("Rule", (), {"rule_id": "G7.note.main", "target": type("T", (), {"fields": ("end_amount",)})()})()
    wrote = note_total_push.push_contra_row(
        Ctx(), rule=rule, section="八、18", table_name="长期股权投资", table=table,
        note_rows=[{"ending": 500000.0, "ending_resolved": True}], total_idx=1, paper=None,
        record=lambda *a: None, note_addr_id=lambda s, t, label, p: f"{s}/{t}/{label}.{p}")
    assert wrote
    assert rows[2]["end_amount"] is None  # 准备行不推
    assert rows[3]["end_amount"] == 500000.0
    rows[2]["end_amount"] = 20000  # 人工填了减值准备 ⇒ 合计扣掉
    note_total_push.push_contra_row(
        Ctx(), rule=rule, section="八、18", table_name="长期股权投资", table=table,
        note_rows=[{"ending": 500000.0, "ending_resolved": True}], total_idx=1, paper=None,
        record=lambda *a: None, note_addr_id=lambda s, t, label, p: f"{s}/{t}/{label}.{p}")
    assert rows[3]["end_amount"] == 480000.0


# ── 取数行 ────────────────────────────────────────────────────────────────


def test_d1_without_workpaper_snapshot_writes_total_from_tb():
    from app.services.formula_push.bindings.tier_a import binding_for

    binding = binding_for("D1")
    binding._last_tb_data = _tb(**{"1121": (20209198.18, 131550200.96), "1231_01": (1162288.03, 3037132.25)})
    rows = binding.note_rows({}, "soe", _rule("D1.note.main"))
    assert len(rows) == 1 and rows[0]["match_total"] and rows[0]["note_label"] == "合计"
    assert (rows[0]["end_balance"], rows[0]["end_provision"], rows[0]["end_book_value"]) == (
        20209198.18, 1162288.03, 19046910.15)
    assert rows[0]["prior_book_value"] == 128513068.71


def test_d1_tb_total_row_only_used_when_note_detail_blank():
    """试算表兜底合计行只在附注明细行全空 / 全 0 时用；明细已有数 ⇒ 去掉，合计按明细重算。"""
    tb_row = {"note_label": "合计", "match_total": True, "only_when_note_blank": True, "is_total": False,
              "is_memo": False}
    keys = ["end_balance", "end_provision", "end_book_value"]

    def table(*values):
        rows = [{"label": "银行承兑汇票", **dict(zip(keys, values))}, {"label": "合计", "is_total": True}]
        return note_writer.NoteTable(rows=rows, value_keys=keys, section_locked=False)

    assert note_total_push.applicable_note_rows([tb_row], table(None, None, None)) == [tb_row]
    assert note_total_push.applicable_note_rows([tb_row], table(0, 0, 0)) == [tb_row]  # 生成链写的 0 也算空
    assert note_total_push.applicable_note_rows([tb_row], table(600000, 30000, 570000)) == []
    plain = {"note_label": "应收账款", "is_total": False, "is_memo": False}
    assert note_total_push.applicable_note_rows([plain], table(1, 2, 3)) == [plain]  # 没有兜底行 ⇒ 原样


def test_h3_cost_model_five_segments_and_fair_value_skipped():
    from app.services.formula_push.bindings.balance_adj import binding_for

    binding = binding_for("H3")
    binding._last_tb_data = _tb(**{"1521": (7689744.44, 0), "1525": (3074163.37, 0), "1526": (0, 0), "1527": (0, 0)})
    rule = _rule("H3.note.main")
    rows = binding.note_rows({}, "soe", rule)
    assert [(r["label"], r["ending"]) for r in rows] == [
        ("一、账面原值合计", 7689744.44), ("二、累计折旧和累计摊销合计", 3074163.37),
        ("三、投资性房地产账面净值合计", 4615581.07), ("四、投资性房地产减值准备累计金额合计", 0.0),
        ("五、投资性房地产账面价值合计", 4615581.07),
    ]
    assert all(r["match_total"] for r in rows)
    assert binding.note_rows({"H3-measurement-model": "fair_value"}, "soe", rule) == []


def test_h1_note_includes_fixed_asset_disposal_line():
    from app.services.formula_push.bindings.balance_adj import binding_for

    binding = binding_for("H1")
    binding._last_tb_data = _tb(**{"1601": (100, 90), "1602": (30, 20), "1603": (5, 0), "1606": (7, 0)})
    rows = binding.note_rows({}, "soe", _rule("H1.note.main"))
    assert [(r["label"], r["ending"], r["opening"], r["is_total"]) for r in rows] == [
        ("固定资产", 65.0, 70.0, False), ("固定资产清理", 7.0, 0.0, False),
        ("固定资产", 72.0, 70.0, True)]  # 合计 = 两行之和，供附注对不上行时兜底写合计


def test_interest_and_dividend_receivable_target_other_receivables_main_table():
    for rid in ("G2.note.main", "G3.note.main"):
        target = _rule(rid).target
        assert dict(target.table_by_template) == {"listed": "其他应收款", "soe": "其他应收款"}, rid
