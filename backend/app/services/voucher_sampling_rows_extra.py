"""一键抽凭后补的行字段。只覆盖页面确有「一笔样本一行」读入函数的表。"""

from __future__ import annotations

from app.services.voucher_sampling_rows import (
    _asset_amount,
    _base_amounts,
    _counterpart_name,
    _counterpart_text,
    _meta,
    _party_name,
    _signed_amount,
    _text,
)

# 截止表（cutoff / k8_cutoff / l8_cutoff / d4_cutoff / e1_cutoff）金额按分录实际发生方取（贷方分录不写 0）；
# 及时、跨期、结论类字段留空，由页面按单据日期判定（spec voucher-sampling-subject-rules R4.11、R4.12）。
_STYLES = frozenset({
    "d5", "k5", "k8_amort", "k8_cutoff", "cutoff", "g1_deriv", "g7_sample", "e1_journal",
    "k3_voucher", "l8_cutoff", "d4_cutoff", "e1_cutoff",
})


def attach_k3_anchors(sample: dict, anchors: list) -> dict:
    """往来名称只命中一行时挂到那一行。命中多行或没有，就留空，页面标未对应。"""
    copied = dict(sample)
    name = _party_name(sample)
    hits = []
    for anchor in anchors:
        if not isinstance(anchor, dict) or not name:
            continue
        if str(anchor.get("counterparty") or "").strip() != name:
            continue
        row_id = str(anchor.get("rowId") or "").strip()
        if row_id:
            hits.append(row_id)
    copied["_target_row_id"] = hits[0] if len(hits) == 1 else ""
    copied["_target_name"] = name
    return copied


