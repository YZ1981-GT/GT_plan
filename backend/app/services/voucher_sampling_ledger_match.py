"""抽凭台账：电子凭证文件名匹配、识别字段整理与比对。纯函数，不读库。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from typing import Any

from app.services.ocr_fields_partition import SOURCE_ALT_DOC, SOURCE_SAMPLING_LEDGER, SOURCE_WORKPAPER_OCR, iter_field_views
from app.services.voucher_identity import VoucherKey, norm_date, norm_text

CONSISTENT = "consistent"
INCONSISTENT = "inconsistent"
UNDETERMINED = "undetermined"
VERDICT_LABELS = {CONSISTENT: "一致", INCONSISTENT: "不一致", UNDETERMINED: "无法判定"}
FIELDS_SOURCE = SOURCE_SAMPLING_LEDGER

# 年月日：2025-03-05 / 2025.3.5 / 2025年3月5日 / 20250305（前后不是数字）
_FULL_DATE = re.compile(r"(20\d{2})\s*[-_./年]\s*(\d{1,2})\s*[-_./月]\s*(\d{1,2})\s*日?|(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")
# 年月：2025-03 / 2025年3月（后面不再接日）
_YEAR_MONTH = re.compile(r"(20\d{2})\s*[-_./年]\s*(\d{1,2})\s*月?(?![\d日])")
# 只有月：3月（前面不是数字）
_MONTH_ONLY = re.compile(r"(?<!\d)(\d{1,2})\s*月(?!\d)")
_TOKEN = re.compile(r"[A-Za-z0-9]+")
_COMMON_TYPES = ("银收", "银付", "现收", "现付", "记", "收", "付", "转")
_AMOUNT = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+\.\d{1,2})(?![\d.])")


def norm_no(value: Any) -> str:
    """凭证号比较口径：大写；纯数字去前导零（「0003」与「3」是同一号）。"""
    text = norm_text(value).upper()
    if text.isdigit():
        return text.lstrip("0") or "0"
    return text


def recognized_no(value: Any) -> str:
    """识别出的凭证号常带凭证字或「第…号」（「记-0012」「记字第12号」）：取最后一段字母数字。"""
    tokens = _TOKEN.findall(norm_text(value))
    return norm_no(tokens[-1]) if tokens else ""


@dataclass(frozen=True)
class LedgerVoucher:
    """台账里一张可匹配的凭证（只用匹配要的几项）。"""

    key: str
    voucher_date: str
    voucher_type: str
    voucher_no: str
    label: str


@dataclass
class FileHint:
    date: str = ""
    month: str = ""          # YYYY-MM；只有月份时为 "-MM"
    types: set[str] = field(default_factory=set)
    tokens: set[str] = field(default_factory=set)


def parse_file_name(name: str, known_types: set[str] | frozenset[str] = frozenset()) -> FileHint:
    stem = PurePath(str(name or "")).stem
    hint = FileHint()
    rest = stem
    m = _FULL_DATE.search(rest)
    if m:
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
        if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
            hint.date = f"{y}-{int(mo):02d}-{int(d):02d}"
        rest = rest[: m.start()] + " " + rest[m.end():]
    else:
        ym = _YEAR_MONTH.search(rest)
        if ym and 1 <= int(ym.group(2)) <= 12:
            hint.month = f"{ym.group(1)}-{int(ym.group(2)):02d}"
            rest = rest[: ym.start()] + " " + rest[ym.end():]
        else:
            mo = _MONTH_ONLY.search(rest)
            if mo and 1 <= int(mo.group(1)) <= 12:
                hint.month = f"-{int(mo.group(1)):02d}"
                rest = rest[: mo.start()] + " " + rest[mo.end():]
    for vtype in sorted({*known_types, *_COMMON_TYPES}, key=len, reverse=True):
        if vtype and vtype in rest:
            hint.types.add(vtype)
    hint.tokens = {norm_no(t) for t in _TOKEN.findall(rest)}
    return hint


@dataclass
class FileMatch:
    file_name: str
    status: str                      # matched / ambiguous / unmatched
    voucher_key: str | None = None
    candidates: list[LedgerVoucher] = field(default_factory=list)
    reason: str = ""


def match_file(name: str, vouchers: list[LedgerVoucher]) -> FileMatch:
    """凭证号必须出现在文件名里；文件名带日期或月份时必须对上；凭证字只用来缩小范围。"""
    hint = parse_file_name(name, {v.voucher_type for v in vouchers if v.voucher_type})
    by_no = [v for v in vouchers if norm_no(v.voucher_no) in hint.tokens]
    if not by_no:
        return FileMatch(name, "unmatched", reason="文件名里没有台账中的凭证号")
    cands = by_no
    if hint.date:
        cands = [v for v in cands if v.voucher_date == hint.date]
    elif hint.month:
        cands = [v for v in cands if v.voucher_date[:7].endswith(hint.month) or v.voucher_date[:7] == hint.month]
    if not cands:
        return FileMatch(name, "unmatched", candidates=by_no[:20], reason="凭证号对上了，日期对不上")
    if hint.types:
        typed = [v for v in cands if v.voucher_type in hint.types]
        cands = typed or cands
    if len(cands) == 1:
        return FileMatch(name, "matched", voucher_key=cands[0].key, candidates=cands)
    return FileMatch(name, "ambiguous", candidates=cands[:20], reason=f"对上 {len(cands)} 张凭证，请选择")


def match_recognized(
    name: str,
    voucher_no: str,
    voucher_date: str,
    amounts: list[Decimal],
    vouchers: list[LedgerVoucher],
    amounts_by_key: dict[str, list[Decimal]],
) -> FileMatch:
    """文件名没对上时，用识别出的凭证号、日期、合计金额找候选。

    即使只剩一张，也不写入 voucher_key：挂载前必须由人确认。
    """
    number = recognized_no(voucher_no)
    if not number:
        return FileMatch(name, "unmatched", reason="没有识别出凭证号")
    found = [v for v in vouchers if norm_no(v.voucher_no) == number]
    if voucher_date:
        found = [v for v in found if v.voucher_date == voucher_date]
    wanted = {a for a in amounts if a}
    if wanted:
        kept = []
        for voucher in found:
            have = {a for a in amounts_by_key.get(voucher.key, []) if a}
            if not have or wanted & have:
                kept.append(voucher)
        found = kept
    if not found:
        return FileMatch(name, "unmatched", reason="识别出的凭证号、日期或金额对不上台账")
    if len(found) == 1:
        return FileMatch(name, "suggested", candidates=found, reason=f"建议挂到 {found[0].label}")
    return FileMatch(
        name, "ambiguous", candidates=found[:20], reason=f"识别出 {len(found)} 张候选，请选择",
    )


# ─── 识别字段与比对 ─────────────────────────────────────────────────────────


@dataclass
class Recognized:
    voucher_no: str = ""
    voucher_type: str = ""
    voucher_date: str = ""
    amounts: list[Decimal] = field(default_factory=list)
    summary: str = ""
    strict_amount: bool = False      # 金额来自明确的合计字段（大模型）；只是文中出现的数字时为 False
    method: str = ""
    # 单据级字段（spec voucher-evidence-recognition-ai R8）：凭证号 / 日期 / 金额仍是上面三项（用于匹配），
    # 这里另存「这是什么单据」和单据自己的号码、日期、金额，判据才分得清凭证日期与单据日期
    doc_type: str = ""
    doc_no: str = ""
    doc_date: str = ""
    doc_amount: Decimal | None = None
    counterparty: str = ""
    reviewer: str = ""
    voucher_attachment_count: int | None = None
    lines: list[dict] = field(default_factory=list)

    def as_fields(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "source": FIELDS_SOURCE,
            "voucherNo": self.voucher_no,
            "voucherType": self.voucher_type,
            "voucherDate": self.voucher_date,
            "amounts": [str(a) for a in self.amounts],
            "summary": self.summary,
            "strictAmount": self.strict_amount,
            "method": self.method,
        }
        extra = {
            "docType": self.doc_type, "docNo": self.doc_no, "docDate": self.doc_date,
            "docAmount": None if self.doc_amount is None else str(self.doc_amount),
            "counterparty": self.counterparty, "reviewer": self.reviewer,
            "voucherAttachmentCount": self.voucher_attachment_count, "lines": self.lines,
        }
        out.update({k: v for k, v in extra.items() if v not in (None, "", [])})  # 旧字段原样，新字段有值才写
        return out

    @classmethod
    def from_fields(cls, fields: Any) -> "Recognized | None":
        """读分区缓存，并兼容旧的顶层字段。

        顺序：抽凭分区、函证替代程序分区、底稿页分区，然后旧的 extracted_fields 与顶层。
        抽凭分区按本模块字段名读；其他来源把单据号、日期、合计金额投影过来。
        凭证号、日期、金额都没有时返回 None。
        """
        if not isinstance(fields, dict):
            return None
        for view in iter_field_views(fields):
            rec = cls._from_sampling(view) or cls._from_other_document(view)
            if rec is not None:
                return rec
        return None

    @classmethod
    def _from_sampling(cls, fields: Any) -> "Recognized | None":
        if not isinstance(fields, dict) or fields.get("source") != FIELDS_SOURCE:
            return None
        out = cls(
            voucher_no=norm_text(fields.get("voucherNo")),
            voucher_type=norm_text(fields.get("voucherType")),
            voucher_date=norm_date(fields.get("voucherDate")),
            amounts=[a for a in (_dec(x) for x in fields.get("amounts") or []) if a is not None],
            summary=norm_text(fields.get("summary")),
            strict_amount=bool(fields.get("strictAmount")),
            method=norm_text(fields.get("method")),
            doc_type=norm_text(fields.get("docType")),
            doc_no=norm_text(fields.get("docNo")),
            doc_date=norm_date(fields.get("docDate")),
            doc_amount=_dec(fields.get("docAmount")),
            counterparty=norm_text(fields.get("counterparty")),
            reviewer=norm_text(fields.get("reviewer")),
            voucher_attachment_count=_count(fields.get("voucherAttachmentCount")),
            lines=[x for x in fields.get("lines") or [] if isinstance(x, dict)],
        )
        return out if (out.voucher_no or out.voucher_date or out.amounts) else None

    @classmethod
    def _from_other_document(cls, fields: Any) -> "Recognized | None":
        """函证替代程序 / 底稿页识别的单据字段。金额只认合计字段 ``amount``，0 不算。"""
        if not isinstance(fields, dict) or fields.get("source") not in (SOURCE_ALT_DOC, SOURCE_WORKPAPER_OCR):
            return None
        amount = _dec(fields.get("amount"))
        amounts = [amount] if amount not in (None, Decimal(0)) else []
        doc_no = norm_text(fields.get("doc_no"))
        doc_date = norm_date(fields.get("date"))
        out = cls(
            voucher_no=norm_text(fields.get("doc_no") or fields.get("voucherNo")),
            voucher_date=norm_date(fields.get("date") or fields.get("voucherDate")),
            amounts=amounts,
            summary=norm_text(fields.get("summary"))[:200],
            strict_amount=bool(amounts),
            method=str(fields.get("source")),
            # 这两个来源识别的都是原始单据（回单、发票、合同等），不是记账凭证
            doc_type=norm_text(fields.get("doc_type") or fields.get("documentType")),
            doc_no=doc_no,
            doc_date=doc_date,
            doc_amount=amounts[0] if amounts and (doc_no or doc_date) else None,
            counterparty=norm_text(fields.get("counterparty")),
        )
        return out if (out.voucher_no or out.voucher_date or out.amounts) else None


def _count(value: Any) -> int | None:
    """凭证上「附件 N 张」。0 或认不出都当没有（识别没写的金额 / 张数按约定填 0）。"""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _dec(value: Any) -> Decimal | None:
    if value in (None, "", False, True):
        return None
    try:
        return abs(Decimal(str(value).replace(",", "").replace("，", "").strip()))
    except (InvalidOperation, ValueError):
        return None


def from_llm(parsed: dict) -> Recognized:
    amounts = [a for a in (_dec(parsed.get(k)) for k in ("debitTotal", "creditTotal", "amount")) if a]
    return Recognized(
        voucher_no=norm_text(parsed.get("voucherNo")),
        voucher_type=norm_text(parsed.get("voucherType")),
        voucher_date=_valid_date(parsed.get("voucherDate")),
        amounts=sorted(set(amounts)),
        summary=norm_text(parsed.get("summary"))[:200],
        strict_amount=bool(amounts),
        method="llm",
    )


def from_text(text: str) -> Recognized:
    """规则解析（大模型不可用时）：凭证号、日期沿用凭证识别规则；金额收文中所有金额，只作参考。"""
    from app.services.wp_ocr_voucher_service import parse_voucher_from_text

    parsed = parse_voucher_from_text(text or "")
    amounts = {a for a in (_dec(m) for m in _AMOUNT.findall(text or "")) if a}
    return Recognized(
        voucher_no=norm_text(parsed.voucher_no),
        voucher_date=parsed.voucher_date.isoformat() if parsed.voucher_date else "",
        amounts=sorted(amounts),
        summary=norm_text(parsed.summary)[:200],
        strict_amount=False,
        method="rule",
    )


def _valid_date(value: Any) -> str:
    text = norm_date(value)
    return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else ""


def compare(rec: Recognized, vk: VoucherKey, ledger_amounts: list[Decimal]) -> dict[str, str]:
    out = {"voucher_no": UNDETERMINED, "voucher_date": UNDETERMINED, "amount": UNDETERMINED}
    got_no = recognized_no(rec.voucher_no)
    if got_no:
        out["voucher_no"] = CONSISTENT if got_no == norm_no(vk.voucher_no) else INCONSISTENT
    if rec.voucher_date:
        out["voucher_date"] = CONSISTENT if rec.voucher_date == vk.voucher_date else INCONSISTENT
    wanted = [abs(a) for a in ledger_amounts if a]
    # 金额只认合计栏（strict_amount）：规则回退收的是文中所有数字（单价、数量也在里面），只作参考，
    # 碰巧等于账面金额也不判一致（R9.2）
    if rec.strict_amount and rec.amounts and wanted:
        hit = any(abs(a - w) < Decimal("0.01") for a in rec.amounts for w in wanted)
        out["amount"] = CONSISTENT if hit else INCONSISTENT
    return out


def verdict(result: dict[str, str]) -> str:
    values = set(result.values())
    if INCONSISTENT in values:
        return INCONSISTENT
    if CONSISTENT in values:
        return CONSISTENT
    return UNDETERMINED


def describe(rec: Recognized, result: dict[str, str]) -> tuple[str, str]:
    """(识别内容, 与账面) 两段中文，写进抽凭表行。"""
    parts = []
    if rec.voucher_no:
        parts.append(f"凭证号 {rec.voucher_no}")
    if rec.voucher_date:
        parts.append(f"日期 {rec.voucher_date}")
    if rec.strict_amount and rec.amounts:
        parts.append("金额 " + "、".join(f"{a:,.2f}" for a in rec.amounts[:2]))
    elif rec.amounts:
        parts.append("金额未从合计栏识别，仅作参考")
    names = {"voucher_no": "凭证号", "voucher_date": "日期", "amount": "金额"}
    bad = [names[k] for k, v in result.items() if v == INCONSISTENT]
    overall = verdict(result)
    text = VERDICT_LABELS[overall] + (f"（{'、'.join(bad)}不符）" if bad else "")
    return "，".join(parts), text
