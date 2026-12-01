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


def test_retained_earnings_rollforward_rows():
    """未分配利润附注是余额变动表：期末行 本期 = 期末余额、上期 = 年初余额；期初行只有本期 = 年初余额（八、63）。"""
    from app.services.formula_push.bindings.note_direct import note_direct_for

    binding = note_direct_for("M6")
    binding._last_tb_data = _tb(**{"4104": (212442513.14, 221612077.42)})
    for template_type, (closing, opening) in (("soe", ("本期期末余额", "上年年末余额")),
                                              ("listed", ("期末未分配利润", "调整前上期末未分配利润"))):
        rows = binding.note_rows({}, template_type, _rule("M6.note.main"))
        got = [(r["note_label"], r["ending"], r["ending_resolved"], r["opening"], r["opening_resolved"]) for r in rows]
        assert got == [(closing, 212442513.14, True, 221612077.42, True),
                       (opening, 221612077.42, True, 0.0, False)], template_type
    # 其他单科目权益类照旧一行（科目名）
    other = note_direct_for("M5")
    other._last_tb_data = _tb(**{code: (1, 2) for code in other.account_prefixes})
    # M5 盈余公积是多列变动表：只写「合计」行
    assert [r["note_label"] for r in other.note_rows({}, "soe", _rule("M5.note.main"))] == ["合计"]


def test_group_total_label_picks_subtotal_inside_the_group():
    """「分组标题›小计」取该分组标题之后第一个小计（递延所得税表资产段 / 负债段各有一个「小计」）。"""
    rows = [{"label": "一、递延所得税资产"}, {"label": "资产减值准备"}, {"label": "小计", "row_type": "subtotal"},
            {"label": "二、递延所得税负债"}, {"label": "其他"}, {"label": "小计", "is_total": True}]
    assert note_total_push.find_total_by_label(rows, "一、递延所得税资产›小计") == 2
    assert note_total_push.find_total_by_label(rows, "二、递延所得税负债›小计") == 5
    assert note_total_push.find_total_by_label(rows, "递延所得税资产：›小计") is None  # 分组标题不存在 ⇒ 不写
    listed = [{"label": "递延所得税资产："}, {"label": "小计", "is_total": True}]
    assert note_total_push.find_total_by_label(listed, "递延所得税资产：›小计") == 1


def test_deferred_tax_asset_targets_unoffset_table_asset_subtotal():
    """N1 写「未经抵销」表资产段小计的递延所得税资产列（八、31 原来恒「不是递延所得税资产章节」跳过）。"""
    from app.services.formula_push import engine as engine_mod
    from app.services.formula_push.bindings.note_direct import note_direct_for

    rule = _rule("N1.note.main")
    assert rule.target.fields == ("end_tax", "prior_tax")
    for template_type in ("soe", "listed"):
        table_name = rule.target.resolve_table(template_type)
        assert table_name == "未经抵销的递延所得税资产和递延所得税负债"
        assert "递延所得税负债" in engine_mod._expected_section_title(rule, template_type, table_name)
    binding = note_direct_for("N1")
    binding._last_tb_data = _tb(**{"1811": (8048699.80, 7000000)})
    rows = binding.note_rows({}, "soe", rule)
    assert [(r["note_label"], r["end_tax"], r["prior_tax"], r["match_total"]) for r in rows] == [
        ("一、递延所得税资产›小计", 8048699.80, 7000000.0, True)]
    assert binding.note_rows({}, "listed", rule)[0]["note_label"] == "递延所得税资产：›小计"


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


def test_interest_and_dividend_payable_target_other_payables_main_table():
    """应付利息 / 应付股利是 八、42 / 五、42「其他应付款」主表的行：按主表名声明后章节标题校验用种子标题「其他应付款」。

    原来按「应付利息」校验 ⇒ 恒「八、42 是其他应付款章节，不是应付利息」跳过，主表应付利息行恒 0、合计少 2231
    （2026-11-30 浏览器实测 八、42 合计 127,262,832.88，报表其他应付款 128,998,570.55）。
    """
    from app.services.formula_push import engine as engine_mod

    for rid in ("L2.note.main", "M1.note.main"):
        rule = _rule(rid)
        assert dict(rule.target.table_by_template) == {"listed": "其他应付款", "soe": "其他应付款"}, rid
        for template_type in ("soe", "listed"):
            table_name = rule.target.resolve_table(template_type)
            assert engine_mod._expected_section_title(rule, template_type, table_name) == "其他应付款", (
                rid, template_type)
