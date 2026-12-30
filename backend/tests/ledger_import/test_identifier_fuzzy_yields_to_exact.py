"""同一字段有列名精确命中时，模糊命中的列不再映射到该字段（真实序时账「账簿类型」顶掉「凭证类型」）。"""
from __future__ import annotations

from app.services.ledger_import import identifier

#: 陕西华氏 / 四川物流 / 医疗器械等序时账的真实表头（列序原样）
HUASHI_LEDGER = [
    "序号", "核算组织", "账簿类型", "期间", "记账日期", "凭证类型", "凭证号", "附件数", "币种", "摘要",
    "科目编码", "科目名称", "借方", "贷方", "核算维度", "主表项目", "状态", "过账", "审核人", "来源类型",
    "来源系统", "是否自动", "制单人",
]


def _fields(headers):
    _tt, _c, matches, _e = identifier._detect_by_headers(headers)
    return {m.column_header: m.standard_field for m in matches}


def test_book_type_does_not_take_voucher_type_from_exact_column():
    f = _fields(HUASHI_LEDGER)
    assert f["凭证类型"] == "voucher_type"
    assert f["账簿类型"] is None
    assert f["来源类型"] is None
    assert [h for h, s in f.items() if s == "voucher_type"] == ["凭证类型"]


def test_fuzzy_still_maps_when_no_exact_column():
    f = _fields(["记账日期", "账簿类型", "凭证号", "科目编码", "科目名称", "借方", "贷方"])
    assert f["账簿类型"] == "voucher_type"


def test_multi_source_aux_dimensions_untouched():
    f = _fields(HUASHI_LEDGER)
    assert f["核算维度"] == "aux_dimensions"
    assert f["主表项目"] == identifier._match_header("主表项目")[0]
