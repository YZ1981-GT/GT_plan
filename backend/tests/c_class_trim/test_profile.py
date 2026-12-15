"""C 类一键裁剪清单守卫（spec c-class-one-click-trim R1）。

- 清单与模板一致（模板增减页签而清单没重新生成 ⇒ 红）；
- 页签编码规则（生成器与 render 时共用 ``sheet_trim_key``）；
- 清单不变式：固定保留的分类不裁、子程序表随组、程序行指向真实的程序表行；
- 生成器在「丢弃已有处理」时按 2026-12-15 拍板结论给出默认处理。
"""
from __future__ import annotations

import json

import pytest

from app.services.c_class_trim_profile import (
    INDEX_KEY, LOCKED_CATEGORIES, NOTE_LISTED_KEY, NOTE_SOE_KEY, PROFILE_PATH, is_sheet_code, load_profile,
    parse_profile, sheet_trim_key,
)
from scripts.gen import gen_c_class_trim_profile as gen


@pytest.fixture(scope="module")
def scanned():
    return gen.scan_templates()


@pytest.fixture(scope="module")
def disk_profile() -> dict:
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def reset_profile(scanned) -> dict:
    return gen.build_profile(scanned, None)


def test_profile_matches_templates(scanned, disk_profile):
    """模板页签与清单一一对应；清单里的手工调整（分类 / 说明 / 处理）在重新生成时保留，所以不会误报。"""
    assert gen.render(gen.build_profile(scanned, disk_profile)) == PROFILE_PATH.read_text(encoding="utf-8"), (
        "C 类裁剪清单与模板页签不一致：请运行 python backend/scripts/gen/gen_c_class_trim_profile.py")


@pytest.mark.parametrize(("name", "key"), [
    ("审定表D2-1", "D2-1"),
    ("附注披露信息(上市公司）D2-1", NOTE_LISTED_KEY),
    ("附注披露（国企）信息", NOTE_SOE_KEY),
    ("附注披露信息（国有企业）", NOTE_SOE_KEY),
    ("底稿目录", INDEX_KEY),
    ("底稿目录 (2)", None),
    ("货币资金实质性程序表E26A", "E26A"),
    ("折旧测算表（含减值）H1-12", "H1-12"),
    ("摊销测算表（不含减值）I1-10（剩余年限法）", "I1-10"),
    ("加计扣除研发费用情况明细表N5-6-1", "N5-6-1"),
    ("存货采购入库检查表F2-33-新增", "F2-33"),
    (" 短期借款实质性程序表L1A", "L1A"),
    ("所得税审计程序表N3A (原底稿)", None),
    ("预付账款实质性程序表G1A-修订前", None),
    ("GT_Custom", None),
    ("访谈记录与核对示例", None),
    ("会计提示", None),
])
def test_sheet_trim_key(name, key):
    assert sheet_trim_key(name) == key


def test_profile_invariants(disk_profile):
    profile = parse_profile(disk_profile)  # 编码 / 程序行重复会抛错
    categories = set(disk_profile["categories"])
    for account in disk_profile["accounts"]:
        keys = [s["key"] for s in account["sheets"]]
        assert len(keys) == len(set(keys)), account["code"]
        assert keys[0] == INDEX_KEY, f"{account['code']} 第一张应是底稿目录"
        by_key = {s["key"]: s for s in account["sheets"]}
        for sheet in account["sheets"]:
            assert sheet["category"] in categories, (account["code"], sheet["key"])
            assert sheet["names"], (account["code"], sheet["key"])
            if sheet["category"] in LOCKED_CATEGORIES - {"subprogram"}:
                assert sheet["trim"] is False, f"{sheet['key']} 属固定保留分类却标为裁剪"
            if sheet["category"] == "disc_link":
                assert sheet["note"], f"{sheet['key']} 披露关联表须写明供数的附注表"
            if sheet["category"] == "subprogram":
                assert sheet["group"], sheet["key"]
                # 服务只按组成员是否全在目标里随组加入：成员须是同科目内可改的表（不嵌套子程序表）
                assert all(k in by_key and by_key[k]["category"] not in LOCKED_CATEGORIES
                           for k in sheet["group"]), sheet["key"]
                assert sheet["trim"] == all(by_key[k]["trim"] for k in sheet["group"]), sheet["key"]
    assert all(item.account and (item.kind == "program_row" or is_sheet_code(item.key))
               for item in profile.items.values())


def test_program_rows_point_at_real_template_items(disk_profile):
    raw = json.loads((gen.DATA / "procedure_table_templates.json").read_text(encoding="utf-8-sig"))
    tables = {**{k: v for k, v in raw.items() if isinstance(v, dict)}, **(raw.get("tables") or {})}
    rows = [r for a in disk_profile["accounts"] for r in a.get("program_rows") or []]
    assert len(rows) == 16
    for row in rows:
        seqs = {int(i["seq"]) for i in tables[row["table"]]["items"]}
        assert row["seq"] in seqs, row["key"]
        assert row["key"] == f"{row['table']}#{row['seq']}"


def test_reset_defaults_follow_decisions(reset_profile):
    """2026-12-15 拍板：函证全留；监盘只在 H 循环裁；待确认按建议；七类与准则要求类不裁。"""
    sheets = [(a["cycle"], s) for a in reset_profile["accounts"] for s in a["sheets"]]
    for cycle, s in sheets:
        cat = s["category"]
        if cat in ("confirm", "pending_keep", "detail", "adjustment", "voucher", "cutoff", "disc_link"):
            assert s["trim"] is False, s["key"]
        if cat in ("trim", "pending_trim"):
            assert s["trim"] is True, s["key"]
        if cat == "count":
            assert s["trim"] is (cycle == "H"), s["key"]
    pending_keep = sorted(s["key"] for _, s in sheets if s["category"] == "pending_keep")
    assert pending_keep == sorted(["D4-12", "D5-4", "E1-6", "E1-10", "F5-6", "G1-6", "G6-5", "G7-5", "G8-4", "G9-4",
                                   "G10-5", "H3-8", "H7-13", "H8-6", "I3-7", "K5-6", "L1-4", "L3-4"])
    pending_trim = sorted(s["key"] for _, s in sheets if s["category"] == "pending_trim")
    assert pending_trim == sorted(["D2-10", "F2-38", "F2-39", "F2-40", "F2-41", "F2-42", "F2-43", "F2-44", "F4-9",
                                   "G7-17", "I3-8", "J1-6", "J2-4", "K5-4", "K5-5"])


def test_loaded_profile_is_cached_and_indexed():
    profile = load_profile()
    assert load_profile() is profile
    assert profile.items["D1-6"].account == "D1" and profile.items["D1-6"].trim is True
    assert profile.trimmable("D1-6") and not profile.trimmable("D1-1")
    assert profile.items["K8A#6"].kind == "program_row"
    assert profile.default_reason
