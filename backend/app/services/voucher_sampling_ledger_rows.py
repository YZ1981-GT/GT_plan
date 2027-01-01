"""抽凭台账：抽凭表行的读取与填充。纯函数，不读库。

各抽凭表行字段不统一（见 voucher_sampling_rows），这里只认台账要用的几项：
凭证键（行元数据 ``_gt.vk``）、分录指纹（``_gt.lfp``）、凭证号与日期（手工行）、金额、摘要、核对状态。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.voucher_identity import LineFingerprint, VoucherKey, amount_str, norm_date, norm_text

ROW_ID_KEYS = ("rowId", "id", "rowKey")
NO_KEYS = ("voucherNo", "voucher_no", "voucherRef", "voucherNumber")
DATE_KEYS = ("voucherDate", "date", "bookDate", "recordDate", "disposalDate", "voucher_date", "entryDate")
SUMMARY_KEYS = ("businessContent", "summary", "voucherContent", "businessDesc", "description", "itemContent")
#: 各抽凭表「支持性文件」说明栏的字段名（见 voucher_sampling_rows 各行样式），都没有时写备注
SUPPORT_KEYS = (
    "supportingDoc", "supportDoc", "supportingDocs", "supportDocs", "supportingDocDesc",
    "otherSupportDocs", "otherEvidence",
)
#: 没有说明栏和备注的表（I2 工时、K8 合同摊销、F2 合同履约成本等）只写文件名的字段
INDEX_KEYS = ("attachmentIndex", "attachmentRef", "ocrAttachment")
_DEBIT_KEYS = ("debitAmount", "debit")
_CREDIT_KEYS = ("creditAmount", "credit")
_AMOUNT_KEYS = ("amount", "voucherAmount")
_UNSET_CONCLUSIONS = ("", "待核实")
EVIDENCE_MARK = "[电子凭证]"


@dataclass(frozen=True)
class RowFacts:
    """一行抽凭表里台账要用的内容。``vk`` 为空 = 手工行，要按日期 + 凭证号去账里认。"""

    container: str
    index: int
    row_id: str
    vk: VoucherKey | None
    voucher_no: str
    voucher_date: str
    fp: str
    account_code: str
    side: str
    amount: str
    summary: str
    batch_id: str
    phase: str
    source: str
    checked: bool


def iter_rows(payload: Any) -> list[tuple[str, int, dict]]:
    """payload 里的每一行：(所在数组键, 序号, 行)。数组本身的数组键为空串。

    对象存法取所有「元素是对象的数组」：occurrenceRows / postCollectionRows / debitRows / creditRows /
    journalLines / samples / rows 等，不逐个登记键名。
    """
    if isinstance(payload, list):
        return [("", i, row) for i, row in enumerate(payload) if isinstance(row, dict)]
    out: list[tuple[str, int, dict]] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            if isinstance(value, list):
                out += [(str(key), i, row) for i, row in enumerate(value) if isinstance(row, dict)]
    return out


def parse_payload(text: str | None) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


_DATE_RE = re.compile(r"^(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")


def iso_date(value: Any) -> str:
    """手工行日期常见 2025/3/5、2025年3月5日 等写法：统一成 YYYY-MM-DD，认不出返回空串。"""
    m = _DATE_RE.match(norm_date(value) if not isinstance(value, str) else value.strip())
    if not m:
        return ""
    y, mo, d = (int(x) for x in m.groups())
    return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 else ""


def _first(row: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        text = norm_text(row.get(key))
        if text:
            return text
    return ""


def _decimal(value: Any) -> Decimal:
    if value in (None, "", False, True):
        return Decimal("0")
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _first_amount(row: dict, keys: tuple[str, ...]) -> Decimal:
    for key in keys:
        value = _decimal(row.get(key))
        if value != 0:
            return value
    return Decimal("0")


#: 以 check 开头但不是核对结果的字段：K10 的检查项名称与检查金额（引擎写入即非空）
_CHECK_LABEL_KEYS = frozenset({"checkItem", "checkAmount"})


def _marked(value: Any) -> bool:
    """核对栏有没有标记：列表 / 对象看里面任一项（D3、D7 的 checkItems 缺省是五个 false）。"""
    if isinstance(value, dict):
        return any(_marked(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_marked(item) for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value not in (None, False, 0)


def is_checked(row: dict) -> bool:
    """有勾选、核对栏有值或写了结论（「待核实」不算）。一键抽凭写入的行这几项都是空的。"""
    for key, value in row.items():
        if key in _CHECK_LABEL_KEYS:
            continue
        if key == "checks" or key.startswith("check") or key.endswith("Check"):
            if _marked(value):
                return True
    return norm_text(row.get("conclusion")) not in _UNSET_CONCLUSIONS


def row_facts(container: str, index: int, row: dict) -> RowFacts | None:
    """缺凭证号或日期（又没有凭证键）的行返回 None：不知道是哪张凭证，不进台账。"""
    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}
    nested = row.get("voucher") if isinstance(row.get("voucher"), dict) else {}
    vk: VoucherKey | None = None
    raw_vk = meta.get("vk")
    if isinstance(raw_vk, str) and raw_vk:
        try:
            vk = VoucherKey.from_str(raw_vk)
        except ValueError:
            vk = None
    voucher_no = vk.voucher_no if vk else (_first(row, NO_KEYS) or norm_text(nested.get("number")))
    voucher_date = vk.voucher_date if vk else iso_date(_first(row, DATE_KEYS) or nested.get("date"))
    if not voucher_no or not voucher_date:
        return None

    fp = norm_text(meta.get("lfp"))
    account, side, amount = norm_text(row.get("accountCode") or row.get("account_code")), "", ""
    parsed = None
    if fp:
        try:
            parsed = LineFingerprint.parse(fp)
        except ValueError:
            parsed = None
    if parsed is not None:
        account, side, amount = parsed.account_code, parsed.side, parsed.amount
    else:
        debit, credit = _first_amount(row, _DEBIT_KEYS), _first_amount(row, _CREDIT_KEYS)
        if debit != 0:
            side, amount = "D", amount_str(debit)
        elif credit != 0:
            side, amount = "C", amount_str(credit)
        else:
            plain = _first_amount(row, _AMOUNT_KEYS) or _decimal(nested.get("amount"))
            side, amount = "X", amount_str(plain)
    src = meta.get("src")
    engine = isinstance(src, list) and "engine" in src
    return RowFacts(
        container=container,
        index=index,
        row_id=_first(row, ROW_ID_KEYS),
        vk=vk,
        voucher_no=voucher_no,
        voucher_date=voucher_date,
        fp=fp,
        account_code=account,
        side=side,
        amount=amount,
        summary=_first(row, SUMMARY_KEYS) or norm_text(nested.get("summary")),
        batch_id=norm_text(meta.get("b")),
        phase=norm_text(meta.get("ph")),
        source="engine" if engine else "manual",
        checked=is_checked(row),
    )


def same_voucher_row(facts: RowFacts | None, place: RowFacts) -> bool:
    """填充前核对位置上还是台账里那一行（读台账到写入之间，页面可能删行或改行）。"""
    return (
        facts is not None
        and facts.voucher_no == place.voucher_no
        and facts.voucher_date == place.voucher_date
        and facts.fp == place.fp
        and facts.row_id == place.row_id
    )


def evidence_text(file_name: str, recognized: str, verdict: str) -> str:
    parts = [f"{EVIDENCE_MARK} {file_name}"]
    if recognized:
        parts.append(f"识别：{recognized}")
    if verdict:
        parts.append(f"与账面：{verdict}")
    return "；".join(parts)


FILLED, SAME, NO_COLUMN = "filled", "same", "no_column"


def _text_slot(row: dict, keys: tuple[str, ...]) -> str | None:
    return next((k for k in keys if k in row and not isinstance(row.get(k), (list, dict))), None)


def fill_evidence(row: dict, file_name: str, text: str) -> str:
    """把电子凭证说明写进这一行。返回 filled / same（同一文件写过）/ no_column（这张表没有能写的栏）。

    依次找支持性文件说明栏、备注；都没有时把文件名写进附件索引类字段（附件索引、索引号、识别附件名）；
    还没有就不写 —— 只在行上新增页面不认识的字段，页面既不显示、保存时也会丢掉。不动核对项和结论。
    """
    key = _text_slot(row, SUPPORT_KEYS) or _text_slot(row, ("remark",))
    if key is not None:
        current = "" if row.get(key) is None else str(row.get(key))
        if f"{EVIDENCE_MARK} {file_name}" in current:
            return SAME
        row[key] = f"{current}\n{text}".strip() if current.strip() else text
        if "ocrAttachment" in row and not norm_text(row.get("ocrAttachment")):
            row["ocrAttachment"] = file_name
        return FILLED
    key = _text_slot(row, INDEX_KEYS)
    if key is None:
        return NO_COLUMN
    current = norm_text(row.get(key))
    if file_name in current:
        return SAME
    row[key] = f"{current}；{file_name}" if current else file_name
    return FILLED