def build_extra_row(
    sample: dict,
    *,
    style: str,
    phase: str,
    batch_id: str | None,
    index: int,
) -> dict | None:
    if style not in _STYLES:
        return None
    fp = str(sample.get("line_fp") or "")
    debit, credit, _amount = _base_amounts(sample)
    date = str(sample.get("voucher_date") or "")
    no = str(sample.get("voucher_no") or "")
    summary = str(sample.get("summary") or "")
    code = str(sample.get("counterpart_account") or "")
    meta = _meta(sample, phase, batch_id, fp)
    row_id = f"batch-{index}-{fp or no or 'row'}"
    account = _text(sample, "account_code", "accountCode")
    account_name = _text(sample, "account_name", "accountName")
    if style == "d5":
        increase, decrease = debit, credit
        end_balance = increase - decrease
        item_name = _counterpart_name(sample) or code or summary
        return {
            "rowId": row_id, "category": "应收票据", "itemName": item_name,
            "priorUnadjusted": 0, "priorAje": 0, "priorRje": 0, "priorAudited": 0,
            "ociImpairment": 0, "periodIncrease": increase, "periodDecrease": decrease,
            "endBalance": end_balance, "entityReclass": 0, "endUnadjusted": end_balance,
            "endAje": 0, "endRje": 0, "endAudited": end_balance, "endOciImpairment": 0,
            "postRealized": 0, "eclStage": "", "remark": f"抽凭: {no}", "_gt": meta,
        }
    if style == "k5":
        notes = ["抽凭引擎回填，待结合律师意见判断败诉可能性"]
        if account_name:
            notes.append(f"科目：{account_name}")
        credit_amount = _asset_amount(sample, "credit")
        debit_amount = _asset_amount(sample, "debit")
        return {
            "rowId": row_id, "seqNo": index + 1,
            "caseName": summary or (f"抽凭 {no}" if no else "抽凭样本"),
            "amount": credit_amount or debit_amount, "stage": "", "lawyerOpinion": "",
            "lossLikelihood": "", "estimatedLoss": 0, "bookProvision": 0, "variance": 0,
            "varianceReason": "", "recognition": "", "shouldDisclose": False,
            "lawyerLetterRef": "", "ocrAttachment": "", "voucherRef": no,
            "voucherDate": date[:10], "remark": "；".join(notes), "_gt": meta,
        }
    if style == "k8_amort":
        voucher_index = " / ".join(part for part in (f"凭证 {no}" if no else "", date) if part)
        return {
            "rowKey": row_id, "projectName": summary or (f"凭证 {no}" if no else "抽凭样本"),
            "counterparty": _party_name(sample), "contractContent": summary,
            "contractAmount": 0, "invoiceParty": "", "paymentTerm": "", "paymentTime": "",
            "startDate": "", "endDate": "", "totalMonths": 0, "accrualMonths": 0,
            "accruedPL": 0, "bookedPL": 0, "diff": 0, "contractIndex": "",
            "voucherIndex": voucher_index, "conclusion": "", "ocrAttachment": "", "_gt": meta,
        }
    if style == "k8_cutoff":
        return {
            "rowKey": row_id, "index": index + 1, "voucherNo": no, "bookDate": date,
            "summary": summary, "amount": _signed_amount(sample),
            "sourceDate": "", "accountCode": account or "6601", "accountName": account_name,
            "sourceVoucherNo": "", "sourceAmount": 0, "businessContent": summary,
            "offsetAccount": _counterpart_text(sample), "isCross": None, "crossAmount": 0,
            "amountMismatch": False, "isTimely": None, "conclusion": "", "remark": "",
            "_gt": meta,
        }
    if style == "d4_cutoff":
        # D4-17 / D4-18 两页行字段相同：凭证侧填，发货单侧留给审计师追查，isCutoff 由页面按两侧日期判定
        return {
            "id": row_id, "voucherDate": date[:10], "voucherNo": no, "voucherProduct": summary,
            "voucherQty": "", "voucherAmount": _signed_amount(sample),
            "deliveryDate": "", "deliveryNo": "", "deliveryProduct": "", "deliveryQty": "",
            "deliveryAmount": 0, "isCutoff": None, "remark": "", "_gt": meta,
        }
    if style == "e1_cutoff":
        # E1-21 / E1-22 页面字段（useE1CutoffTest）。「是否跨期」页面按日期与资产负债表日现算、不落库；
        # 对方账户照页面截止取数面板取对方科目，取不到用摘要
        return {
            "id": row_id, "voucherNo": no, "date": date[:10], "amount": _signed_amount(sample),
            "counterparty": _counterpart_text(sample) or summary, "note": "", "_gt": meta,
        }
    if style == "cutoff":
        return {
            "recordDate": date, "voucherNo": no, "amount": _signed_amount(sample),
            "description": summary, "documentNo": "", "documentDate": "", "documentAmount": 0,
            "recordPeriod": date[:7] if len(date) >= 7 else "", "belongPeriod": "",
            "_gt": meta,
        }
    if style == "g1_deriv":
        detail = f"{account} {account_name}".strip()
        return {
            "id": row_id, "seq": index + 1, "date": date, "voucherNo": no,
            "businessContent": summary, "detailAccount": detail,
            "counterAccount": _counterpart_text(sample),
            "debitAmount": debit, "creditAmount": credit, "conclusion": "", "_gt": meta,
        }
    if style == "g7_sample":
        return {
            "id": row_id, "seq": index + 1, "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": _counterpart_text(sample),
            "debitAmount": debit, "creditAmount": credit, "conclusion": "", "remark": "",
            "source": "抽凭", "_gt": meta,
        }
    if style == "k3_voucher":
        return {
            "rowId": row_id, "targetRowId": str(sample.get("_target_row_id") or ""),
            "counterparty": str(sample.get("_target_name") or ""),
            "voucherDate": date[:10], "voucherNo": no, "summary": summary,
            "counterpartAccount": code,
            "counterpartAccountName": _counterpart_name(sample),
            "debitAmount": debit, "creditAmount": credit,
            "checkResult": "", "remark": "", "_gt": meta,
        }
    if style == "l8_cutoff":
        return {
            "voucherDate": date[:10], "voucherNo": no, "voucherContent": summary,
            "counterAccount": _counterpart_text(sample) or code,
            "voucherAmount": _signed_amount(sample),
            "paymentNo": "", "paymentDate": "", "paymentAmount": 0,
            "attributionPeriod": "",
            "bookingPeriod": date[:7] if len(date) >= 7 else "",
            "_gt": meta,
        }
    return {
        "id": row_id, "date": date, "voucherNo": no, "businessContent": summary,
        "counterAccount": code, "counterparty": "", "debit": debit, "credit": credit,
        "source": "抽凭", "_gt": meta,
    }
