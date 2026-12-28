"""项目级一键抽凭：按各科目抽凭表自己的存法写入样本。

核对项一律不勾，不写审计结论。已核对或填了支持性文件的行不删。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.voucher_sampling_ledger_rows import is_checked
from app.services.voucher_sampling_rows import _line_side, build_sample_row

# shape: occurrence = {occurrenceRows: [...]} ；array = JSON 数组 ；e1_pack = 借贷分行的大额检查包
# row_style 决定行字段，和对应底稿的读入函数对齐。side 只把纯贷方分录送进贷方表，其余进借方表。
# post_key 是同一份 JSON 里的期后数组（G5 为 postPeriodRows，K1/K3/K5 为 postCollectionRows）。
# K2/K4/K7/K8-8/K9-8/M1/M2/N2 页面没有期后段，不写期后数组（写了页面看不到）。
# 有资产负债表日才按日期拆开；没有就不拆，全部进本期。
# J1 期后支付是另一条目，不写进主包。主包的 postCollectionRows 是借方发放，用 debit_key。
# K3 抽凭明细挂到已有往来行；对不上就留空，页面标未对应，不新造往来行。
# 截止测试的单据到账（I2-14 / I6-6 / K8-7）单据侧留空，和页面在那张表上抽凭一样。
# L8-5 按行号拆开存。期前是资产负债表日及之前，期后是更晚的凭证。
# 不接入：K10-5 应收补助检查没有凭证回填，页面只在 K10-6 把样本写成检查行。
# D3 期后表只收凭证日期晚于资产负债表日的分录。I2 人员行不写认定结论，缺省「待核实」。
@dataclass(frozen=True, slots=True)
class BatchTarget:
    wp_code: str
    item_id: str
    shape: str
    row_style: str
    sheet_name: str
    mirror_conclusion: bool = False
    side: str = ""
    period: str = ""
    post_key: str = ""
    debit_key: str = ""
    anchor_item: str = ""
    index_prefix: str = ""


BATCH_TARGETS: tuple[BatchTarget, ...] = (
    BatchTarget("D1", "D1-sampling-vouching-rows", "array", "d1", "凭证核对"),
    BatchTarget("D2", "D2-vc-current-rows", "array", "d2", "本期凭证检查", period="current"),
    BatchTarget("D2", "D2-vc-post-rows", "array", "d2", "期后凭证检查", period="post"),
    BatchTarget("D3", "D3-vc-current-rows", "array", "d3", "本期凭证检查", period="current"),
    BatchTarget("D3", "D3-vc-post-rows", "array", "d3", "期后结转检查", period="post"),
    BatchTarget("D4", "D4-14-transactions", "array", "d4_walk", "穿行测试"),
    BatchTarget("D5", "D5-2-rows", "array", "d5", "应收票据明细"),
    BatchTarget("D6", "D6-6-block1-rows", "array", "d6", "本期检查", period="current"),
    BatchTarget("D6", "D6-6-block2-rows", "array", "d6", "期后检查", period="post"),
    BatchTarget("E1", "E1-largecheck-pack", "e1_pack", "e1", "大额检查"),
    BatchTarget("E1", "E1-bank-flow-pack", "e1_journal", "e1_journal", "银行日记账"),
    BatchTarget("F1", "F1-vc-current-rows", "array", "f1_debit", "借方发生额检查", side="debit"),
    BatchTarget("F1", "F1-vc-credit-rows", "array", "f1_credit", "贷方发生额检查", side="credit", period="current"),
    BatchTarget("F1", "F1-vc-post-rows", "array", "f1_credit", "期后贷方检查", side="credit", period="post"),
    BatchTarget("F2", "F2-33-rows", "array", "f2_purchase", "采购入库检查"),
    BatchTarget("F2", "F2-34-rows", "array", "f2_material", "材料领用检查"),
    BatchTarget("F2", "F2-56-rows", "sample_pack", "f2_56", "合同履约成本检查"),
    BatchTarget("F5", "F5-8-rows", "array", "f5", "重大调整核查"),
    BatchTarget("F3", "F3-7-debit-rows", "array", "f4", "借方凭证检查", side="debit", period="current"),
    BatchTarget("F3", "F3-7-credit-rows", "array", "f4", "贷方凭证检查", side="credit"),
    BatchTarget("F3", "F3-7-subsequent-rows", "array", "f4", "日后借方检查", side="debit", period="post"),
    BatchTarget("F4", "F4-8-debit-rows", "array", "f4", "借方凭证检查", side="debit"),
    BatchTarget("F4", "F4-8-credit-rows", "array", "f4", "贷方凭证检查", side="credit"),
    BatchTarget("G1", "G1-13-rows", "array", "g1", "凭证检查", mirror_conclusion=True),
    BatchTarget("G1", "G1-14-vouchers", "array", "g1_deriv", "衍生工具凭证"),
    BatchTarget("G2", "G2-8-debit-check-rows", "array", "g2_debit", "借方凭证检查", side="debit"),
    BatchTarget("G2", "G2-8-credit-check-rows", "array", "g2_credit", "贷方凭证检查", side="credit"),
    BatchTarget("G3", "G3-4-subsequent-rows", "array", "g3_sub", "期后收回检查", period="post", mirror_conclusion=True),
    BatchTarget("G4", "G4-13-rows", "array", "g4", "凭证检查", mirror_conclusion=True),
    BatchTarget("G5", "G5-12-voucher-check", "occurrence", "k1", "凭证检查", post_key="postPeriodRows"),
    BatchTarget("G6", "G6-15-rows", "g6_rows", "g6", "凭证检查"),
    BatchTarget("G7", "G7-18-rows", "array", "g7", "凭证检查"),
    BatchTarget("G7", "G7-10-voucher-samples", "array", "g7_sample", "后续计量抽查", mirror_conclusion=True),
    BatchTarget("G7", "G7-11-voucher-samples", "array", "g7_sample", "处置抽查", mirror_conclusion=True),
    BatchTarget("G7", "G7-12-voucher-samples", "array", "g7_sample", "一揽子处置抽查", mirror_conclusion=True),
    BatchTarget("G8", "G8-voucher-rows", "array", "g8", "凭证检查"),
    BatchTarget("G9", "G9-voucher-rows", "array", "g9", "凭证检查"),
    BatchTarget("G10", "G10-voucher-rows", "g10_pack", "g10", "凭证检查"),
    BatchTarget("G11", "G11-voucher-rows", "array", "g11", "凭证检查"),
    BatchTarget("G12", "G12-voucher-rows", "array", "g12", "凭证检查"),
    BatchTarget("H1", "H1-7-rows", "array", "h1", "增加检查"),
    BatchTarget("H1", "H1-8-rows", "array", "h1_dec", "减少检查"),
    BatchTarget("H2", "H2-8-rows", "array", "h2_add", "增加检查"),
    BatchTarget("H2", "H2-9-rows", "array", "h2_dec", "减少检查"),
    BatchTarget("H3", "H3-5-cost-rows", "array", "h3_cost", "成本模式增加检查"),
    BatchTarget("H3", "H3-5-fair-rows", "array", "h3_fair", "公允价值模式增加检查"),
    BatchTarget("H4", "H4-4-rows", "array", "h4_add", "增加检查"),
    BatchTarget("H4", "H4-5-rows", "array", "h4_dec", "减少检查"),
    BatchTarget("H5", "H5-7-rows", "array", "h5_add", "增加检查"),
    BatchTarget("H5", "H5-8-rows", "array", "h5_dec", "减少检查"),
    BatchTarget("H6", "H6-4-rows", "array", "h6", "清理检查"),
    BatchTarget("H8", "H8-12-rows", "array", "h8", "减少检查"),
    BatchTarget("H10", "H10-check-rows", "array", "h10", "处置检查"),
    BatchTarget("I1", "I1-5-rows", "array", "i1", "增加检查"),
    BatchTarget("I1", "I1-6-rows", "array", "i1_dec", "减少检查"),
    BatchTarget("D7", "D7-7-period-rows", "array", "d7", "本期凭证检查", period="d7_period"),
    BatchTarget("D7", "D7-7-post-rows", "array", "d7_post", "期后结转检查", side="debit", period="post"),
    BatchTarget("I2", "I2-8-rows", "array", "i2_material", "材料投入检查"),
    BatchTarget("I2", "I2-9-rows", "array", "i2_staff", "研发人员认定"),
    BatchTarget("I2", "I2-10-rows", "array", "i2_hours", "研发工时检查"),
    BatchTarget("I2", "I2-11-rows", "array", "i2_outsource", "委外研发检查"),
    BatchTarget("I2", "I2-12-rows", "array", "i2_targeted", "针对性检查"),
    BatchTarget("I2", "I2-13-rows", "array", "cutoff", "截止测试（账到单据）"),
    BatchTarget("I2", "I2-14-rows", "array", "cutoff", "截止测试（单据到账）"),
    BatchTarget("I3", "I3-5-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I4", "I4-5-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I5", "I5-4-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I6", "I6-4-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I6", "I6-5-rows", "array", "cutoff", "截止测试（账到单据）"),
    BatchTarget("I6", "I6-6-rows", "array", "cutoff", "截止测试（单据到账）"),
    BatchTarget(
        "J1", "J1-8-voucher-check", "occurrence", "k1", "凭证检查",
        period="current", debit_key="postCollectionRows",
    ),
    BatchTarget("J1", "J1-8-post-period", "array", "k1", "期后支付", period="post"),
    BatchTarget("K1", "K1-12-voucher-check", "occurrence", "k1", "凭证检查", post_key="postCollectionRows"),
    BatchTarget("K2", "K2-6-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K3", "K3-7-voucher-check", "occurrence", "k1", "凭证检查", post_key="postCollectionRows"),
    BatchTarget("K3", "K3-5-row-vouchers", "array", "k3_voucher", "长期挂账抽凭", anchor_item="K3-5-rows"),
    BatchTarget("K3", "K3-6-row-vouchers", "array", "k3_voucher", "关联方抽凭", anchor_item="K3-6-rows"),
    BatchTarget("K4", "K4-4-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K5", "K5-7-voucher-check", "occurrence", "k1", "凭证检查", post_key="postCollectionRows"),
    BatchTarget("K5", "K5-6-rows", "array", "k5", "未决诉讼"),
    BatchTarget("K7", "K7-5-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K8", "K8-8-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K8", "K8-5-amort-rows", "array", "k8_amort", "合同摊销"),
    BatchTarget("K8", "K8-6-rows", "array", "k8_cutoff", "截止测试（记账到原始）"),
    BatchTarget("K8", "K8-7-rows", "array", "k8_cutoff", "截止测试（原始到记账）"),
    BatchTarget("K9", "K9-8-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K10", "K10-6-check-rows", "array", "k10", "其他收益检查"),
    BatchTarget("K12", "K12-4-check-rows", "array", "k12", "营业外收入检查"),
    BatchTarget("K13", "K13-4-check-rows", "array", "k13", "营业外支出检查"),
    BatchTarget("L2", "L2-L2-4-voucher-rows", "array", "l2", "凭证检查"),
    BatchTarget("L3", "L3-L3-9-voucher-rows", "array", "l2", "凭证检查"),
    BatchTarget("M1", "M1-6-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("M2", "M2-5-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("N2", "N2-11-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget(
        "L8", "L8-5-pre-period", "indexed", "l8_cutoff", "截止测试（期前）",
        period="current", index_prefix="L8-5-pre-period-row-",
    ),
    BatchTarget(
        "L8", "L8-5-post-period", "indexed", "l8_cutoff", "截止测试（期后）",
        period="post", index_prefix="L8-5-post-period-row-",
    ),
)

_MAPPING_PATH = Path(__file__).resolve().parents[2] / "data" / "wp_account_mapping.json"


@lru_cache(maxsize=1)
def _mapping_by_code() -> dict[str, dict[str, Any]]:
    payload = json.loads(_MAPPING_PATH.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for row in payload.get("mappings") or []:
        code = str(row.get("wp_code") or "")
        if code and code not in out:
            out[code] = row
    return out


def target_by_item(item_id: str) -> BatchTarget | None:
    for target in BATCH_TARGETS:
        if target.item_id == item_id:
            return target
    return None


def catalog_rows() -> list[dict[str, Any]]:
    mapping = _mapping_by_code()
    rows = []
    for target in BATCH_TARGETS:
        meta = mapping.get(target.wp_code) or {}
        codes = [str(c) for c in (meta.get("account_codes") or []) if str(c).strip()]
        rows.append({
            "wp_code": target.wp_code,
            "item_id": target.item_id,
            "sheet_name": target.sheet_name,
            "shape": target.shape,
            "wp_name": meta.get("wp_name") or target.wp_code,
            "account_name": meta.get("account_name") or "",
            "account_codes": codes,
        })
    return rows


POPULATION_STATUS_LABELS: dict[str, str] = {
    "unmapped": "未映射科目",
    "no_ledger": "无项目本级明细账",
    "no_ledger_rows": "明细账无该科目分录",
    "no_balance": "科目无余额/无分录",
    "filtered_zero": "筛选后总体为零",
    "extractable": "可抽取",
    "pending_precheck": "待预检",
}


def population_diagnosis(
    status: str,
    *,
    project_id: Any,
    year: int | None,
    wp_code: str,
    account_codes: list[str] | tuple[str, ...] = (),
    wp_id: Any = None,
    population_count: int = 0,
) -> dict[str, Any]:
    """把总体状态、原因文字和可修正入口放在同一处，列表、预检、写入及前端共用。"""
    if status not in POPULATION_STATUS_LABELS:
        raise ValueError(f"未知总体状态：{status}")
    pid = str(project_id)
    codes = [str(code) for code in account_codes if str(code).strip()]
    shown_codes = "、".join(codes)
    mapping_href = f"/projects/{pid}/mapping"
    import_href = f"/projects/{pid}/ledger-import"
    year_text = f"{year} 年" if year is not None else ""
    actions: list[dict[str, str]] = []

    if status == "unmapped":
        if codes:
            message = (
                f"未映射科目：{shown_codes} 在科目映射中没有对应关系，且项目本级明细账中未找到该科目分录；原表未改动"
            )
        else:
            message = f"未映射科目：{wp_code} 未配置或未解析出可用抽凭科目；原表未改动"
        actions = [{"kind": "mapping", "label": "去科目映射", "href": mapping_href}]
    elif status == "no_ledger":
        message = (
            f"无项目本级明细账：{year_text}项目本级有效序时账未导入或为空"
            "（集团项目不得以子公司账或合并结果替代）；原表未改动"
        )
        actions = [{"kind": "import_ledger", "label": "去导入明细账", "href": import_href}]
    elif status == "no_balance":
        scope = f"科目 {shown_codes}" if shown_codes else "当前科目"
        tb_href = f"/projects/{pid}/trial-balance?year={year}" if year is not None else f"/projects/{pid}/trial-balance"
        message = (
            f"科目无余额/无分录：{year_text}试算表{scope}余额为 0，且项目本级明细账无该科目分录，"
            "按实际业务跳过；原表未改动"
        )
        actions = [{"kind": "view_tb", "label": "查看试算表", "href": tb_href}]
    elif status == "no_ledger_rows":
        scope = f"科目 {shown_codes}" if shown_codes else "当前科目"
        ledger_href = f"/projects/{pid}/ledger?year={year}" if year is not None else f"/projects/{pid}/ledger"
        if codes:
            ledger_href += f"&account={codes[0]}"
        message = (
            f"明细账无该科目分录：{year_text}项目本级有效序时账中未找到{scope}的分录"
            "（可能未导入该科目或科目编码不一致）；原表未改动"
        )
        actions = [{"kind": "ledger_filter", "label": "查看序时账", "href": ledger_href}]
    elif status == "filtered_zero":
        scope = f"科目 {shown_codes}" if shown_codes else "当前科目"
        extra = f"（总体 {population_count} 条均不满足当前表口径）" if population_count else ""
        message = (
            f"筛选后总体为零：{scope}在当前审计期间、借贷方向及已抽排除条件下无符合条件的分录{extra}；原表未改动"
        )
        ledger_href = f"/projects/{pid}/ledger?year={year}" if year is not None else f"/projects/{pid}/ledger"
        if codes:
            ledger_href += f"&account={codes[0]}"
        actions = [{"kind": "ledger_filter", "label": "查看序时账筛选", "href": ledger_href}]
        if wp_id is not None:
            actions.append({
                "kind": "workpaper_filter",
                "label": "打开抽凭表调整筛选",
                "href": f"/projects/{pid}/workpapers/{wp_id}/edit",
            })
    elif status == "extractable":
        message = f"可抽取：科目 {shown_codes or wp_code} 在当前筛选条件下存在可抽分录"
    else:  # pending_precheck
        message = f"已配置科目 {shown_codes}；是否有可抽分录以预检为准"

    return {
        "population_status": status,
        "population_status_label": POPULATION_STATUS_LABELS[status],
        "reason_code": status,
        "message": message,
        "actions": actions,
    }


def _blank_f5(row: dict) -> bool:
    if _engine_row(row) or _touched(row):
        return False
    texts = ("date", "voucherNo", "itemContent", "adjustmentReason", "reasonAdequate")
    if any(str(row.get(key) or "").strip() for key in texts):
        return False
    return not row.get("debitAmount") and not row.get("creditAmount")


def _after_period(sample: dict, period_end: str) -> bool:
    """与 D3 挂凭分区一致：凭证日期晚于资产负债表日才进期后表。"""
    date = str(sample.get("voucher_date") or "")[:10]
    end = str(period_end or "")[:10]
    return bool(date and end and date > end)


def _select_samples(samples: list[dict], side: str, period: str = "", period_end: str = "") -> list[dict]:
    chosen = samples if side not in ("debit", "credit") else [
        sample for sample in samples if _line_side(sample) == side
    ]
    if period == "post":
        return [sample for sample in chosen if _after_period(sample, period_end)]
    if period == "current" and period_end:
        return [sample for sample in chosen if not _after_period(sample, period_end)]
    if period == "d7_period":
        if not period_end:
            return chosen
        return [
            sample for sample in chosen
            if not (_after_period(sample, period_end) and _line_side(sample) == "debit")
        ]
    return chosen


select_samples = _select_samples

# shortcut: 期后固定取资产负债表日后 90 天（约一个季度，和页面期后抽凭缺省 1–3 月一致）；
# 要按项目设置天数时改这里。期后凭证和本年一起导入，存在审计年度的序时账里。
POST_WINDOW_DAYS = 90


def extract_filters(target: BatchTarget, account_codes: list[str], period_end: date | None, *, post: bool = False) -> dict[str, Any]:
    """一次抽样的序时账条件。借贷表只抽本方分录；期后表只抽资产负债表日后的分录。"""
    filters: dict[str, Any] = {"account_codes": list(account_codes)}
    if target.side in ("debit", "credit"):
        filters["direction_filter"] = target.side
    if (post or target.period == "post") and period_end is not None:
        filters["date_from"] = (period_end + timedelta(days=1)).isoformat()
        filters["date_to"] = (period_end + timedelta(days=POST_WINDOW_DAYS)).isoformat()
    return filters


def needs_post_pass(target: BatchTarget) -> bool:
    """同一份 JSON 里另有期后区的表，本期抽完再从期后窗口抽一次。"""
    return bool(target.post_key) or target.shape == "g6_rows"






def _touched(row: dict) -> bool:
    if not isinstance(row, dict):
        return False
    if is_checked(row) or row.get("attachments"):
        return True
    for key in (
        "supportingDoc", "supportDoc", "supportingDocs", "supportingDocDesc",
        "existenceCheck", "attachment", "attachmentRef", "otherSupportDocs",
        "ocrResult", "auditConclusion", "isProperlyApproved",
    ):
        value = row.get(key)
        if value not in (None, "", False):
            return True
    if row.get("isAbnormal") in ("是", True, "Y"):
        g4_checks = (
            "checkOriginalComplete", "checkAuthorized", "checkAccountingCorrect",
            "checkInitialCostCorrect", "checkInterestCorrect", "checkImpairmentCorrect",
        )
        marks = [row.get(key) for key in g4_checks]
        note = str(row.get("abnormalNote") or row.get("remark") or "").strip()
        if any(mark is not None for mark in marks) and all(mark in (None, False, "") for mark in marks) and not note:
            return False
        return True
    if _kept_by_user(row):
        return True
    return False


def _kept_by_user(row: dict) -> bool:
    """页面认定已填、刷新不该换掉的字段。抽凭自己写的缺省值不算。"""
    texts = (
        "stage", "lawyerOpinion", "lossLikelihood", "varianceReason", "lawyerLetterRef",
        "invoiceParty", "paymentTerm", "paymentTime", "startDate", "endDate", "contractIndex",
        "sourceVoucherNo", "sourceDate", "eclStage", "documentNo", "documentDate", "belongPeriod",
        "checkResult", "paymentNo", "paymentDate", "attributionPeriod",
    )
    if any(str(row.get(key) or "").strip() for key in texts):
        return True
    amounts = (
        "estimatedLoss", "bookProvision", "contractAmount", "bookedPL", "sourceAmount",
        "documentAmount", "priorUnadjusted", "priorAje", "priorRje", "entityReclass",
        "endAje", "endRje", "postRealized", "paymentAmount",
    )
    if any(row.get(key) not in (None, "", 0, 0.0, False) for key in amounts):
        return True
    conclusion = str(row.get("conclusion") or "").strip()
    if conclusion and conclusion != "待核实":
        return True
    remark = str(row.get("remark") or "").strip()
    if row.get("source") == "抽凭" and remark and not remark.startswith("一键抽凭"):
        return True
    if str(row.get("source") or "") in ("抽凭", "挂凭", "manual") and str(row.get("counterparty") or "").strip():
        return True
    return False


def _blank_derivative(row: dict) -> bool:
    """G1-14 新建时的空占位行。页面读入会丢掉，这里先去掉，避免每次多留一行。"""
    if _touched(row):
        return False
    if any(str(row.get(key) or "").strip() for key in ("date", "voucherNo", "businessContent", "conclusion")):
        return False
    return not row.get("debitAmount") and not row.get("creditAmount")


def _engine_row(row: dict) -> bool:
    meta = row.get("_gt")
    return isinstance(meta, dict) and meta.get("src") == ["engine"]


def _replaceable(row: dict, phase: str) -> bool:
    if not isinstance(row, dict) or not _engine_row(row) or _touched(row):
        return False
    stored = (row.get("_gt") or {}).get("ph")
    return stored in (None, "", phase)


def _fingerprint(row: dict) -> str:
    meta = row.get("_gt")
    if isinstance(meta, dict) and meta.get("lfp"):
        return str(meta["lfp"])
    return ""


def _merge_list(
    rows: list, samples: list[dict], *, style: str, phase: str, batch_id: str | None, write_mode: str,
) -> tuple[list, dict[str, int]]:
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("抽凭表包含无法识别的行，未改写")
    replace = write_mode == "replace" and bool(samples)
    kept = [row for row in rows if not replace or not _replaceable(row, phase)]
    seen = {fp for fp in (_fingerprint(row) for row in kept) if fp}
    added = 0
    existing_slots = [int(row[key]) for row in kept for key in ("seq", "attSlot") if str(row.get(key)).isdecimal()]
    index = max(len(kept), max(existing_slots, default=0))
    for sample in samples:
        fp = str(sample.get("line_fp") or "")
        if fp and fp in seen:
            continue
        if fp:
            seen.add(fp)
        kept.append(build_sample_row(sample, style=style, phase=phase, batch_id=batch_id, index=index))
        added += 1
        index += 1
    if not added:
        return rows, {"added": 0, "kept": len(rows), "replaced": 0}
    replaced = len(rows) - (len(kept) - added)
    return kept, {"added": added, "kept": len(kept) - added, "replaced": replaced}


def _sum_stats(parts: list[dict[str, int]]) -> dict[str, int]:
    return {
        "added": sum(part["added"] for part in parts),
        "kept": sum(part["kept"] for part in parts),
        "replaced": sum(part["replaced"] for part in parts),
    }


def _store_rows(
    payload: dict,
    key: str,
    samples: list[dict],
    *,
    style: str,
    phase: str,
    batch_id: str | None,
    write_mode: str = "replace",
) -> dict[str, int]:
    existing = payload.get(key)
    rows = existing if isinstance(existing, list) else []
    merged, stats = _merge_list(rows, samples, style=style, phase=phase, batch_id=batch_id, write_mode=write_mode)
    payload[key] = merged
    return stats


def merge_sheet_rows(
    remark: str | None,
    samples: list[dict],
    *,
    shape: str,
    row_style: str,
    phase: str,
    batch_id: str | None,
    write_mode: str = "replace",
    side: str = "",
    period: str = "",
    period_end: str = "",
    post_key: str = "",
    debit_key: str = "",
    anchors: list | None = None,
) -> tuple[str, dict[str, int]]:
    """按底稿自己的存法合并样本。存法对不上就拒绝，不改写。"""
    chosen = _select_samples(samples, side, period, period_end)
    if remark in (None, ""):
        if shape == "sample_pack":
            payload = {"sampling": {}, "samples": [], "statNote": ""}
        elif shape in ("array", "g6_rows"):
            payload = []
        else:
            payload = {}
    else:
        try:
            payload = json.loads(remark)
        except json.JSONDecodeError as exc:
            raise ValueError("抽凭表不是可合并的 JSON，未改写") from exc

    if shape == "occurrence":
        if isinstance(payload, list):
            payload = {"occurrenceRows": payload}
        if not isinstance(payload, dict):
            raise ValueError("凭证检查表不是对象，未改写")
        if post_key and period_end:
            groups = [
                ("occurrenceRows", [sample for sample in chosen if not _after_period(sample, period_end)]),
                (post_key, [sample for sample in chosen if _after_period(sample, period_end)]),
            ]
        elif debit_key:
            groups = [
                ("occurrenceRows", [sample for sample in chosen if _line_side(sample) == "credit"]),
                (debit_key, [sample for sample in chosen if _line_side(sample) != "credit"]),
            ]
        else:
            groups = [("occurrenceRows", chosen)]
        stats = _sum_stats([
            _store_rows(payload, key, group, style=row_style, phase=phase, batch_id=batch_id, write_mode=write_mode)
            for key, group in groups
        ])
        return json.dumps(payload, ensure_ascii=False), stats

    if shape == "e1_pack":
        if not isinstance(payload, dict):
            raise ValueError("大额检查表不是对象，未改写")
        payload.setdefault("sampling", {})
        payload.setdefault("coverage", {})
        debit_rows = payload.get("debitRows") if isinstance(payload.get("debitRows"), list) else []
        credit_rows = payload.get("creditRows") if isinstance(payload.get("creditRows"), list) else []
        debit, debit_stats = _merge_list(
            debit_rows, _select_samples(samples, "debit"),
            style="e1_debit", phase=phase, batch_id=batch_id, write_mode=write_mode,
        )
        credit, credit_stats = _merge_list(
            credit_rows, _select_samples(samples, "credit"),
            style="e1_credit", phase=phase, batch_id=batch_id, write_mode=write_mode,
        )
        payload["debitRows"] = debit
        payload["creditRows"] = credit
        stats = {
            "added": debit_stats["added"] + credit_stats["added"],
            "kept": debit_stats["kept"] + credit_stats["kept"],
            "replaced": debit_stats["replaced"] + credit_stats["replaced"],
        }
        return json.dumps(payload, ensure_ascii=False), stats

    if shape == "e1_journal":
        if not isinstance(payload, dict):
            raise ValueError("银行流水核对不是对象，未改写")
        existing = payload.get("journalLines") if isinstance(payload.get("journalLines"), list) else []
        merged, stats = _merge_list(existing, chosen, style=row_style, phase=phase, batch_id=batch_id, write_mode=write_mode)
        payload["journalLines"] = merged
        return json.dumps(payload, ensure_ascii=False), stats

    if shape == "g6_rows":
        rows = payload if isinstance(payload, list) else None
        if rows is None and isinstance(payload, dict):
            stored = payload.get("rows")
            rows = stored if isinstance(stored, list) else ([] if not payload else None)
        if not isinstance(rows, list):
            raise ValueError("其他债权投资凭证检查不是行数组，未改写")
        stamped = []
        for sample in chosen:
            item = dict(sample)
            item["_row_period"] = "post" if period_end and _after_period(sample, period_end) else "occurrence"
            stamped.append(item)
        merged, stats = _merge_list(rows, stamped, style="g6", phase=phase, batch_id=batch_id, write_mode=write_mode)
        return json.dumps(merged, ensure_ascii=False), stats

    if shape == "sample_pack":
        if isinstance(payload, list):
            payload = {"sampling": {}, "samples": payload, "statNote": ""}
        if not isinstance(payload, dict):
            raise ValueError("合同履约成本检查不是对象，未改写")
        existing = payload.get("samples") if isinstance(payload.get("samples"), list) else []
        merged, stats = _merge_list(existing, chosen, style=row_style, phase=phase, batch_id=batch_id, write_mode=write_mode)
        payload["samples"] = merged
        payload.setdefault("sampling", {})
        payload.setdefault("statNote", "")
        return json.dumps(payload, ensure_ascii=False), stats

    if isinstance(payload, dict) and not payload and shape == "array":
        payload = []
    if shape == "g10_pack":
        if isinstance(payload, list):
            rows = payload
            payload = {"version": 2}
        elif not isinstance(payload, dict):
            raise ValueError("交易性金融负债凭证检查不是对象，未改写")
        else:
            stored_rows = payload.get("rows")
            rows = stored_rows if isinstance(stored_rows, list) else []
        merged, stats = _merge_list(rows, chosen, style="g10", phase=phase, batch_id=batch_id, write_mode=write_mode)
        payload["version"] = payload.get("version") or 2
        payload["rows"] = merged
        return json.dumps(payload, ensure_ascii=False), stats

    if not isinstance(payload, list):
        raise ValueError("抽凭表不是行数组，未改写")
    if row_style == "f5":
        payload = [row for row in payload if not (isinstance(row, dict) and _blank_f5(row))]
    if row_style == "g1_deriv":
        payload = [row for row in payload if not (isinstance(row, dict) and _blank_derivative(row))]
    if row_style == "k3_voucher":
        from app.services.voucher_sampling_rows_extra import attach_k3_anchors
        chosen = [attach_k3_anchors(sample, anchors or []) for sample in chosen]
    merged, stats = _merge_list(payload, chosen, style=row_style, phase=phase, batch_id=batch_id, write_mode=write_mode)
    return json.dumps(merged, ensure_ascii=False), stats


def plan_indexed_writes(
    prefix: str,
    rows: list,
    existing_ids: list[str],
) -> tuple[list[tuple[str, str]], list[str]]:
    """行号键：写 0..n-1，多出来的旧行号删掉。只认这个前缀加纯数字。"""
    writes = []
    for index, row in enumerate(rows):
        item_id = f"{prefix}{index}"
        if len(item_id) > 64:
            raise ValueError("行号键过长，未改写")
        writes.append((item_id, json.dumps(row, ensure_ascii=False)))
    keep = {item_id for item_id, _text in writes}
    deletes = [
        item_id for item_id in existing_ids
        if item_id.startswith(prefix) and item_id[len(prefix):].isdigit() and item_id not in keep
    ]
    return writes, deletes


def merge_occurrence_rows(
    remark: str | None,
    samples: list[dict],
    *,
    phase: str,
    batch_id: str | None,
    write_mode: str = "replace",
) -> tuple[str, dict[str, int]]:
    """兼容旧调用：K1 凭证检查表。"""
    return merge_sheet_rows(
        remark, samples, shape="occurrence", row_style="k1", phase=phase, batch_id=batch_id, write_mode=write_mode,
    )


_POPULATION_MODES = ("remaining", "full_minus_interim")


def population_mode_summary(contexts: list[Any]) -> dict[str, Any]:
    """年审且这些底稿已有预审抽凭时，一键抽凭要让人选口径。

    各底稿上次选择一致才沿用，否则缺省全年扣除已检样本。
    没有任何底稿能确定预审截止日时，不能选只抽剩余期间。
    """
    requiring = [ctx for ctx in contexts if getattr(ctx, "requires_mode", False)]
    if not requiring:
        return {
            "required": False,
            "default_mode": None,
            "workpaper_count": 0,
            "remaining_available": False,
        }
    defaults = {
        ctx.last_mode if ctx.last_mode in _POPULATION_MODES else "full_minus_interim"
        for ctx in requiring
    }
    default = next(iter(defaults)) if len(defaults) == 1 else "full_minus_interim"
    remaining_available = all(ctx.effective_cutoff()[0] is not None for ctx in requiring)
    if default == "remaining" and not remaining_available:
        default = "full_minus_interim"
    return {
        "required": True,
        "default_mode": default,
        "workpaper_count": len(requiring),
        "remaining_available": remaining_available,
    }


def attach_population_trace(criteria: dict[str, Any], stats: dict[str, Any] | None) -> None:
    """把抽样实际采用的年审口径写进批次留痕。不适用时 stats 里没有这段。"""
    trace = (stats or {}).get("final_population")
    if not isinstance(trace, dict) or trace.get("mode") not in _POPULATION_MODES:
        return
    criteria["final_population_mode"] = trace["mode"]
    criteria["final_population"] = trace


def apply_ocr_text(row: dict, text: str, file_name: str) -> dict:
    """识别文字填进支持性文件。不勾核对项，已有的 [OCR] 段不重复贴。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return row
    current = str(row.get("supportingDoc") or "")
    if "[OCR]" not in current:
        piece = f"[OCR] {cleaned}"
        row["supportingDoc"] = f"{current}\n{piece}".strip() if current else piece
    if file_name:
        row["ocrAttachment"] = file_name
        remark = str(row.get("remark") or "")
        if "[OCR附件]" not in remark:
            tag = f"[OCR附件] {file_name}"
            row["remark"] = f"{remark}\n{tag}".strip() if remark else tag
    return row
