"""一张凭证全部附件的识别结果 → 核对项判据输入（spec voucher-evidence-recognition-ai R8.1~R8.3）。

``voucher_check_criteria`` 的判据读这些键：``document_date`` / ``documents`` / ``reviewer`` /
``voucher_attachment_count`` / ``lines`` / ``totals`` / ``voucher_date``。

单据日期只取非记账凭证的单据。原先拿凭证自己的日期当单据日期，截止判据把凭证和自己比，恒判「同一期间」。
"""

from __future__ import annotations

from typing import Any, Iterable

VOUCHER = "voucher"


def _is_document(rec: Any) -> bool:
    """有单据号码 / 日期 / 金额、且没标成记账凭证的识别结果，算一张原始单据。"""
    if getattr(rec, "doc_type", "") == VOUCHER:
        return False
    return bool(getattr(rec, "doc_no", "") or getattr(rec, "doc_date", "") or getattr(rec, "doc_amount", None) is not None)


def criteria_input(recs: Iterable[Any]) -> dict[str, Any]:
    items = [rec for rec in recs if rec is not None]
    documents = [rec for rec in items if _is_document(rec)]
    vouchers = [rec for rec in items if not _is_document(rec)]
    out: dict[str, Any] = {
        "voucher_date": next((r.voucher_date for r in vouchers if r.voucher_date), "")
        or next((r.voucher_date for r in items if r.voucher_date), ""),
        "document_date": next((r.doc_date for r in documents if r.doc_date), ""),
        "strict_amount": any(r.strict_amount for r in items),
    }
    totals = [str(a) for r in items if r.strict_amount for a in r.amounts]
    if totals:
        out["totals"] = sorted(set(totals))
    if documents:
        # 只上传了记账凭证时不给单据清单：判据回「无法判断」，不说成「附件里没有发票」
        out["documents"] = [{
            "type": r.doc_type, "number": r.doc_no, "date": r.doc_date,
            "amount": None if r.doc_amount is None else str(r.doc_amount), "counterparty": r.counterparty,
        } for r in documents]
    reviewer = next((r.reviewer for r in vouchers if r.reviewer), "")
    if reviewer:
        out["reviewer"] = reviewer
    count = next((r.voucher_attachment_count for r in vouchers if r.voucher_attachment_count), None)
    if count:
        out["voucher_attachment_count"] = count
    lines = [line for r in vouchers for line in r.lines]
    if lines:
        out["lines"] = lines
    return out


# ─── 截止表单据侧「填入」建议（R8.4，ADR-11）──────────────────────────────────

FILL = "fill"
_FROM_KEYS = {"date": "date", "number": "number", "amount": "amount"}
_FROM_LABEL = {"date": "日期", "number": "号码", "amount": "金额"}
_TYPE_LABEL = {"shipping": "发货单", "invoice": "发票", "bank_receipt": "银行回单", "contract": "合同",
               "statement": "对账单", "": "单据"}


def fill_specs(row_style: str) -> dict[str, dict]:
    from app.services.voucher_check_criteria import load_criteria_map

    spec = (load_criteria_map().get("fills") or {}).get(row_style)
    if not isinstance(spec, dict):
        return {}
    out = {}
    for field, item in spec.items():
        if field.startswith("_"):
            continue
        if not isinstance(item, dict) or item.get("from") not in _FROM_KEYS or not isinstance(item.get("types"), list):
            raise ValueError(f"fills 里的 {row_style}.{field} 配置无效")
        out[field] = item
    return out


def build_fill_suggestions(row_style: str, recognized: dict, *, at: str) -> dict[str, dict]:
    """``{单据侧字段: {v: "fill", value, why, at}}``。取第一张类型对得上、且这一项有值的单据。"""
    docs = [d for d in recognized.get("documents") or [] if isinstance(d, dict)]
    out: dict[str, dict] = {}
    for field, spec in fill_specs(row_style).items():
        key = _FROM_KEYS[spec["from"]]
        doc = next((d for d in docs if (d.get("type") or "") in spec["types"] and d.get(key) not in (None, "")), None)
        if doc is None:
            continue
        label = _TYPE_LABEL.get(doc.get("type") or "", "单据")
        out[field] = {"v": FILL, "value": str(doc[key]), "why": f"识别出{label}{_FROM_LABEL[spec['from']]}：{doc[key]}", "at": at}
    return out


def _is_blank(value: Any) -> bool:
    return value in (None, "") or (isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0)


def fill_value(row: dict, field: str, suggestion: dict, row_style: str) -> Any:
    """人点「填入」：字段已登记、目前为空才写。返回写入的值；不能写时抛 ``NotAdoptable``。"""
    from app.services.voucher_check_criteria import NotAdoptable

    spec = fill_specs(row_style).get(field)
    if spec is None:
        raise NotAdoptable("该字段不是本表登记的单据侧字段，请在页面上手工填写")
    if not _is_blank(row.get(field)):
        raise NotAdoptable("该字段已有值，不覆盖")
    raw = str(suggestion.get("value") or "").strip()
    if not raw:
        raise NotAdoptable("建议里没有值")
    if spec["from"] == "amount":
        try:
            value: Any = float(raw.replace(",", ""))
        except ValueError as exc:
            raise NotAdoptable("建议金额无效") from exc
    else:
        value = raw
    row[field] = value
    return value
