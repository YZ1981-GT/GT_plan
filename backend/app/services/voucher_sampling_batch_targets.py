"""一键抽凭目录：每张抽凭表的存法与结构性规则。

可调的默认值（系数、上限、样本量表、截止默认）在 `data/voucher_sampling_rules.json`，
读取与校验在 `voucher_sampling_rules.py`；这里只放跟着 item_id 与行样式走的结构性规则（spec
voucher-sampling-subject-rules ADR-1）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# shape: occurrence = {occurrenceRows: [...]} ；array = JSON 数组 ；e1_pack = 借贷分行的大额检查包
# row_style 决定行字段，和对应底稿的读入函数对齐。side 只把纯贷方分录送进贷方表，其余进借方表。
# post_key 是同一份 JSON 里的期后数组（G5 为 postPeriodRows，K1/K3/K5 为 postCollectionRows）。
# K2/K4/K7/K8-8/K9-8/M1/M2/N2 页面没有期后段，不写期后数组（写了页面看不到）。
# 有资产负债表日才按日期拆开；没有就不拆，全部进本期。
# J1 期后支付是另一条目，不写进主包。主包的 postCollectionRows 是借方发放，用 debit_key。
# K3 抽凭明细挂到已有往来行；对不上就留空，页面标未对应，不新造往来行。
# 截止测试的单据到账（I2-14 / I6-6 / K8-7 / D4-18）单据侧留空，和页面在那张表上抽凭一样。
# L8-5 按行号拆开存。期前是资产负债表日及之前，期后是更晚的凭证。
# 不接入：K10-5 应收补助检查没有凭证回填，页面只在 K10-6 把样本写成检查行。
# D3 期后表只收凭证日期晚于资产负债表日的分录。I2 人员行不写认定结论，缺省「待核实」。
#
# 结构性规则（不写就按缺省）：
# kind：detail 细节测试 / large 大额检查 / cutoff 截止测试 / post 期后测试 / walkthrough 穿行测试 /
#   anchored 按已有行；不写时 period=post 推为 post，其余推为 detail；总体 ≤ 全查门槛时运行时改判 full。
# sub_accounts：只抽这些子科目（标准科目编码，和 account_codes 一样经科目映射取客户科目）。
#   F2-56 合同履约成本：标准科目表与 wp_account_mapping.json（F2-56 → 1472）都能定位到 1472；
#   2026-12-29 现扫 8 个真实项目的客户科目表都没有合同履约成本科目，这些项目上 F2-56 抽不到分录是对的，
#   不再退回整个存货科目抽。
# criteria_key：截止参数存在哪个 checklist 键，页面与一键抽凭读写同一份（ADR-6）。I2 / I6 用页面已有的
#   `*-sample-criteria`（页面读不到时回退 `I2-cutoff-shared-criteria` / `I6-cutoff-shared-criteria`），
#   K8 用 K8 页签已有的 `K8-6-criteria` / `K8-7-criteria`，L8-5 与 D4-17/18 是新键 `*-cutoff-window`。
# criteria_format：cycle = I2 / I6 的 {cutoffDate, daysBefore, daysAfter, amountThreshold, ...}；
#   k8 = K8 页签的 {sampleDays, ...}；window（缺省）= 新键 {daysBefore, daysAfter, excludeClosing, amountMin}；
#   panel = 截止取数面板存的参数（E1-21 / E1-22），与 window 相同但金额下限是 amountThreshold。
# D2 截止测试页（D2-cutoff-samples）不登记：D2 模板与 render-config 都没有截止测试页签，页面打不开，
#   写进去没人看得到（2026-12-30 华氏 render-config 现扫 24 个页签无「截止」）。
# cutoff_date_key：截止日单独存的键（L8-5-reportDate、D4-17/18-cutoff-date）；不写时取 criteria 里的
#   cutoffDate，再没有用项目审计期末。
# cutoff_side：窗口默认取哪一侧。账到单据 pre（截止日前 N 天到截止日当天），单据到账 post（截止日次日到
#   后 M 天）；L8-5 期前 / 期后两张表按 period 固定一侧，不随参数改（ADR-8）。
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
    kind: str = ""
    sub_accounts: tuple[str, ...] = ()
    criteria_key: str = ""
    criteria_format: str = ""
    cutoff_date_key: str = ""
    cutoff_side: str = ""
    # 映射科目里不抽的编码（备抵 / 非本表科目）；实际抽样科目见 scope_codes
    exclude_accounts: tuple[str, ...] = ()


def _cutoff(
    wp_code: str, item_id: str, row_style: str, sheet_name: str, *,
    criteria_key: str, criteria_format: str, cutoff_side: str, cutoff_date_key: str = "", **extra,
) -> BatchTarget:
    return BatchTarget(
        wp_code, item_id, extra.pop("shape", "array"), row_style, sheet_name, kind="cutoff",
        criteria_key=criteria_key, criteria_format=criteria_format,
        cutoff_side=cutoff_side, cutoff_date_key=cutoff_date_key, **extra,
    )


BATCH_TARGETS: tuple[BatchTarget, ...] = (
    BatchTarget("D1", "D1-sampling-vouching-rows", "array", "d1", "凭证核对"),
    BatchTarget("D2", "D2-vc-current-rows", "array", "d2", "本期凭证检查", period="current"),
    BatchTarget("D2", "D2-vc-post-rows", "array", "d2", "期后凭证检查", period="post"),
    BatchTarget("D3", "D3-vc-current-rows", "array", "d3", "本期凭证检查", period="current"),
    BatchTarget("D3", "D3-vc-post-rows", "array", "d3", "期后结转检查", period="post"),
    BatchTarget("D4", "D4-14-transactions", "array", "d4_walk", "穿行测试", kind="walkthrough"),
    # D4-17 / D4-18 页面截止取数面板只取主营业务收入 6001，按规则抽时同样只抽 6001
    _cutoff(
        "D4", "D4-17-rows", "d4_cutoff", "收入截止测试（账到单据）",
        criteria_key="D4-17-cutoff-window", criteria_format="window", cutoff_side="pre",
        cutoff_date_key="D4-17-cutoff-date", sub_accounts=("6001",),
    ),
    _cutoff(
        "D4", "D4-18-rows", "d4_cutoff", "收入截止测试（单据到账）",
        criteria_key="D4-18-cutoff-window", criteria_format="window", cutoff_side="post",
        cutoff_date_key="D4-18-cutoff-date", sub_accounts=("6001",),
    ),
    BatchTarget("D5", "D5-2-rows", "array", "d5", "应收票据明细"),
    BatchTarget("D6", "D6-6-block1-rows", "array", "d6", "本期检查", period="current"),
    BatchTarget("D6", "D6-6-block2-rows", "array", "d6", "期后检查", period="post"),
    BatchTarget("E1", "E1-largecheck-pack", "e1_pack", "e1", "大额检查", kind="large"),
    BatchTarget("E1", "E1-bank-flow-pack", "e1_journal", "e1_journal", "银行日记账"),
    # E1-21 / E1-22 参数存在页面截止取数面板的键里（panel），页面面板科目同样只取 1002 / 1012
    _cutoff(
        "E1", "E1-cutoff-bank-rows", "e1_cutoff", "银行存款截止测试",
        criteria_key="E1-cutoff-params-bank", criteria_format="panel", cutoff_side="both", sub_accounts=("1002",),
    ),
    _cutoff(
        "E1", "E1-cutoff-other-rows", "e1_cutoff", "其他货币资金截止测试",
        criteria_key="E1-cutoff-params-other", criteria_format="panel", cutoff_side="both", sub_accounts=("1012",),
    ),
    BatchTarget("F1", "F1-vc-current-rows", "array", "f1_debit", "借方发生额检查", side="debit"),
    BatchTarget("F1", "F1-vc-credit-rows", "array", "f1_credit", "贷方发生额检查", side="credit", period="current"),
    BatchTarget("F1", "F1-vc-post-rows", "array", "f1_credit", "期后贷方检查", side="credit", period="post"),
    BatchTarget("F2", "F2-33-rows", "array", "f2_purchase", "采购入库检查", side="debit",
                exclude_accounts=("1461", "1471", "1472")),
    BatchTarget("F2", "F2-34-rows", "array", "f2_material", "材料领用检查", side="credit",
                exclude_accounts=("1461", "1471", "1472")),
    BatchTarget("F2", "F2-56-rows", "sample_pack", "f2_56", "合同履约成本检查", sub_accounts=("1472",)),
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
    BatchTarget("H1", "H1-7-rows", "array", "h1", "增加检查", side="debit", sub_accounts=("1601",)),
    BatchTarget("H1", "H1-8-rows", "array", "h1_dec", "减少检查", side="credit", sub_accounts=("1601",)),
    BatchTarget("H2", "H2-8-rows", "array", "h2_add", "增加检查", side="debit"),
    BatchTarget("H2", "H2-9-rows", "array", "h2_dec", "减少检查", side="credit"),
    BatchTarget("H3", "H3-5-cost-rows", "array", "h3_cost", "成本模式增加检查", side="debit"),
    BatchTarget("H3", "H3-5-fair-rows", "array", "h3_fair", "公允价值模式增加检查", side="debit"),
    BatchTarget("H4", "H4-4-rows", "array", "h4_add", "增加检查", side="debit"),
    BatchTarget("H4", "H4-5-rows", "array", "h4_dec", "减少检查", side="credit"),
    BatchTarget("H5", "H5-7-rows", "array", "h5_add", "增加检查", side="debit"),
    BatchTarget("H5", "H5-8-rows", "array", "h5_dec", "减少检查", side="credit"),
    BatchTarget("H6", "H6-4-rows", "array", "h6", "清理检查"),
    BatchTarget("H8", "H8-12-rows", "array", "h8", "减少检查", side="credit"),
    BatchTarget("H10", "H10-check-rows", "array", "h10", "处置检查"),
    BatchTarget("I1", "I1-5-rows", "array", "i1", "增加检查", side="debit", sub_accounts=("1701",)),
    BatchTarget("I1", "I1-6-rows", "array", "i1_dec", "减少检查", side="credit", sub_accounts=("1701",)),
    BatchTarget("D7", "D7-7-period-rows", "array", "d7", "本期凭证检查", period="d7_period"),
    BatchTarget("D7", "D7-7-post-rows", "array", "d7_post", "期后结转检查", side="debit", period="post"),
    BatchTarget("I2", "I2-8-rows", "array", "i2_material", "材料投入检查"),
    BatchTarget("I2", "I2-9-rows", "array", "i2_staff", "研发人员认定"),
    BatchTarget("I2", "I2-10-rows", "array", "i2_hours", "研发工时检查"),
    BatchTarget("I2", "I2-11-rows", "array", "i2_outsource", "委外研发检查"),
    BatchTarget("I2", "I2-12-rows", "array", "i2_targeted", "针对性检查"),
    _cutoff(
        "I2", "I2-13-rows", "cutoff", "截止测试（账到单据）",
        criteria_key="I2-13-sample-criteria", criteria_format="cycle", cutoff_side="pre",
    ),
    _cutoff(
        "I2", "I2-14-rows", "cutoff", "截止测试（单据到账）",
        criteria_key="I2-14-sample-criteria", criteria_format="cycle", cutoff_side="post",
    ),
    BatchTarget("I3", "I3-5-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I4", "I4-5-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I5", "I5-4-rows", "array", "targeted", "针对性检查"),
    BatchTarget("I6", "I6-4-rows", "array", "targeted", "针对性检查"),
    _cutoff(
        "I6", "I6-5-rows", "cutoff", "截止测试（账到单据）",
        criteria_key="I6-5-sample-criteria", criteria_format="cycle", cutoff_side="pre",
    ),
    _cutoff(
        "I6", "I6-6-rows", "cutoff", "截止测试（单据到账）",
        criteria_key="I6-6-sample-criteria", criteria_format="cycle", cutoff_side="post",
    ),
    BatchTarget(
        "J1", "J1-8-voucher-check", "occurrence", "k1", "凭证检查",
        period="current", debit_key="postCollectionRows",
    ),
    BatchTarget("J1", "J1-8-post-period", "array", "k1", "期后支付", period="post"),
    BatchTarget("K1", "K1-12-voucher-check", "occurrence", "k1", "凭证检查", post_key="postCollectionRows"),
    BatchTarget("K2", "K2-6-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K3", "K3-7-voucher-check", "occurrence", "k1", "凭证检查", post_key="postCollectionRows"),
    BatchTarget(
        "K3", "K3-5-row-vouchers", "array", "k3_voucher", "长期挂账抽凭", anchor_item="K3-5-rows", kind="anchored",
    ),
    BatchTarget(
        "K3", "K3-6-row-vouchers", "array", "k3_voucher", "关联方抽凭", anchor_item="K3-6-rows", kind="anchored",
    ),
    BatchTarget("K4", "K4-4-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K5", "K5-7-voucher-check", "occurrence", "k1", "凭证检查", post_key="postCollectionRows"),
    BatchTarget("K5", "K5-6-rows", "array", "k5", "未决诉讼"),
    BatchTarget("K7", "K7-5-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K8", "K8-8-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K8", "K8-5-amort-rows", "array", "k8_amort", "合同摊销"),
    _cutoff(
        "K8", "K8-6-rows", "k8_cutoff", "截止测试（记账到原始）",
        criteria_key="K8-6-criteria", criteria_format="k8", cutoff_side="pre",
    ),
    _cutoff(
        "K8", "K8-7-rows", "k8_cutoff", "截止测试（原始到记账）",
        criteria_key="K8-7-criteria", criteria_format="k8", cutoff_side="post",
    ),
    BatchTarget("K9", "K9-8-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("K10", "K10-6-check-rows", "array", "k10", "其他收益检查"),
    BatchTarget("K12", "K12-4-check-rows", "array", "k12", "营业外收入检查"),
    BatchTarget("K13", "K13-4-check-rows", "array", "k13", "营业外支出检查"),
    BatchTarget("L2", "L2-L2-4-voucher-rows", "array", "l2", "凭证检查"),
    BatchTarget("L3", "L3-L3-9-voucher-rows", "array", "l2", "凭证检查"),
    BatchTarget("M1", "M1-6-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("M2", "M2-5-voucher-check", "occurrence", "k1", "凭证检查"),
    BatchTarget("N2", "N2-11-voucher-check", "occurrence", "k1", "凭证检查"),
    _cutoff(
        "L8", "L8-5-pre-period", "l8_cutoff", "截止测试（期前）",
        criteria_key="L8-5-cutoff-window", criteria_format="window", cutoff_side="pre",
        cutoff_date_key="L8-5-reportDate",
        shape="indexed", period="current", index_prefix="L8-5-pre-period-row-",
    ),
    _cutoff(
        "L8", "L8-5-post-period", "l8_cutoff", "截止测试（期后）",
        criteria_key="L8-5-cutoff-window", criteria_format="window", cutoff_side="post",
        cutoff_date_key="L8-5-reportDate",
        shape="indexed", period="post", index_prefix="L8-5-post-period-row-",
    ),
)


def target_by_item(item_id: str) -> BatchTarget | None:
    for target in BATCH_TARGETS:
        if target.item_id == item_id:
            return target
    return None


# 抽凭表所在的模板页签（与 C 类裁剪清单同一套页签编码），页签被裁剪时一键抽凭不再默认选它
# （spec trim-refresh-sampling-defect-closure R2.1）。条目编号带页签号的按编号推（L2-L2-4 吃掉重复前缀），
# 推不出的逐个登记，依据是各页签组件 / 目录组件里的 progressKeys 与持久化键。
_TRIM_KEY_RE = re.compile(r"^([A-N]\d{1,2})-(?:\1-)?(\d{1,2})(?=-|$)")
_TRIM_KEY_OVERRIDES: dict[str, str] = {
    "D1-sampling-vouching-rows": "D1-13",      # D1TabIndex：抽凭检查 D1-13
    "D2-vc-current-rows": "D2-7",              # useD2VoucherCheckEnhanced：应收账款检查表 D2-7
    "D2-vc-post-rows": "D2-7",
    "D3-vc-current-rows": "D3-7",              # D3TabIndex：D3-7
    "D3-vc-post-rows": "D3-7",
    "E1-largecheck-pack": "E1-23",             # E1TabDirectory：收支检查情况表 E1-23
    "E1-bank-flow-pack": "E1-31",              # useE1KeyPersonFlow：银行流水双向核对表 E1-31
    "E1-cutoff-bank-rows": "E1-21",            # useE1CutoffTest：银行存款截止测试表 E1-21
    "E1-cutoff-other-rows": "E1-22",           # 其他货币资金截止测试表 E1-22
    "F1-vc-current-rows": "F1-7",              # useF1ComprehensiveCheck：原 F1-7 导入条目
    "F1-vc-credit-rows": "F1-7",
    "F1-vc-post-rows": "F1-7",
    "G8-voucher-rows": "G8-6",                 # g8SheetLabels：G8-6
    "G9-voucher-rows": "G9-6",
    "G10-voucher-rows": "G10-7",               # g10SheetLabels：G10-7
    "G11-voucher-rows": "G11-5",
    "G12-voucher-rows": "G12-6",
    "H10-check-rows": "H10-4",                 # h10SheetLabels：H10-4
}


def trim_key_of(target: BatchTarget) -> str:
    """抽凭表所在页签的裁剪清单键；推不出返回空串。"""
    if target.item_id in _TRIM_KEY_OVERRIDES:
        return _TRIM_KEY_OVERRIDES[target.item_id]
    m = _TRIM_KEY_RE.match(target.item_id)
    return f"{m.group(1)}-{m.group(2)}" if m else ""
