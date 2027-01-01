"""一键抽凭各底稿的行字段。只构造行，不决定写进哪张表。"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

def _num(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError):
        return 0.0

def _meta(sample: dict, phase: str, batch_id: str | None, fp: str) -> dict:
    meta = {
        "vk": sample.get("voucher_key"),
        "lfp": fp or None,
        "ph": phase,
        "b": batch_id,
        "src": ["engine"],
        "pr": None,
        "cp": None,
    }
    why = str(sample.get("why") or "").strip()
    if why:  # 选取原因（key / mus / random / cutoff / full / walkthrough）；没有就不写，旧行不变
        meta["why"] = why
    return meta

def _base_amounts(sample: dict) -> tuple[float, float, float]:
    debit = _num(sample.get("debit_amount"))
    credit = _num(sample.get("credit_amount"))
    amount = max(abs(debit), abs(credit))
    return debit, credit, amount

def _present_amount(sample: dict, key: str) -> float | None:
    value = sample.get(key)
    if value in (None, ""):
        return None
    return _num(value)

def _asset_amount(sample: dict, prefer: str = "debit") -> float:
    """增加类或单栏表：优先栏有数（含 0）就用优先栏，没有才用另一栏。红字保持符号。"""
    debit = _present_amount(sample, "debit_amount")
    credit = _present_amount(sample, "credit_amount")
    first, second = (credit, debit) if prefer == "credit" else (debit, credit)
    if first is not None:
        return first
    return 0.0 if second is None else second

def _f2_amount(sample: dict, prefer_debit: bool) -> float:
    """F2 页面优先取正数；两边都不是正数时保留优先栏的符号，红字不再记成 0。"""
    debit = _num(sample.get("debit_amount"))
    credit = _num(sample.get("credit_amount"))
    first, second = (debit, credit) if prefer_debit else (credit, debit)
    if first > 0:
        return first
    if second > 0:
        return second
    return first or second

def _line_side(sample: dict) -> str:
    """与页面 sideTableOf 一致：只有贷方栏有数才进贷方表，其余进借方表。"""
    debit = _num(sample.get("debit_amount"))
    credit = _num(sample.get("credit_amount"))
    if credit != 0 and debit == 0:
        return "credit"
    return "debit"

_PARTY_AUX_TYPES = frozenset({"客户", "供应商", "往来单位"})

_PROJECT_NAME_BLOCK = ("长期待摊", "1801", "研发费用", "研发支出")

def _text(sample: dict, *keys: str) -> str:
    for key in keys:
        value = sample.get(key)
        if value in (None, ""):
            continue
        text = str(value).strip()
        if text:
            return text
    return ""

def _party_name(sample: dict) -> str:
    """往来名称。职员、歧义、缺维度都不填，避免把领用人写进客户或供应商。"""
    if sample.get("party_ambiguous") or sample.get("partyAmbiguous"):
        return ""
    aux = _text(sample, "party_aux_type", "partyAuxType")
    if aux not in _PARTY_AUX_TYPES:
        return ""
    return _text(sample, "party_name", "partyName")

def _account_category(sample: dict) -> str:
    """与页面 inferAccountCategory 一致：1001 现金，1012 其他货币资金，其余银行。"""
    code = _text(sample, "account_code", "accountCode")
    if code.startswith("1001"):
        return "cash"
    if code.startswith("1012"):
        return "other"
    return "bank"

def _project_name(sample: dict) -> str:
    """I3–I6 没有项目目录时用科目名称，总账名不当项目名。"""
    name = _text(sample, "account_name", "accountName")
    if not name or any(token in name for token in _PROJECT_NAME_BLOCK):
        return ""
    return name

def _asset_label(sample: dict, summary: str) -> str:
    """H3 资产名称优先往来名称。对方科目只是科目码或「多科目」时改回摘要。"""
    party = _party_name(sample)
    if party:
        return party
    name = _text(sample, "counterpart_account_name", "counterpartAccountName")
    codes = {
        _text(sample, "counterpart_account", "counterpartAccount"),
        _text(sample, "account_code", "accountCode"),
    }
    codes.discard("")
    if name and name not in codes:
        return name
    return summary


def _counterpart_name(sample: dict) -> str:
    """对方科目名称。和科目码相同（配不上，常写成「多科目」）时留空。"""
    code = _text(sample, "counterpart_account", "counterpartAccount")
    name = _text(sample, "counterpart_account_name", "counterpartAccountName")
    if name and name != code:
        return name
    return ""


def _counterpart_text(sample: dict) -> str:
    """单列对方科目：编码，名称不同时再接上。"""
    code = _text(sample, "counterpart_account", "counterpartAccount")
    name = _counterpart_name(sample)
    return f"{code} {name}".strip() if name else code


def _signed_amount(sample: dict) -> float:
    """页面 `debit || credit`：借方非 0 用借方，否则用贷方，红字保留符号。"""
    debit = _num(sample.get("debit_amount"))
    credit = _num(sample.get("credit_amount"))
    return debit or credit

def _unchecked_checks() -> dict:
    return {
        "check1OriginalComplete": None,
        "check2Authorization": None,
        "check3Accounting": None,
        "forceAbnormal": False,
        "isAbnormal": False,
        "abnormalDesc": "",
        "riskLevel": "",
        "source": "抽凭",
    }

def build_sample_row(sample: dict, *, style: str, phase: str, batch_id: str | None, index: int) -> dict:
    """一笔样本写成这张表的一行；`_gt.ch` 记内容字段短哈希，撤销 / 重抽据此认出用户改过的行。"""
    from app.services.voucher_sampling_row_state import stamp_content_digest

    row = build_row_unstamped(sample, style=style, phase=phase, batch_id=batch_id, index=index)
    return stamp_content_digest(row, style)


def build_row_unstamped(sample: dict, *, style: str, phase: str, batch_id: str | None, index: int) -> dict:
    from app.services.voucher_sampling_rows_extra import build_extra_row

    extra = build_extra_row(sample, style=style, phase=phase, batch_id=batch_id, index=index)
    if extra is not None:
        return extra
    fp = str(sample.get("line_fp") or "")
    debit, credit, amount = _base_amounts(sample)
    date = str(sample.get("voucher_date") or "")
    no = str(sample.get("voucher_no") or "")
    summary = str(sample.get("summary") or "")
    counterpart = str(sample.get("counterpart_account") or "")
    meta = _meta(sample, phase, batch_id, fp)
    row_id = f"batch-{index}-{fp or no or 'row'}"
    if style == "d1":
        return {
            "id": row_id, "seq": index + 1, "noteType": "", "noteNo": no,
            "drawer": "", "acceptor": "", "amount": debit or amount, "maturityDate": date,
            "existenceCheck": "", "accuracyCheck": "", "appropriatenessCheck": "",
            "attachmentId": "", "attachmentName": "", "ocrStatus": "none",
            "remark": summary, "indexRef": "", "voucherDate": date,
            "counterDetail": counterpart, "creditAmount": credit, "supportDoc": "",
            "check4": "", "check5": "", "isAbnormal": "", "_gt": meta,
        }
    if style == "d2":
        return {
            "rowId": row_id, "seq": index + 1, "customerName": _party_name(sample),
            "voucherDate": date, "voucherNo": no, "businessContent": summary,
            "counterpartAccount": counterpart, "counterpartDetail": "",
            "debitAmount": debit, "creditAmount": credit, "supportingDoc": "",
            "check1": "", "check2": "", "check3": "", "check4": "", "check5": "",
            "indexRef": "", "isAbnormal": "", "remark": "一键抽凭写入，核对项未测",
            "attachments": [], "source": "抽凭", "_gt": meta,
        }
    if style == "g1":
        return {
            "id": row_id, "seq": index + 1, "period": "current",
            "voucherDate": date, "voucherNo": no, "businessContent": summary,
            "debitAccount": "", "creditAccount": counterpart,
            "debitAmount": debit, "creditAmount": credit, "amount": amount,
            "supportingDocs": "",
            "check1DocsComplete": None, "check2VoucherMatch": None,
            "check3Accounting": None, "check4Period": None,
            "check5FairValue": None, "check6Approval": None,
            "isAbnormal": False, "_gt": meta,
        }
    if style == "f4":
        return {
            "rowId": row_id, "seq": index + 1, "attSlot": index + 1,
            "supplierName": _party_name(sample), "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart,
            "detailAccount": "", "amount": amount,
            "approvalDateNo": "", "approvalProper": "",
            "bankReceiptDate": "", "bankPayee": "", "bankAmount": 0,
            "receiptDateNo": "", "receiptProduct": "", "receiptUnit": "", "receiptQty": 0,
            "invoiceDateNo": "", "invoiceCounterparty": "", "invoiceAmount": 0,
            "otherEvidence": "", "indexNo": "", "isAbnormal": "", "issueDesc": "",
            "sampleSource": "抽凭", "_gt": meta,
        }
    if style == "f1_debit":
        return {
            "rowId": row_id, "supplierName": _party_name(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetailAccount": "",
            "debitAmount": debit, "approvalDateNo": "", "approvalOk": "",
            "bankPayment": "", "bankPayee": "", "bankAmount": 0,
            "contractName": "", "contractAmount": 0, "receiptDoc": "",
            "indexRef": "", "isAbnormal": "", "remark": "", "_gt": meta,
        }
    if style == "f1_credit":
        return {
            "rowId": row_id, "supplierName": _party_name(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetailAccount": "",
            "creditAmount": credit, "recvDateNo": "", "recvItemName": "", "recvUnit": "", "recvQty": "",
            "invoiceDateNo": "", "invoiceCounterparty": "", "invoiceAmount": 0,
            "indexRef": "", "isAbnormal": "", "remark": "", "_gt": meta,
        }
    if style == "g2_debit":
        return {
            "id": row_id, "seq": index + 1, "summary": summary, "counterAccount": counterpart,
            "amount": debit, "voucherDate": date, "voucherNo": no,
            "investTarget": "", "faceValue": 0, "rate": 0, "accruedDays": 0,
            "auditConclusion": "", "remark": "", "source": "抽凭",
            "check1DocsComplete": None, "check2VoucherMatch": None, "check3Accounting": None,
            "check4Period": None, "check5InterestCalc": None,
            "supportingDocs": "", "indexRef": "", "isAbnormal": False, "abnormalDesc": "",
            "_gt": meta,
        }
    if style == "g2_credit":
        return {
            "id": row_id, "seq": index + 1, "summary": summary, "counterAccount": counterpart,
            "amount": credit, "voucherDate": date, "voucherNo": no,
            "receivingBank": "", "receiptDate": "", "isOnTimeRecovery": "",
            "auditConclusion": "", "remark": "", "source": "抽凭",
            "check1DocsComplete": None, "check2VoucherMatch": None, "check3Accounting": None,
            "check4Period": None, "check5InterestCalc": None,
            "supportingDocs": "", "indexRef": "", "isAbnormal": False, "abnormalDesc": "",
            "_gt": meta,
        }
    if style == "g8":
        return {
            "rowId": row_id, "seq": index + 1, "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart,
            "debitAmount": debit, "creditAmount": credit, "attachment": "", "supportingDocDesc": "",
            "check4FairValueCorrect": None, "check5OCICorrect": None,
            "indexNo": "", "abnormalType": "none", "remark": "一键抽凭写入，核对项未测",
            **_unchecked_checks(), "_gt": meta,
        }
    if style == "g9":
        return {
            "rowId": row_id, "seq": index + 1, "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart,
            "debitAmount": debit, "creditAmount": credit, "attachmentRef": "", "supportDoc": "",
            "checkOriginal": None, "checkAuthorized": None, "checkAccounting": None,
            "checkClassification": None, "checkFairValue": None, "checkImpairment": None,
            "indexRef": "", "isAbnormal": False, "forceAbnormal": False, "abnormalType": "none",
            "abnormalDesc": "", "riskLevel": "", "suggestion": "", "remark": "一键抽凭写入，核对项未测",
            "source": "抽凭", "_gt": meta,
        }
    if style == "g11":
        return {
            "id": row_id, "seq": index + 1, "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetail": "",
            "creditAmount": credit - debit, "attachment": None, "supportingDocDesc": "",
            "check1": None, "check2": None, "check3": None, "check4": None, "check5": None,
            "indexNo": "", "isAbnormal": False, "forceAbnormal": False, "abnormalDesc": "",
            "riskLevel": "", "remark": "", "source": "抽凭", "_gt": meta,
        }
    if style == "g12":
        return {
            "rowId": row_id, "seq": index + 1, "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "hedgeRelationId": "", "counterAccount": counterpart,
            "debitAmount": debit, "creditAmount": credit, "attachment": "", "supportingDocDesc": "",
            "check4HedgeDesignation": None, "check5HedgeAccounting": None, "check6FVValuation": None,
            "indexNo": "", "abnormalDesc": "", "remark": "一键抽凭写入，核对项未测",
            **_unchecked_checks(), "_gt": meta,
        }
    if style == "d3":
        return {
            "rowId": row_id, "customerName": _party_name(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetailAccount": "",
            "debitAmount": debit, "creditAmount": credit, "supportingDoc": "",
            "checkItems": [False, False, False, False, False], "indexRef": "",
            "isAbnormal": "", "remark": "", "source": "抽凭", "_gt": meta,
        }
    if style == "h4_add":
        return {
            "rowId": row_id, "seq": index + 1, "name": (summary or "抽凭样本")[:40],
            "voucherDate": date, "voucherNo": no, "businessContent": summary,
            "oppositeAccount": counterpart, "oppositeDetail": "", "amount": _asset_amount(sample),
            "voucherResult": "已抽凭", "isAbnormal": "", "conclusion": "",
            "checks": {"check1": False, "check2": False, "check3": False, "check4": False, "check5": False},
            "_gt": meta,
        }
    if style == "h4_dec":
        cost = _asset_amount(sample, "credit")
        return {
            "rowId": row_id, "seq": index + 1, "name": (summary or "抽凭样本")[:40],
            "voucherNo": no, "disposalDate": date, "oppositeAccount": counterpart,
            "originalCost": cost, "amount": cost, "voucherResult": "已抽凭",
            "isAbnormal": "", "conclusion": "", "_gt": meta,
        }
    if style == "i2_staff":
        note = " / ".join(part for part in (f"凭证 {no}" if no else "", date, summary) if part)
        return {
            "rowId": row_id, "staffName": summary or no, "remark": note,
            "suggestedConclusion": "待核实", "conclusion": "待核实", "_gt": meta,
        }
    if style == "i2_hours":
        ref = " / ".join(part for part in (f"凭证 {no}" if no else "", date) if part)
        return {
            "rowId": row_id, "staffName": summary or no, "projectName": "",
            "salaryAccrual": _asset_amount(sample), "attachmentIndex": ref,
            "suggestedConclusion": "待核实", "conclusion": "待核实", "_gt": meta,
        }
    if style == "targeted":
        return {
            "rowId": row_id, "projectName": _project_name(sample), "voucherDate": date, "voucherNo": no,
            "businessDesc": summary, "counterpartAccount": counterpart, "counterpartDetail": "",
            "debitAmount": debit, "creditAmount": credit, "supportingDocs": "",
            "check1": "", "check2": "", "check3": "", "check4": "", "check5": "",
            "indexRef": "", "isAbnormal": "", "remark": "", "isSpecific": False, "selectionReason": "",
            "_gt": meta,
        }
    if style == "f2_purchase":
        return {
            "id": row_id, "seq": index + 1, "party": _party_name(sample), "invCategory": "",
            "voucherNo": no, "businessContent": summary, "itemName": summary, "unit": "", "qty": 0,
            "amount": _f2_amount(sample, True), "counterpartAccount": counterpart, "counterpartDetail": "",
            "recvDateNo": "", "recvQty": 0, "inspectDateNo": "", "logisticsDateNo": "",
            "logisticsProvider": "", "invoiceQty": 0, "invoiceDateNo": "", "invoiceParty": "",
            "invoiceAmount": 0, "indexRef": "", "isAbnormal": False, "abnormalOverride": None,
            "remark": "", "sampleSource": "抽凭", "_gt": meta,
        }
    if style == "f2_material":
        return {
            "id": row_id, "seq": index + 1, "party": _party_name(sample), "voucherNo": no,
            "businessContent": summary, "itemName": summary, "unit": "", "qty": 0,
            "amount": _f2_amount(sample, False), "counterpartAccount": counterpart, "counterpartDetail": "",
            "docDateNo": "", "docQty": 0, "indexRef": "", "isAbnormal": False, "abnormalOverride": None,
            "remark": "", "sampleSource": "抽凭", "_gt": meta,
        }
    if style == "f5":
        return {
            "id": row_id, "date": date, "voucherNo": no, "itemContent": summary,
            "debitAmount": debit, "creditAmount": credit, "adjustmentReason": "", "reasonAdequate": "",
            "_gt": meta,
        }
    if style == "g10":
        return {
            "id": row_id, "seq": index + 1, "periodScope": "current", "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "debitAmount": debit, "creditAmount": credit,
            "attachment": None, "supportingDocDesc": "",
            "check1OriginalComplete": None, "check2Authorization": None, "check3Accounting": None,
            "check4InitialCost": None, "check5Interest": None, "check6FairValueCorrect": None,
            "indexNo": "", "isAbnormal": False, "abnormalDesc": "", "riskLevel": "",
            "remark": "", "source": "抽凭", "_gt": meta,
        }
    if style == "h2_add":
        return {
            "rowId": row_id, "seq": index + 1, "name": summary, "date": date, "voucherNo": no,
            "summary": summary, "amount": _asset_amount(sample), "additionMethod": "", "category": "",
            "samplingStatus": "待检查", "auditConclusion": "", "remark": "", "_gt": meta,
        }
    if style == "h2_dec":
        return {
            "rowId": row_id, "seq": index + 1, "name": summary, "decreaseDate": date, "voucherNo": no,
            "decreaseType": "", "transferToFaAmount": 0,
            "otherDecreaseAmount": _asset_amount(sample, "credit"), "samplingStatus": "待检查", "isAbnormal": "", "auditConclusion": "",
            "remark": "", "_gt": meta,
        }
    if style == "h3_cost":
        return {
            "rowId": row_id, "seq": index + 1, "assetName": _asset_label(sample, summary), "date": date, "voucherNo": no,
            "creditAccount": counterpart, "originalCost": _asset_amount(sample),
            "isAbnormal": "", "remark": "来源:抽凭", "_gt": meta,
        }
    if style == "h3_fair":
        amount = _asset_amount(sample)
        return {
            "rowId": row_id, "seq": index + 1, "assetName": _asset_label(sample, summary), "date": date, "voucherNo": no,
            "creditAccount": counterpart, "fairValue": amount, "endBalance": amount,
            "isAbnormal": "", "remark": "来源:抽凭", "_gt": meta,
        }
    if style == "h5_add":
        return {
            "rowId": row_id, "seq": index + 1, "assetName": (summary or "抽凭样本")[:80],
            "amount": _asset_amount(sample), "voucherNo": no, "voucherResult": "已抽凭",
            "isCapitalized": False, "conclusion": "", "remark": "一键抽凭写入，核对项未测", "_gt": meta,
        }
    if style == "h5_dec":
        return {
            "rowId": row_id, "seq": index + 1, "assetName": (summary or "抽凭样本")[:80],
            "voucherNo": no, "disposalDate": date, "originalCost": _asset_amount(sample, "credit"),
            "voucherResult": "已抽凭", "conclusion": "", "remark": "一键抽凭写入，核对项未测", "_gt": meta,
        }
    if style == "h6":
        row = {
            "rowId": row_id, "assetName": (summary or "抽凭样本")[:80], "voucherNo": no, "date": date,
            "counterpartAccount": counterpart, "isAbnormal": False, "_gt": meta,
        }
        if _line_side(sample) == "credit":
            row.update({"clearingIncome": credit, "toDisposalGain": credit, "endingBalance": 0,
                        "originalCost": 0})
        else:
            row.update({"originalCost": debit or credit, "endingBalance": debit or credit,
                        "clearingIncome": 0, "toDisposalGain": 0})
        return row
    if style == "i1_dec":
        return {
            "rowId": row_id, "name": (summary or "处置项")[:80], "counterpartAccount": counterpart,
            "disposalMethod": "", "voucherDate": date, "voucherNo": no, "disposalDate": date,
            "originalCost": _asset_amount(sample, "credit"), "conclusion": "", "remark": "",
            "_gt": meta,
        }
    if style == "k10":
        label = summary or (f"凭证 {no}" if no else "抽样凭证")
        return {
            "rowKey": row_id, "checkItem": label, "checkAmount": _asset_amount(sample, "credit"),
            "classification": "其他收益", "classificationCorrect": "不适用", "conditionMet": "不适用",
            "overallStatus": "不适用", "remark": f"抽凭：{no}" if no else "", "isEditable": True,
            "_gt": meta,
        }
    if style == "k12":
        return {
            "rowKey": row_id, "incomeSource": summary or "抽凭样本", "date": date, "voucherNo": no,
            "businessContent": summary, "offsetAccount": counterpart, "offsetSubAccount": "",
            "creditAmount": _asset_amount(sample, "credit"),
            "checks": [False, False, False, False, False], "abnormal": False,
            "indexNo": "", "remark": "一键抽凭写入，核对项未测", "ocrAttachment": "",
            "_gt": meta,
        }
    if style == "k13":
        return {
            "rowKey": row_id, "expenseItem": summary or "抽凭样本", "date": date, "voucherNo": no,
            "businessContent": summary, "offsetAccount": counterpart, "offsetSubAccount": "",
            "debitAmount": _asset_amount(sample), "supportingDoc": "",
            "checks": [False, False, False, False, False], "abnormal": False,
            "indexNo": "", "remark": "一键抽凭写入，核对项未测", "ocrAttachment": "",
            "_gt": meta,
        }
    if style == "l2":
        return {
            "rowId": row_id, "date": date, "voucherNo": no, "businessContent": summary,
            "counterAccount": counterpart, "counterSubAccount": "",
            "debitAmount": debit, "creditAmount": credit, "supportingDoc": "",
            "check1": False, "check2": False, "check3": False, "check4": False, "check5": False,
            "indexNo": "", "abnormal": False, "remark": "一键抽凭写入，核对项未测", "_gt": meta,
        }
    if style == "h1":
        return {
            "rowId": row_id, "seq": index + 1, "category": "", "name": summary or "抽样项",
            "assetNo": "", "acquisitionDate": date, "additionMethod": "", "voucherNo": no,
            "counterpartAccount": counterpart, "originalCost": _asset_amount(sample),
            "accDep": 0, "impairment": 0, "netValue": 0,
            "acceptanceRef": "", "acceptanceDate": "", "contractRef": "", "contractParty": "",
            "contractAmount": 0, "invoiceRef": "", "invoiceParty": "", "invoiceAmount": 0,
            "paymentRef": "", "paymentAmount": 0, "capitalizationBasis": "", "expenseOrCapital": "",
            "accountCode": "", "depStartDate": "", "isProvisional": "", "methodChecks": {},
            "attachmentUrl": "", "ocrResult": "", "isRelatedParty": "", "relatedPartyName": "",
            "isAbnormal": "", "checkResult": "", "conclusion": "", "remark": "一键抽凭写入，核对项未测",
            "indexRef": "", "voucherSampleId": no, "_gt": meta,
        }
    if style == "i1":
        return {
            "rowId": row_id, "name": (summary or "抽样项")[:80], "acquisitionMethod": "",
            "entryAmount": _asset_amount(sample), "entryDate": date, "voucherNo": no,
            "counterparty": counterpart,
            "purchaseContractComplete": "", "purchasePaymentApproved": "", "purchaseEntryCorrect": "",
            "invoiceAmountExTax": 0, "inputVat": 0, "vatSplitOk": "",
            "investApproval": "", "investProcedureComplete": "", "investPriceFair": "",
            "financeBookAmount": 0, "financeEffectiveRate": 0, "financeCost": 0, "financeEntryCorrect": "",
            "comboAmount": 0, "comboRecognitionMet": "", "comboPpaIndex": "",
            "otherMethod": "", "otherCompliant": "", "isRelatedParty": "", "relatedPartyName": "",
            "fundOccupationRisk": "", "remark": "一键抽凭写入，核对项未测",
            "attachmentUrl": "", "ocrResult": "", "checkConclusion": "", "voucherSampleId": no,
            "_gt": meta,
        }
    if style == "e1_debit":
        return {
            "id": row_id, "accountCategory": _account_category(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetail": "",
            "debitAmount": debit, "receiptDate": "", "receiptPayer": "", "receiptAmount": 0,
            "contractDate": "", "contractParty": "", "contractAmount": 0, "settlementMethod": "",
            "acceptanceDateNo": "", "acceptor": "", "otherSupportDocs": "",
            "indexNo": "", "isAbnormal": "", "note": "", "source": "抽凭", "_gt": meta,
        }
    if style == "e1_credit":
        return {
            "id": row_id, "accountCategory": _account_category(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetail": "",
            "creditAmount": credit, "receiptDate": "", "receiptPayee": "", "receiptAmount": 0,
            "approvalDateNo": "", "paymentMethod": "", "isProperlyApproved": "",
            "contractDate": "", "contractParty": "", "contractAmount": 0, "settlementMethod": "",
            "acceptanceDateNo": "", "acceptor": "", "otherSupportDocs": "",
            "indexNo": "", "isAbnormal": "", "note": "", "source": "抽凭", "_gt": meta,
        }
    detail = _counterpart_name(sample)
    account_name = _text(sample, "account_name", "accountName")
    if style == "d7":
        return {
            "rowId": row_id, "customerName": _party_name(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetail": detail,
            "debitAmount": debit, "creditAmount": credit, "supportDocs": "",
            "checkItems": [False, False, False, False, False], "indexRef": "",
            "isAbnormal": False, "remark": "", "_gt": meta,
        }
    if style == "d7_post":
        return {
            "rowId": row_id, "customerName": _party_name(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetail": detail,
            "debitAmount": debit, "supportDocs": "",
            "checkItems": [False, False, False, False, False], "indexRef": "",
            "isAbnormal": False, "remark": "", "_gt": meta,
        }
    if style == "f2_56":
        return {
            "id": row_id, "projectName": summary or account_name, "accountDetail": account_name or "1410 合同履约成本",
            "voucherNo": no, "businessContent": summary, "offsetAccount": _counterpart_text(sample), "offsetProject": "",
            "voucherAmount": _signed_amount(sample), "contractDateNo": "", "contractTerms": "",
            "receiptProductName": "", "receiptAmount": 0, "logisticsQty": 0, "logisticsDateNo": "",
            "logisticsProductName": "", "logisticsProvider": "", "allocQty": 0, "allocMonth": date,
            "allocAmount": 0, "allocBasis": "", "indexRef": "抽凭", "isAbnormal": "", "issueDesc": "", "_gt": meta,
        }
    if style == "g3_sub":
        return {
            "id": row_id, "seq": index + 1, "investeeName": account_name, "voucherDate": date, "voucherNo": no,
            "summary": summary, "counterAccount": counterpart, "counterDetailAccount": detail,
            "debitAmount": debit, "creditAmount": credit, "amount": _signed_amount(sample),
            "samplingSource": "抽凭", "supportingDocs": "",
            "check1": "", "check2": "", "check3": "", "check4": "", "check5": "",
            "indexNo": "", "isAbnormal": "", "abnormalNote": "", "_gt": meta,
        }
    if style == "g6":
        return {
            "id": row_id, "seq": index + 1,
            "period": "post" if sample.get("_row_period") == "post" else "occurrence",
            "date": date, "voucherNo": no, "businessContent": summary, "businessType": "",
            "counterAccount": counterpart, "detailAccount": detail or account_name,
            "debitAmount": debit, "creditAmount": credit, "supportingDoc": "",
            "checkOriginal": "", "checkAuthorized": "", "checkAccounting": "",
            "checkInitialCost": "", "checkInterest": "", "checkFairValue": "",
            "indexRef": "", "isAbnormal": False, "manualAbnormal": False, "abnormalNote": "",
            "riskLevel": "", "suggestion": "", "remark": "", "source": "抽凭",
            "selectionReason": "", "samplingMethod": "", "selectionCategory": "", "sourceId": fp, "_gt": meta,
        }
    if style == "g7":
        return {
            "id": row_id, "seq": index + 1, "voucherDate": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": _counterpart_text(sample),
            "debitAmount": debit, "creditAmount": credit, "attachment": "", "supportingDoc": "",
            "check1Original": False, "check2Authorization": False, "check3Accounting": False,
            "check4Amount": False, "check5Classification": False, "check6InvestmentIncome": False,
            "indexRef": "", "isAbnormal": False, "abnormalNote": "", "riskLevel": "", "remark": "",
            "source": "抽凭", "_gt": meta,
        }
    if style == "h8":
        return {
            "rowId": row_id, "assetName": (summary or "抽凭样本")[:80], "voucherNo": no, "reductionDate": date,
            "oppositeAccount": _counterpart_text(sample), "reductionMethod": "", "rouCost": _asset_amount(sample, "credit"),
            "checks": {"check1": False, "check2": False, "check3": False, "check4": False, "check5": False},
            "isAbnormal": "", "remark": "", "_gt": meta,
        }
    if style == "h10":
        ref = " / ".join(part for part in (f"凭证 {no}" if no else "", date) if part)
        return {
            "id": row_id, "seq": index + 1, "detailRowId": "", "assetName": summary or "抽凭样本",
            "approvalProcess": "", "appraisalBasis": "", "pricingReasonableness": "", "taxTreatment": "",
            "accountingTiming": "", "revenueRecognition": "", "expenseAllocation": "", "relatedParty": "",
            "auditConclusion": "", "remark": "", "voucherRef": ref, "_gt": meta,
        }
    if style == "i2_material":
        return {
            "rowId": row_id, "projectName": "", "voucherNo": no, "businessDesc": summary,
            "inventoryName": "", "unit": "", "quantity": 0, "debitAmount": _asset_amount(sample),
            "counterpartAccount": counterpart, "counterpartDetail": detail,
            "slipDateNo": "", "recipient": "", "recipientDept": "", "slipProject": "", "slipQty": 0,
            "indexRef": "", "isAbnormal": "", "conclusion": "", "remark": "", "_gt": meta,
        }
    if style == "i2_outsource":
        return {
            "rowId": row_id, "projectName": account_name, "entrustedParty": _party_name(sample),
            "voucherDate": date, "voucherNo": no, "businessDesc": summary, "amount": _asset_amount(sample),
            "outsourceReason": "", "contractDate": "", "contractNo": "", "rdContent": "",
            "isAbnormal": "", "indexRef": "", "conclusion": "", "remark": "", "_gt": meta,
        }
    if style == "i2_targeted":
        return {
            "rowId": row_id, "projectName": account_name, "voucherDate": date, "voucherNo": no,
            "businessDesc": summary, "counterpartAccount": counterpart, "counterpartDetail": detail,
            "debitAmount": debit, "creditAmount": credit, "supportingDocs": "",
            "check1": "", "check2": "", "check3": "", "check4": "", "check5": "",
            "indexRef": "", "isAbnormal": "", "remark": "", "isSpecific": False, "selectionReason": "",
            "_gt": meta,
        }
    if style == "d4_walk":
        amount = credit or debit
        other = ""
        if counterpart:
            other = f"对方科目：{counterpart}" + (f" {detail}" if detail else "")
        return {
            "id": row_id, "indexNo": "", "label": no or summary or "抽样凭证",
            "voucher": {
                "month": "", "customerName": "", "date": date, "number": no,
                "productName": "", "quantity": "", "amount": amount, "accountingDate": "",
            },
            "contract": {"date": "", "number": "", "productName": "", "amount": 0, "approver": "", "confirmor": ""},
            "delivery": {"date": "", "number": "", "productName": "", "quantity": "", "amount": 0, "warehouseKeeper": "", "shippingApprover": ""},
            "shipping": {"date": "", "number": "", "productName": "", "quantity": "", "amount": 0, "company": "", "address": ""},
            "receipt": {"date": "", "productName": "", "quantity": "", "amount": 0, "signer": "", "sealType": "", "sealEntity": ""},
            "invoice": {"date": "", "number": "", "productName": "", "quantity": "", "amount": 0},
            "other": {"description": other, "indexNo": "", "anomalyNote": ""},
            "consistencyScore": 0, "consistencyDetails": None, "conclusion": "", "isAnomalous": False,
            "_gt": meta,
        }
    if style == "g4":
        return {
            "id": row_id, "seq": index + 1,
            "section": "credit" if _line_side(sample) == "credit" else "debit",
            "date": date, "voucherNo": no, "businessContent": summary,
            "counterAccount": counterpart, "detailAccount": detail or account_name,
            "debitAmount": debit, "creditAmount": credit, "attachment": None, "supportingDocDesc": "",
            "checkOriginalComplete": False, "checkAuthorized": False, "checkAccountingCorrect": False,
            "checkInitialCostCorrect": False, "checkInterestCorrect": False, "checkImpairmentCorrect": False,
            "indexRef": "", "isAbnormal": True, "abnormalNote": "", "remark": "", "_gt": meta,
        }
    if style == "d6":
        return {
            "rowId": row_id, "customerName": _party_name(sample), "date": date, "voucherNo": no,
            "businessContent": summary, "counterAccount": counterpart, "counterDetail": detail,
            "debitAmount": debit, "creditAmount": credit, "supportDoc": "",
            "check1": "", "check2": "", "check3": "", "check4": "", "check5": "",
            "indexRef": "", "isAbnormal": "否", "remark": "", "_gt": meta,
        }
    if style == "h1_dec":
        return {
            "rowId": row_id, "seq": index + 1, "category": "", "name": summary or "处置项",
            "assetNo": "", "disposalMethod": "", "disposalDate": date, "voucherNo": no,
            "counterpartAccount": counterpart, "originalCost": _asset_amount(sample, "credit"),
            "accDep": 0, "impairment": 0, "netValue": 0, "disposalCost": 0, "disposalIncome": 0,
            "disposalGainLoss": 0, "isRelatedParty": "N", "checkResult": "", "isAbnormal": "N",
            "conclusion": "", "remark": "", "indexRef": "", "voucherSampleId": no, "_gt": meta,
        }
    return {
        "id": row_id, "debtorName": _party_name(sample), "date": date, "voucherNo": no,
        "businessContent": summary, "offsetAccount": counterpart, "offsetSubAccount": "",
        "debitAmount": debit, "creditAmount": credit, "supportingDoc": "",
        "checks": [False, False, False, False, False], "indexNo": "", "abnormal": False,
        "remark": "一键抽凭写入，核对项未测", "_gt": meta,
    }
