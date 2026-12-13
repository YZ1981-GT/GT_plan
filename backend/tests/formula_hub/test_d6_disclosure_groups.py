"""D6 披露「按组合明细」期末段推送（spec d6-disclosure-groups-push）。

口径：来源 D6-8-groups → 披露键 D6-note-listed-section4-groups；期末段（余额 / 计提 / 损失率分数）推送拥有，
上年段手录不碰；三态比较的是期末段投影。
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.services.formula_hub import d6_disclosure_extract as x
from app.services.formula_push.bindings.tier_a import binding_for
from app.services.formula_push.policy import decide
from app.services.formula_push.rules import load_rules

DISC = x.DISC_KEY


def _d68(*groups):
    """D6-8-groups 条目：groups = [(组合名, [(账龄段, 审定余额, 计提, 损失率分数, archived?)...])]"""
    return {x.GROUPS_KEY: json.dumps([
        {"groupId": f"g{i}", "groupName": name, "rows": [
            {"rowId": f"r{i}{j}", "segmentKey": f"s{j}", "agingBand": band, "auditedBalance": bal,
             "expectedProvision": prov, "lossRate": rate, "bookBalance": 0, **({"archived": True} if arch else {})}
            for j, (band, bal, prov, rate, *rest) in enumerate(rows)
            for arch in [rest[0] if rest else False]]}
        for i, (name, rows) in enumerate(groups)])}


BASE = _d68(("工程施工", [("1年以内", 1000, 50, 0.05), ("1至2年", 400, 40, 0.1)]),
            ("质量保证金", [("1年以内", 200, 4, 0.02)]))


class TestExtract:
    def test_end_rows_and_units(self):
        groups, reason = x.build_groups_end(BASE)
        assert reason is None
        assert groups[0] == {"groupName": "工程施工", "rows": [
            {"label": "1年以内", "balance": 1000.0, "provision": 50.0, "lossRate": 0.05},
            {"label": "1至2年", "balance": 400.0, "provision": 40.0, "lossRate": 0.1}]}
        assert [g["groupName"] for g in groups] == ["工程施工", "质量保证金"]

    def test_archived_and_empty_group_skipped(self):
        entries = _d68(("甲", [("1年以内", 10, 1, 0.1), ("历史段", 99, 9, 0.1, True)]), ("乙", [("1年以内", 0, 0, 0)]))
        groups, _ = x.build_groups_end(entries)
        assert [g["groupName"] for g in groups] == ["甲"]
        assert [r["label"] for r in groups[0]["rows"]] == ["1年以内"]  # 归档行不出

    @pytest.mark.parametrize("entries", [{}, {x.GROUPS_KEY: ""}, {x.GROUPS_KEY: "[]"}, {x.GROUPS_KEY: "not json"},
                                         _d68(("甲", [("1年以内", 0, 0, 0)]))])
    def test_no_source_returns_reason_not_empty_value(self, entries):
        value, reason = x.disclosure_value(entries)
        assert value is None and "D6-8" in reason

    def test_blank_group_name_falls_back_to_index(self):
        groups, _ = x.build_groups_end(_d68(("", [("1年以内", 10, 1, 0.1)])))
        assert groups[0]["groupName"] == "组合1"

    def test_value_is_canonical_regardless_of_key_order(self):
        a = x.disclosure_value(BASE)[0]
        reordered = {x.GROUPS_KEY: json.dumps([
            {"rows": [{k: v for k, v in reversed(list(r.items()))} for r in g["rows"]], **{k: v for k, v in g.items() if k != "rows"}}
            for g in json.loads(BASE[x.GROUPS_KEY])])}
        assert x.disclosure_value(reordered)[0] == a


class TestMerge:
    def _pushed(self):
        return x.build_groups_end(BASE)[0]

    def test_keeps_prior_columns_and_row_ids_and_manual_rows(self):
        old = json.dumps([
            {"groupName": "工程施工", "rows": [
                {"rowId": "keep-1", "label": "1年以内", "balance": 1, "provision": 1, "lossRate": 0.5,
                 "priorBalance": 900, "priorProvision": 45, "priorLossRate": 5},
                {"rowId": "manual", "label": "手工段", "balance": 7, "provision": 0, "lossRate": 0,
                 "priorBalance": 0, "priorProvision": 0, "priorLossRate": 0}]},
            {"groupName": "手工组合", "rows": [{"rowId": "m2", "label": "x", "balance": 3}]}])
        merged = json.loads(x.merge_into(old, self._pushed()))
        eng = next(g for g in merged if g["groupName"] == "工程施工")
        row = next(r for r in eng["rows"] if r["label"] == "1年以内")
        assert (row["rowId"], row["priorBalance"], row["priorLossRate"]) == ("keep-1", 900, 5)  # 上年列与 rowId 保留
        assert (row["balance"], row["provision"], row["lossRate"]) == (1000, 50, 0.05)           # 期末段更新
        assert any(r["label"] == "手工段" for r in eng["rows"])                                    # 手工行不动
        assert any(g["groupName"] == "手工组合" for g in merged)                                   # 手工组合不动
        assert any(r["label"] == "1至2年" for r in eng["rows"])                                    # 新行追加
        assert any(g["groupName"] == "质量保证金" for g in merged)

    def test_new_row_ids_are_deterministic(self):
        a = json.loads(x.merge_into(None, self._pushed()))
        b = json.loads(x.merge_into(None, self._pushed()))
        assert a == b
        assert all(r["rowId"].startswith("d6g-") for g in a for r in g["rows"])

    def test_merge_is_idempotent(self):
        once = x.merge_into(None, self._pushed())
        assert x.same_after_merge(once, x.merge_into(once, self._pushed()))


class TestProjectionDecision:
    def _target(self, entries, template="listed"):
        rule = next(r for r in load_rules() if r.rule_id == "D6.disc.listed.groups")
        return rule, x.groups_target(rule, entries, template, "D6/D6-note/x")

    def test_first_push_writes_into_empty_item(self):
        _rule, (targets, skips) = self._target({**BASE})
        assert not skips and targets[0].current_value is None
        d = decide("editable", formula_value=targets[0].formula_value, current_value=None)
        assert d.action == "write"

    def test_prior_only_rows_count_as_blank_end_segment(self):
        """只录了上年段（期末三列全 0，如「按账龄段生成」后补上年数）⇒ 首次推送直接写，不卡待确认。"""
        entries = {**BASE, DISC: json.dumps([{"groupName": "工程施工", "rows": [
            {"rowId": "a", "label": "1年以内", "balance": 0, "provision": 0, "lossRate": 0,
             "priorBalance": 900, "priorProvision": 45, "priorLossRate": 5}]}])}
        _rule, (targets, _s) = self._target(entries)
        assert targets[0].current_value is None
        assert decide("editable", formula_value=targets[0].formula_value,
                      current_value=targets[0].current_value).action == "write"

    def test_editing_prior_columns_does_not_block_next_push(self):
        entries = {**BASE}
        value = x.disclosure_value(entries)[0]
        entries[DISC] = x.merge_into(None, json.loads(value))
        # 用户只改了上年列
        rows = json.loads(entries[DISC])
        rows[0]["rows"][0]["priorBalance"] = 123456
        entries[DISC] = json.dumps(rows)
        # 来源期末余额变了
        changed = json.loads(entries[x.GROUPS_KEY])
        changed[0]["rows"][0]["auditedBalance"] = 2000
        entries[x.GROUPS_KEY] = json.dumps(changed)
        _rule, (targets, _s) = self._target(entries)
        d = decide("editable", formula_value=targets[0].formula_value, current_value=targets[0].current_value,
                   last_pushed_value=value)
        assert d.action == "write", "只改上年列不得被判成人工改动"

    def test_editing_end_columns_is_kept_as_manual(self):
        entries = {**BASE}
        value = x.disclosure_value(entries)[0]
        merged = json.loads(x.merge_into(None, json.loads(value)))
        merged[0]["rows"][0]["balance"] = 5  # 用户改了期末余额
        entries[DISC] = json.dumps(merged)
        _rule, (targets, _s) = self._target(entries)
        d = decide("editable", formula_value=targets[0].formula_value, current_value=targets[0].current_value,
                   last_pushed_value=value)
        assert d.action == "keep_manual"

    def test_unchanged_when_projection_equal(self):
        entries = {**BASE}
        value = x.disclosure_value(entries)[0]
        entries[DISC] = x.merge_into(None, json.loads(value))
        _rule, (targets, _s) = self._target(entries)
        d = decide("editable", formula_value=targets[0].formula_value, current_value=targets[0].current_value)
        assert d.action == "unchanged"

    def test_manual_group_and_row_do_not_affect_comparison(self):
        entries = {**BASE}
        value = x.disclosure_value(entries)[0]
        merged = json.loads(x.merge_into(None, json.loads(value)))
        merged.append({"groupName": "手工组合", "rows": [{"rowId": "m", "label": "x", "balance": 99,
                                                          "provision": 9, "lossRate": 0.3}]})
        merged[0]["rows"].append({"rowId": "m2", "label": "手工段", "balance": 5, "provision": 0, "lossRate": 0})
        entries[DISC] = json.dumps(merged)
        _rule, (targets, _s) = self._target(entries)
        d = decide("editable", formula_value=targets[0].formula_value, current_value=targets[0].current_value)
        assert d.action == "unchanged", "手工新增的组合 / 行不在推送键集内，不得被当成期末段被改"

    @pytest.mark.parametrize("template,needle", [("soe", "国企模板"), (None, "未设置附注模板类型")])
    def test_non_listed_templates_skip(self, template, needle):
        _rule, (targets, skips) = self._target({**BASE}, template)
        assert not targets and needle in skips[0].reason

    def test_no_source_skips_with_reason(self):
        _rule, (targets, skips) = self._target({})
        assert not targets and "D6-8" in skips[0].reason and "手工填写" in skips[0].reason


class TestWiring:
    def test_rule_registered_exactly_once_and_editable_source(self):
        rules = [r for r in load_rules() if r.rule_id.startswith("D6.disc.")]
        assert [r.rule_id for r in rules] == ["D6.disc.listed.groups"]
        r = rules[0]
        assert r.policy == "editable" and r.stage == "source" and r.target.item_id == DISC
        assert r.source.name == "d6_disclosure"

    def test_binding_dispatches_and_apply_merges(self):
        binding = binding_for("D6")
        assert "d6_disclosure" in binding.derivations
        rule = next(r for r in load_rules() if r.rule_id == "D6.disc.listed.groups")
        sources = SimpleNamespace(template_type="listed")
        targets, skips = binding.workpaper_targets(rule, {**BASE}, sources)
        assert targets and not skips
        entries = {**BASE, DISC: json.dumps([{"groupName": "工程施工", "rows": [
            {"rowId": "k", "label": "1年以内", "balance": 0, "provision": 0, "lossRate": 0,
             "priorBalance": 9, "priorProvision": 1, "priorLossRate": 2}]}])}
        assert binding.apply(entries, targets[0], targets[0].formula_value) is True
        row = next(r for g in json.loads(entries[DISC]) if g["groupName"] == "工程施工"
                   for r in g["rows"] if r["label"] == "1年以内")
        assert (row["rowId"], row["priorBalance"], row["balance"]) == ("k", 9, 1000)
        assert binding.apply(entries, targets[0], targets[0].formula_value) is False  # 再推不改动
