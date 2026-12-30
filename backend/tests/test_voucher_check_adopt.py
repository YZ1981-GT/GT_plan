"""采纳核对建议（spec voucher-evidence-recognition-ai 任务 6，R3.4–R3.6）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.services.voucher_check_adopt import adopt_payload
from app.services.voucher_check_criteria import (
    adopt_suggestions,
    adopted_without_opening,
    count_adopted_without_opening,
    mark_attachment_opened,
)
from app.services.voucher_identity import VoucherKey, line_fingerprint
from app.services.voucher_sampling_ledger import Place, assemble, collect_places
from app.services.voucher_sampling_ledger_rows import row_facts

AT = "2026-01-01T00:00:00+00:00"
ADOPT = "2026-02-01T08:00:00+00:00"
YES_BASIS = {
    "has_attachment": True,
    "recognized": {"voucherDate": "2025-06-01", "amounts": ["100.00"]},
    "compare_complete": True,
}


def _suggestion(verdict: str, why: str = "有审批人") -> dict:
    return {"v": verdict, "why": why, "at": AT}


def _row(ai: dict) -> dict:
    return {
        "approvalOk": "",
        "checks": [False, False, False, False, False],
        "checkItems": [False, False, False, False, False],
        "checksObj": {"check1": False, "check2": False},
        "conclusion": "待核实",
        "_gt": {"vk": "vk", "ai": ai},
    }


def test_check_columns_stay_until_someone_adopts() -> None:
    row = _row({
        "approvalOk": _suggestion("yes"),
        "checks.0": _suggestion("yes", "齐全"),
        "checkItems.1": _suggestion("no", "金额不符"),
    })
    before = json.dumps({
        "approvalOk": row["approvalOk"], "checks": row["checks"], "checkItems": row["checkItems"],
        "conclusion": row["conclusion"],
    }, ensure_ascii=False)
    assert "ai_adopt" not in row["_gt"]
    mark_attachment_opened(row)
    assert json.dumps({
        "approvalOk": row["approvalOk"], "checks": row["checks"], "checkItems": row["checkItems"],
        "conclusion": row["conclusion"],
    }, ensure_ascii=False) == before
    assert row["_gt"]["ai_adopt"]["approvalOk"] == {"opened": True}
    assert "by" not in row["_gt"]["ai_adopt"]["approvalOk"]


def test_single_adopt_writes_suggestion_and_records_who() -> None:
    # g4 三个核对列都是勾选框，取值已登记；d3 的 checkItems 是布尔数组
    row = {
        "checkOriginalComplete": False, "checkAuthorized": False, "checkAccountingCorrect": False,
        "conclusion": "待核实",
        "_gt": {"vk": "vk", "ai": {
            "checkOriginalComplete": _suggestion("yes", "齐全"),
            "checkAuthorized": _suggestion("no", "没有审批"),
            "checkAccountingCorrect": _suggestion("unknown", "缺金额"),
        }},
    }
    mark_attachment_opened(row)
    outcome = adopt_suggestions(
        row, ["checkOriginalComplete", "checkAuthorized", "checkAccountingCorrect"],
        by="张三", at=ADOPT, mode="one", row_style="g4",
    )
    assert outcome["adopted"] == ["checkOriginalComplete", "checkAuthorized"]
    assert outcome["written"] == {"checkOriginalComplete": True, "checkAuthorized": False}
    assert row["checkOriginalComplete"] is True
    assert row["checkAuthorized"] is False
    assert row["checkAccountingCorrect"] is False  # 勾选框没有「无法判断」这一档，不写
    assert row["conclusion"] == "待核实"
    assert row["_gt"]["ai_adopt"]["checkOriginalComplete"] == {"by": "张三", "at": ADOPT, "opened": True}
    assert "checkAccountingCorrect" not in row["_gt"]["ai_adopt"] or "by" not in row["_gt"]["ai_adopt"]["checkAccountingCorrect"]
    assert not adopted_without_opening(row)

    d3 = {"checkItems": [False] * 5, "_gt": {"ai": {"checkItems.1": _suggestion("yes", "一致")}}}
    out = adopt_suggestions(d3, ["checkItems.1"], by="张三", at=ADOPT, mode="one", row_style="d3")
    assert out["adopted"] == ["checkItems.1"]
    assert d3["checkItems"] == [False, True, False, False, False]
    assert "checkItems.1" not in d3


def test_batch_skips_no_unknown_and_incomplete_basis() -> None:
    cases = [
        ("no", "没有回单", {**YES_BASIS}, "建议为否"),
        ("unknown", "缺少日期", {**YES_BASIS}, "无法判断"),
        ("yes", "有审批人", {**YES_BASIS, "has_attachment": False}, "没有附件"),
        ("yes", "有审批人", {**YES_BASIS, "recognized": {}}, "没有识别字段"),
        ("yes", "只看了一半", {**YES_BASIS, "compare_complete": False}, "比对不齐全"),
        ("yes", "无法判断金额", YES_BASIS, "比对不齐全"),
    ]
    for verdict, why, basis, reason in cases:
        row = _row({"approvalOk": _suggestion(verdict, why)})
        before = json.dumps({"approvalOk": row["approvalOk"], "checks": row["checks"], "conclusion": row["conclusion"]})
        outcome = adopt_suggestions(
            row, ["approvalOk"], by="张三", at=ADOPT, mode="batch", basis=basis, row_style="f1_debit",
        )
        assert json.dumps({"approvalOk": row["approvalOk"], "checks": row["checks"], "conclusion": row["conclusion"]}) == before
        assert outcome["adopted"] == []
        assert any(reason in item["reason"] for item in outcome["skipped"])
        assert "approvalOk" not in row["_gt"].get("ai_adopt", {})

    good = _row({"approvalOk": _suggestion("yes"), "checks.0": _suggestion("no", "没有回单")})
    outcome = adopt_suggestions(
        good, ["approvalOk", "checks.0"], by="张三", at=ADOPT, mode="batch", basis=YES_BASIS, row_style="f1_debit",
    )
    assert outcome["adopted"] == ["approvalOk"]
    assert good["approvalOk"] == "Y"  # F1 下拉是 Y / N
    assert good["checks"][0] is False
    assert good["conclusion"] == "待核实"
    assert good["_gt"]["ai_adopt"]["approvalOk"] == {"by": "张三", "at": ADOPT, "opened": False}
    assert "checks.0" not in good["_gt"]["ai_adopt"]


def test_count_adopted_without_opening_is_per_row() -> None:
    plain = {"_gt": {"ai_adopt": {"approvalOk": {"by": "张三", "at": ADOPT, "opened": False}}}}
    opened = {"_gt": {"ai_adopt": {"approvalOk": {"by": "李四", "at": ADOPT, "opened": True}}}}
    untouched = {"_gt": {"ai": {"approvalOk": _suggestion("yes")}}}
    two_keys = {"_gt": {"ai_adopt": {
        "checks.0": {"by": "张三", "at": ADOPT, "opened": False},
        "checks.1": {"by": "张三", "at": ADOPT, "opened": False},
    }}}
    assert count_adopted_without_opening([plain, opened, untouched, two_keys, "不是行"]) == 2


def _vk(no: str) -> VoucherKey:
    return VoucherKey.of(year=2025, company_code="C1", voucher_date="2025-03-05", voucher_type="记", voucher_no=no)


def test_payload_batch_and_ledger_summary() -> None:
    vk = _vk("0001")
    fp = line_fingerprint(vk, "6601", "D", "100.00", 0)
    body = {
        "rowId": "r-0001", "voucherDate": "2025-03-05", "voucherNo": "0001", "debitAmount": 100,
        "approvalOk": "", "checks": [False, False], "conclusion": "",
        "_gt": {
            "vk": vk.to_str(), "lfp": fp, "src": ["engine"],
            "ai": {
                "approvalOk": _suggestion("yes"),
                "checks.0": _suggestion("no", "没有回单"),
                "checks.1": _suggestion("unknown", "缺少日期"),
            },
        },
    }
    facts = row_facts("occurrenceRows", 0, body)
    assert facts is not None
    # 行样式按 item_id 认（F1 借方表）；approvalOk 在 F1 下拉里是 Y / N
    place = Place("w", "F1", "应付账款", "F1-vc-current-rows", "F1-vc-current-rows", "凭证检查", facts, key=vk.to_str())
    stored = json.dumps({"occurrenceRows": [body]}, ensure_ascii=False)
    text, results = adopt_payload(
        stored, [place], indexed=False, mode="batch", by="张三", at=ADOPT,
        basis_for=lambda _place, _row: YES_BASIS, keys_for=lambda _place: None,
    )
    assert text is not None
    saved = json.loads(text)["occurrenceRows"][0]
    assert saved["approvalOk"] == "Y"
    assert saved["checks"] == [False, False]
    assert saved["conclusion"] == ""
    assert "checks.0" not in saved
    assert saved["_gt"]["ai_adopt"]["approvalOk"]["by"] == "张三"
    assert {item["key"] for item in results[0]["skipped"]} == {"checks.0", "checks.1"}

    opened = json.loads(json.dumps(saved))
    opened["_gt"]["ai_adopt"]["approvalOk"]["opened"] = False
    target = SimpleNamespace(
        wp_code="K1", item_id="K1-12-voucher-check", shape="occurrence", sheet_name="凭证检查",
        mirror_conclusion=False, index_prefix="",
    )
    places, skipped = collect_places(
        [target],
        {"K1": {"wp_id": "w", "wp_name": "销售费用"}},
        [{"wp_id": "w", "item_id": "K1-12-voucher-check", "conclusion": None,
          "remark": json.dumps({"occurrenceRows": [opened]}, ensure_ascii=False)}],
    )
    assert len(places) == 1 and places[0].adopted_unopened is True
    summary = assemble(places, {}, {}, skipped=skipped)["summary"]
    assert summary["adopted_without_open"] == 1
    assert summary["adopted_without_open_text"] == "没打开过附件就采纳 1 笔"


async def test_adopt_ledger_with_real_places_and_fingerprint_only(monkeypatch) -> None:
    """2026-12-29 浏览器实测抓到：Place 不可哈希，adopt_ledger 把它放进集合，500。
    底稿页只给分录指纹，也要能找到行并写回核对列。"""
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from app.services import voucher_check_adopt as mod
    from app.services import voucher_sampling_ledger as ledger_mod
    from app.services import voucher_sampling_ledger_evidence as ev_mod

    vk = _vk("0068")
    fp = line_fingerprint(vk, "1121", "D", "500000.00", 0)
    wp_id = str(uuid4())
    body = {
        "rowId": "r-68", "voucherDate": "2025-03-05", "voucherNo": "0068", "debitAmount": 500000,
        "appropriatenessCheck": "",
        "_gt": {"vk": vk.to_str(), "lfp": fp, "src": ["engine"],
                "ai": {"appropriatenessCheck": _suggestion("yes", "单据日期与记账日期同在 2025-03")}},
    }
    facts = row_facts("occurrenceRows", 0, body)
    place = Place(wp_id, "D1", "应收票据", "D1-sampling-vouching-rows", "D1-sampling-vouching-rows",
                  "应收票据检查表D1-13", facts, key=vk.to_str())
    with __import__("pytest").raises(TypeError):
        hash(place)  # 这条前提不成立时测试就没意义了

    stored = {"text": json.dumps({"occurrenceRows": [body]}, ensure_ascii=False)}
    written: list[str] = []

    async def collect(db, project_id, user, batch_ids=None):
        return SimpleNamespace(places=[place], visible={wp_id})

    async def writable(db, user, wp_ids):
        return list(wp_ids), []

    async def stored_text(db, wp, entry, *, mirror):
        return stored["text"]

    async def write_back(db, project_id, user, wp, entry, text, *, mirror):
        written.append(text)
        return {"wp_id": wp, "item_id": entry, "previous": "v1", "version": "v2"}

    async def evidence(db, project_id, keys, visible):
        return {vk.to_str(): [{"id": "a1", "recognized": {"voucherDate": "2025-03-05", "amounts": ["500000.00"]}}]}

    monkeypatch.setattr(ledger_mod, "collect", collect)
    monkeypatch.setattr(ledger_mod, "voucher_evidence", evidence)
    monkeypatch.setattr(ev_mod, "_writable", writable)
    monkeypatch.setattr(mod, "_stored_text", stored_text)
    monkeypatch.setattr(mod, "_write_back", write_back)
    db = SimpleNamespace(commit=AsyncMock())
    user = SimpleNamespace(id=uuid4(), full_name="张三", username="zs")

    result = await mod.adopt_ledger(
        db, uuid4(), user, mode="one",
        targets=[{"wp_id": wp_id, "entry_id": "", "line_fp": fp, "row_id": "", "keys": ["appropriatenessCheck"]}],
    )
    assert result["adopted"] == 1, result
    assert result["by"] == "张三"
    # 写的是 D1 下拉选项「恰当」，页面照 written 更新本地行
    assert result["written"] == {"appropriatenessCheck": "恰当"}
    saved = json.loads(written[-1])["occurrenceRows"][0]
    assert saved["appropriatenessCheck"] == "恰当"
    assert saved["_gt"]["ai_adopt"]["appropriatenessCheck"]["by"] == "张三"
    # 写前 / 写后版本带回页面：开着的底稿页据此前移保存基线（陕西华氏实测：不带回则下一次保存 409）
    assert result["versions"] == [{"wp_id": wp_id, "item_id": "D1-sampling-vouching-rows", "previous": "v1", "version": "v2"}]

    # 指纹对不上：不写，回报原因
    written.clear()
    miss = await mod.adopt_ledger(
        db, uuid4(), user, mode="one",
        targets=[{"wp_id": wp_id, "entry_id": "", "line_fp": "别的分录", "row_id": "", "keys": ["appropriatenessCheck"]}],
    )
    assert miss["adopted"] == 0 and written == []
    assert any("已变化或不存在" in item["reason"] for item in miss["skipped"])


# ─── 采纳写入值必须是页面选项（2026-12-29 浏览器第二轮：D1 被写成英文 yes）──────────

import re
from pathlib import Path

import pytest

from app.services.voucher_check_criteria import (
    NotAdoptable,
    cell_for_verdict,
    column_values,
    load_criteria_map,
    style_fields,
)

_FRONT = Path(__file__).resolve().parents[2] / "audit-platform" / "frontend" / "src" / "components" / "workpaper"


def _const_options(rel: str, name: str) -> set[str]:
    """读前端 `export const NAME = ['a', 'b'] as const` 或 [{ value: 'a' }] 的选项原文。"""
    src = (_FRONT / rel).read_text(encoding="utf-8")
    m = re.search(rf"export const {name}\s*=\s*\[(.*?)\]", src, re.S)
    assert m, f"{rel} 里没有 {name}"
    body = m.group(1)
    values = re.findall(r"value:\s*'([^']*)'", body) or re.findall(r"'([^']*)'", body)
    return {v for v in values if v}


@pytest.mark.parametrize(("style", "path", "rel", "const"), [
    ("d1", "accuracyCheck", "composables/d1InspectionFormulas.ts", "ACCURACY_OPTIONS"),
    ("d1", "appropriatenessCheck", "composables/d1InspectionFormulas.ts", "APPROPRIATENESS_OPTIONS"),
    ("f1_debit", "approvalOk", "composables/useF1ComprehensiveCheck.ts", "F1_YES_NO_OPTIONS"),
    ("i2_targeted", "check1", "composables/i2TargetedCheckModel.ts", "I2_12_CHECK_OPTIONS"),
])
def test_registered_text_values_are_page_options(style, path, rel, const) -> None:
    options = _const_options(rel, const)
    choice = column_values(style, path)
    assert choice, f"{style}.{path} 没登记取值"
    for verdict, value in choice.items():
        assert value in options, f"{style}.{path} 的「{verdict}」写 {value!r}，不在页面选项 {sorted(options)}"


def test_d1_exception_values_match_page_judgement() -> None:
    """D1 例外只认「不恰当」「金额不一致」。否必须写成这两个值，否则例外汇总漏算。"""
    assert cell_for_verdict("no", "d1", "appropriatenessCheck") == "不恰当"
    assert cell_for_verdict("no", "d1", "accuracyCheck") == "金额不一致"
    assert cell_for_verdict("yes", "d1", "appropriatenessCheck") == "恰当"
    with pytest.raises(NotAdoptable):  # 写「不适用」会改变已核查笔数口径，不写
        cell_for_verdict("unknown", "d1", "appropriatenessCheck")


def test_literal_values_appear_in_their_pages() -> None:
    d6 = (_FRONT / "d6" / "D6TabVoucherCheck.vue").read_text(encoding="utf-8")
    assert "row.check1 === '✓'" in d6
    assert cell_for_verdict("yes", "d6", "check1") == "✓"
    with pytest.raises(NotAdoptable):  # 页面只有勾 / 不勾，没有「否」值
        cell_for_verdict("no", "d6", "check1")
    for style, path in (("f4", "approvalProper"), ("e1_credit", "isProperlyApproved")):
        assert cell_for_verdict("yes", style, path) == "是"
        assert cell_for_verdict("no", style, path) == "否"


@pytest.mark.parametrize(("style", "path"), [
    ("g8", "check1OriginalComplete"), ("g9", "checkOriginal"), ("g11", "check1"), ("g12", "check2Authorization"),
])
def test_tristate_columns_get_booleans_not_strings(style, path) -> None:
    """初始 None 的三态列，以前因为 None 不是 bool 被写成字符串 'yes'，下拉认不出。"""
    assert cell_for_verdict("yes", style, path) is True
    assert cell_for_verdict("no", style, path) is False
    assert cell_for_verdict("unknown", style, path) is None


def test_unregistered_or_page_computed_columns_are_not_adoptable() -> None:
    # 页面公式算出来的（D4 isCutoff）、方向相反的（K8 isCross）、行里没有这个字段的（h6 checks）都不登记
    for style, path in (("d4_cutoff", "isCutoff"), ("k8_cutoff", "isCross"), ("k8_cutoff", "isTimely")):
        assert column_values(style, path) is None
        with pytest.raises(NotAdoptable):
            cell_for_verdict("yes", style, path)


def test_values_only_reference_registered_columns() -> None:
    raw = load_criteria_map()
    styles = raw["styles"]
    for style, cols in raw["values"].items():
        if style.startswith("_"):
            continue
        assert isinstance(styles.get(style), dict), style
        for pattern in cols:
            head = pattern[:-2] if pattern.endswith(".*") else pattern
            assert any(field == pattern or field.startswith(head + ".") for field in styles[style]), f"{style}.{pattern}"


def test_adopt_writes_page_option_and_skips_unregistered() -> None:
    row = {
        "appropriatenessCheck": "", "accuracyCheck": "", "checks": [False] * 5,
        "_gt": {"ai": {
            "appropriatenessCheck": _suggestion("no", "单据在 2026-01，记账在 2025-12"),
            "accuracyCheck": _suggestion("unknown", "缺金额"),
        }},
    }
    out = adopt_suggestions(row, ["appropriatenessCheck", "accuracyCheck"], by="张三", at=ADOPT, mode="one", row_style="d1")
    assert out["adopted"] == ["appropriatenessCheck"]
    assert out["written"] == {"appropriatenessCheck": "不恰当"}
    assert row["appropriatenessCheck"] == "不恰当"
    assert row["accuracyCheck"] == ""  # 无法判断这一档不写，列保持原样
    assert "accuracyCheck" not in row["_gt"].get("ai_adopt", {})
    assert any("无法判断" in item["reason"] for item in out["skipped"])

    d4 = {"isCutoff": None, "_gt": {"ai": {"isCutoff": _suggestion("yes", "同在 2025-12")}}}
    out = adopt_suggestions(d4, ["isCutoff"], by="张三", at=ADOPT, mode="one", row_style="d4_cutoff")
    assert out["adopted"] == [] and d4["isCutoff"] is None
    # D4 截止的跨期列由页面算，行样式已不登记核对列（改给单据侧「填入」建议，R8.4）
    assert "不是本表登记的核对项" in out["skipped"][0]["reason"]


def test_select_values_are_copied_from_page_options() -> None:
    """I1 的 YnSelect 和 G6 的核对下拉写的是页面选项原文。I1 没有「未测」档（N/A 是不适用），无法判断不写。"""
    i1 = (_FRONT / "i1" / "inspection" / "I1TabAdditionCheck.vue").read_text(encoding="utf-8")
    for value in ("Y", "N"):
        assert f"value: '{value}'" in i1
    for col in ("purchaseContractComplete", "purchasePaymentApproved", "purchaseEntryCorrect",
                "investApproval", "investProcedureComplete", "financeEntryCorrect"):
        assert f"<YnSelect :model-value=\"row.{col}\"" in i1, col
        assert cell_for_verdict("yes", "i1", col) == "Y"
        assert cell_for_verdict("no", "i1", col) == "N"
        with pytest.raises(NotAdoptable):
            cell_for_verdict("unknown", "i1", col)
    for col in ("isRelatedParty", "fundOccupationRisk"):  # 风险判断列不是核对项
        assert column_values("i1", col) is None

    g6 = (_FRONT / "g6-other-bond-investment-ecl" / "voucher" / "G6TabVoucherCheck.vue").read_text(encoding="utf-8")
    for label, value in (("— 未检查", ""), ("Y 通过", "Y"), ("N 不通过", "N")):
        assert f'<el-option label="{label}" value="{value}" />' in g6
    for col in ("checkOriginal", "checkAuthorized", "checkAccounting"):
        assert cell_for_verdict("yes", "g6", col) == "Y"
        assert cell_for_verdict("no", "g6", col) == "N"
        assert cell_for_verdict("unknown", "g6", col) == ""  # 回到「未检查」，不写「不适用」


@pytest.mark.parametrize(("style", "path"), [
    ("g1", "check6Approval"), ("g2_debit", "check4Period"), ("g2_credit", "check1DocsComplete"),
    ("g10", "check2Authorization"),
])
def test_checkbox_tristate_columns(style, path) -> None:
    """初始 None、页面勾选框半选表示未测的列：是 / 否写布尔，无法判断写回 None。"""
    assert cell_for_verdict("yes", style, path) is True
    assert cell_for_verdict("no", style, path) is False
    assert cell_for_verdict("unknown", style, path) is None


@pytest.mark.parametrize(("style", "path", "rel"), [
    ("l2", "check5", "l2/inspection/L2TabInterestCheck.vue"),
    ("k12", "checks.3", "k12/core/K12TabNonOperatingCheck.vue"),
    ("k13", "checks.0", "k13/core/K13TabNonOperatingCheck.vue"),
    ("h4_add", "checks.check5", "h4/inspection/H4TabAdditionCheck.vue"),
    ("h8", "checks.check4", "h8/inspection/H8TabDisposalCheck.vue"),
])
def test_checkbox_only_columns_have_no_unknown(style, path, rel) -> None:
    """只有勾 / 不勾两档的勾选框：无法判断不写。"""
    assert "<el-checkbox" in (_FRONT / rel).read_text(encoding="utf-8")
    assert cell_for_verdict("yes", style, path) is True
    assert cell_for_verdict("no", style, path) is False
    with pytest.raises(NotAdoptable):
        cell_for_verdict("unknown", style, path)


def test_adopt_into_checks_array_and_object() -> None:
    k12 = {"checks": [False] * 5, "_gt": {"ai": {"checks.0": _suggestion("yes", "齐全")}}}
    out = adopt_suggestions(k12, ["checks.0"], by="张三", at=ADOPT, mode="one", row_style="k12")
    assert out["adopted"] == ["checks.0"]
    assert k12["checks"] == [True, False, False, False, False]

    h8 = {"checks": {f"check{n}": False for n in range(1, 6)},
          "_gt": {"ai": {"checks.check2": _suggestion("no", "金额不一致")}}}
    out = adopt_suggestions(h8, ["checks.check2"], by="张三", at=ADOPT, mode="one", row_style="h8")
    assert out["adopted"] == ["checks.check2"]
    assert h8["checks"]["check2"] is False and out["written"] == {"checks.check2": False}

    # 第 5 项（K12「其他核对事项」、H8「H9 已同步终止」）没有对应判据，不在 styles 里，不会有建议
    assert "checks.4" not in style_fields("k12")
    assert "checks.check5" not in style_fields("h8")


# ─── K1 族：14 张抽凭表共用 occurrence 行样式，但页面五项核对内容不尽相同 ──────────────

def _page_list(rel: str, name: str) -> list[str]:
    """读前端 `const NAME = ['a', 'b', ...]`（导出与否都认），按顺序返回。"""
    src = (_FRONT / rel).read_text(encoding="utf-8")
    m = re.search(rf"const {name}\b[^=\n]*=\s*\[(.*?)\]", src, re.S)
    assert m, f"{rel} 里没有 {name}"
    return re.findall(r"'([^']+)'", m.group(1))


# 每张表：页面标签来源，以及「第几项 → (标签里必须出现的字样, 判据)」。没列出的项没有对应判据，不给建议、不能采纳。
_K1_FAMILY_PAGES = {
    "k1": ("composables/useK1VoucherCheck.ts", "K1_VOUCHER_CHECK_LABELS", {
        0: ("原始凭证", "original_complete"), 1: ("账务记录与原始凭证相符", "accounting"),
        2: ("会计处理正确", "accounting"), 3: ("会计期间", "cutoff"), 4: ("交易对手", "counterparty"),
    }),
    "k1_g5": ("composables/useG5VoucherCheck.ts", "G5_VOUCHER_CHECK_LABELS", {
        0: ("原始凭证", "original_complete"), 1: ("授权批准", "authorization"),
        2: ("账务处理正确", "accounting"), 4: ("交易对手", "counterparty"),
    }),
    "k1_k4": ("k4/core/K4TabCheck.vue", "K4_CHECK_LABELS", {
        1: ("会计处理正确", "accounting"), 2: ("金额计量准确", "accounting"), 3: ("记录期间正确", "cutoff"),
    }),
    "k1_k5": ("k5/contingency/K5TabProvisionCheck.vue", "checkLabels", {3: ("会计期间正确", "cutoff")}),
    "k1_k9": ("k9/inspection/K9TabAdminCheck.vue", "K9_CHECK_LABELS", {
        0: ("原始凭证", "original_complete"), 1: ("记账凭证与原始凭证相符", "accounting"),
        2: ("账务处理正确", "accounting"), 3: ("会计期间", "cutoff"),
    }),
    "k1_j1_debit": ("j1/inspection/J1TabGeneralCheck.vue", "debitCheckLabels", {0: ("付款审批单", "authorization")}),
}


@pytest.mark.parametrize("style", sorted(_K1_FAMILY_PAGES))
def test_k1_family_criteria_follow_page_labels(style) -> None:
    rel, const, expected = _K1_FAMILY_PAGES[style]
    labels = _page_list(rel, const)
    assert len(labels) == 5, (rel, labels)
    for index, (word, _code) in expected.items():
        assert word in labels[index], f"{style} 第 {index + 1} 项页面写「{labels[index]}」"
    assert style_fields(style) == {f"checks.{i}": code for i, (_w, code) in expected.items()}
    for index in range(5):
        path = f"checks.{index}"
        if index in expected:
            assert cell_for_verdict("yes", style, path) is True
            assert cell_for_verdict("no", style, path) is False
            with pytest.raises(NotAdoptable):  # 勾选框只有勾 / 不勾
                cell_for_verdict("unknown", style, path)
        else:
            with pytest.raises(NotAdoptable):
                cell_for_verdict("yes", style, path)


def test_k1_family_pages_use_the_labels_checked_above() -> None:
    """页面换了标签来源（例如 K2 改传自己的标签）这里要跟着核对。"""
    default_pages = ("k1/inspection/K1TabReceivableCheck.vue", "k2/inspection/K2TabCheck.vue",
                     "k3/inspection/K3TabPayableCheck.vue", "k7/inspection/K7TabDeferredCheck.vue",
                     "k8/inspection/K8TabSellingCheck.vue", "m1/inspection/M1TabDividendCheck.vue",
                     "m2/inspection/M2TabCapitalCheck.vue", "n2/inspection/N2TabTaxCheck.vue",
                     "j1/inspection/J1TabGeneralCheck.vue")
    for rel in default_pages:
        src = (_FRONT / rel).read_text(encoding="utf-8")
        call = re.search(r"useK1VoucherCheck\(\s*\{(.*?)\}\s*\)", src, re.S)
        assert call and "checkLabels" not in call.group(1), f"{rel} 改传了自己的核对标签"
    k3 = (_FRONT / "k3/inspection/K3TabPayableCheck.vue").read_text(encoding="utf-8")
    assert "i === 4 ? '债权人与交易对手核对一致'" in k3  # 只把第 5 项的「债务人」换成「债权人」，仍是往来单位
    assert "checkLabels: K9_CHECK_LABELS" in (_FRONT / "k9/inspection/K9TabAdminCheck.vue").read_text(encoding="utf-8")
    assert "checkLabels: _originalCheckLabels" in (_FRONT / "k5/contingency/K5TabProvisionCheck.vue").read_text(encoding="utf-8")
    j1 = (_FRONT / "j1/inspection/J1TabGeneralCheck.vue").read_text(encoding="utf-8")
    assert "grp.key === 'debit' ? debitCheckLabels : checkLabels" in j1
    assert "{ key: 'debit' as const, title: '三-B、借方检查（发放/减少）', rows: postCollectionRows" in j1


def test_place_resolves_table_and_section_style() -> None:
    from app.services.voucher_check_criteria import row_style_for_place

    assert row_style_for_place("K2-6-voucher-check") == "k1"
    assert row_style_for_place("K1-12-voucher-check", "D", "postCollectionRows") == "k1"
    assert row_style_for_place("G5-12-voucher-check") == "k1_g5"
    assert row_style_for_place("K4-4-voucher-check") == "k1_k4"
    assert row_style_for_place("K5-7-voucher-check", "", "postCollectionRows") == "k1_k5"
    assert row_style_for_place("K9-8-voucher-check") == "k1_k9"
    assert row_style_for_place("J1-8-voucher-check", "C", "occurrenceRows") == "k1"
    assert row_style_for_place("J1-8-voucher-check", "D", "postCollectionRows") == "k1_j1_debit"
    assert row_style_for_place("J1-8-post-period") == "k1"


def test_item_styles_only_override_k1_family_targets() -> None:
    from app.services.voucher_sampling_batch_targets import target_by_item

    for key, style in load_criteria_map()["item_styles"].items():
        if key.startswith("_"):
            continue
        item = key.split("#", 1)[0]
        target = target_by_item(item)
        assert target is not None and target.row_style == "k1", key
        assert style.startswith("k1_"), key


def test_stale_suggestion_on_unmapped_item_is_not_adopted() -> None:
    """K9 第 5 项「费用分类正确」以前按往来单位判过，行上可能还留着这条建议。"""
    row = {"checks": [False] * 5, "_gt": {"ai": {
        "checks.4": _suggestion("yes", "单位一致"), "checks.0": _suggestion("yes", "齐全"),
    }}}
    out = adopt_suggestions(row, ["checks.4", "checks.0"], by="张三", at=ADOPT, mode="one", row_style="k1_k9")
    assert out["adopted"] == ["checks.0"]
    assert row["checks"] == [True, False, False, False, False]
    assert "不是本表登记的核对项" in out["skipped"][0]["reason"]


def test_k9_suggestions_skip_expense_classification() -> None:
    from app.services.voucher_check_criteria import build_ai_suggestions

    out = build_ai_suggestions("k1_k9", {"approver": "李四"}, {"counterparty": "甲公司"}, at=AT)
    assert set(out) == {"checks.0", "checks.1", "checks.2", "checks.3"}


# ─── D2 / G3 期后收回 / H4 减少 / H6 ─────────────────────────────────────────

def _const_dict_values(rel: str, name: str) -> dict[str, str]:
    src = (_FRONT / rel).read_text(encoding="utf-8")
    m = re.search(rf"export const {name}\b[^=\n]*=\s*\{{(.*?)\}}", src, re.S)
    assert m, f"{rel} 里没有 {name}"
    return dict(re.findall(r"(\w+):\s*'([^']*)'", m.group(1)))


def test_d2_writes_the_page_match_text_and_only_mapped_columns() -> None:
    """D2 页面自己的识别回填写「一致 / 不一致 / 无法判定」；日期只比到月、对方科目没有判据，不登记。"""
    status = _const_dict_values("composables/useD2VcOcrCheck.ts", "MATCH_STATUS_TEXT")
    assert status["consistent"] == "一致" and status["inconsistent"] == "不一致"
    card = (_FRONT / "d2" / "D2VcCardView.vue").read_text(encoding="utf-8")
    for label in ("核对内容1：金额一致性", "核对内容2：日期一致性", "核对内容3：对方科目匹配", "核对内容5：附件完整性"):
        assert label in card
    assert style_fields("d2") == {"check1": "accounting", "check5": "original_complete"}
    assert cell_for_verdict("yes", "d2", "check1") == status["consistent"]
    with pytest.raises(NotAdoptable):  # 账务「否」可能是科目或方向不符，不写成「金额不一致」
        cell_for_verdict("no", "d2", "check1")
    assert cell_for_verdict("no", "d2", "check5") == status["inconsistent"]
    for verdict in ("unknown",):  # 页面完成度按「有文字」算，写「无法判定」会算成已核对
        with pytest.raises(NotAdoptable):
            cell_for_verdict(verdict, "d2", "check5")
    for path in ("check2", "check3"):
        with pytest.raises(NotAdoptable):
            cell_for_verdict("yes", "d2", path)


def test_g3_subsequent_writes_tick_or_blank_only() -> None:
    src = (_FRONT / "composables" / "useG3CalcCheck.ts").read_text(encoding="utf-8")
    m = re.search(r"export const CHECK_MARK_OPTIONS[^=]*=\s*\[(.*?)\]", src, re.S)
    options = set(re.findall(r"value:\s*'([^']*)'", m.group(1)))
    assert options == {"√", "—", ""}
    for path in ("check1", "check2", "check3", "check4"):
        assert cell_for_verdict("yes", "g3_sub", path) == "√"
        assert cell_for_verdict("unknown", "g3_sub", path) == ""
        with pytest.raises(NotAdoptable):  # 「—」页面没写明是否定还是不适用
            cell_for_verdict("no", "g3_sub", path)


@pytest.mark.parametrize(("style", "path", "flat_key", "as_object"), [
    ("h4_dec", "checks.check2", "check2", True),
    ("h6", "checks.1", "check2", False),
])
def test_imported_flat_checks_survive_adoption(style, path, flat_key, as_object) -> None:
    """Excel 导入只写扁平 check1..5；页面有 checks 就不读扁平键。采纳一项不能把其余已勾的项丢掉。"""
    row = {"check1": "是", "check2": "", "check3": "Y", "check4": "", "check5": "",
           "_gt": {"ai": {path: _suggestion("yes", "相符")}}}
    out = adopt_suggestions(row, [path], by="张三", at=ADOPT, mode="one", row_style=style)
    assert out["adopted"] == [path]
    flags = [row["checks"][f"check{n}"] for n in range(1, 6)] if as_object else row["checks"]
    assert isinstance(row["checks"], dict if as_object else list)
    assert flags == [True, True, True, False, False]
    assert row[flat_key] is True  # 导出读扁平键


def test_sampled_rows_without_checks_get_full_container() -> None:
    h6 = {"rowId": "r1", "_gt": {"ai": {"checks.3": _suggestion("no", "不在同一期间")}}}
    adopt_suggestions(h6, ["checks.3"], by="张三", at=ADOPT, mode="one", row_style="h6")
    assert h6["checks"] == [False, False, False, False]  # 页面按 [0..4] 取，缺的当未勾
    h4 = {"rowId": "r2", "_gt": {"ai": {"checks.check1": _suggestion("yes", "齐全")}}}
    adopt_suggestions(h4, ["checks.check1"], by="张三", at=ADOPT, mode="one", row_style="h4_dec")
    assert h4["checks"] == {"check1": True}
    assert "check1" not in h4  # 原来没有扁平键就不加


def test_h4_disposal_and_h6_labels_match_criteria() -> None:
    h4 = _page_list("composables/h4DisposalCheckModel.ts", "H4_DISPOSAL_TEST_CONTENT_ITEMS")
    h6 = _page_list("composables/useH6Check.ts", "CHECK_CONTENT_LABELS")
    for labels in (h4, h6):
        assert "原始凭证" in labels[0] and "相符" in labels[1] and "账务处理" in labels[2] and "会计期间" in labels[3]
    assert style_fields("h4_dec") == {"checks.check1": "original_complete", "checks.check2": "accounting",
                                      "checks.check3": "accounting", "checks.check4": "cutoff"}
    assert style_fields("h6") == {"checks.0": "original_complete", "checks.1": "accounting",
                                  "checks.2": "accounting", "checks.3": "cutoff"}
    for style, path in (("h4_dec", "checks.check5"), ("h6", "checks.4")):  # 第 5 项是勾稽，不是凭证核对
        with pytest.raises(NotAdoptable):
            cell_for_verdict("yes", style, path)


async def test_write_back_reports_previous_and_new_version(monkeypatch) -> None:
    """写前 / 写后版本取自 updated_at（与 checklist CAS 的 if_match 同一口径）。"""
    from datetime import datetime, timezone

    from app.services import checklist_response_writer as writer_mod
    from app.services import voucher_check_adopt as mod

    stamps = iter([datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 1, 2, tzinfo=timezone.utc)])
    upserts: list = []

    class Res:
        def __init__(self, value):
            self.value = value

        def scalar(self):
            return self.value

    class Db:
        async def execute(self, *_a, **_k):
            return Res(next(stamps))

    class Writer:
        async def upsert(self, item, **kw):
            upserts.append((item, kw))

    async def for_workpaper(*_a, **_k):
        return Writer()

    monkeypatch.setattr(writer_mod.ChecklistResponseWriter, "for_workpaper", for_workpaper)
    out = await mod._write_back(Db(), "p", SimpleNamespace(id="u"), "00000000-0000-0000-0000-000000000001",
                                "K8-6-rows", "[]", mirror=False)
    assert out == {"wp_id": "00000000-0000-0000-0000-000000000001", "item_id": "K8-6-rows",
                   "previous": "2026-01-01T00:00:00+00:00", "version": "2026-01-02T00:00:00+00:00"}
    assert upserts == [("K8-6-rows", {"remark": "[]"})]
