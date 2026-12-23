"""报表公式填充服务。

将 fill_report_formulas.py 脚本的核心逻辑封装为可复用的 Service 类，
供 API 端点和 seed 流程调用。

幂等：已有 formula 的行跳过不覆盖。
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report_models import ReportConfig
from app.services.four_table.report_config_account_names import (
    DERIVED_ROW_NAMES_WITHOUT_ACCOUNT,
)
from app.services.report_total_formula_guard import has_explicit_formula, range_blocked

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _load_json(filename: str):
    with open(DATA_DIR / filename, "r", encoding="utf-8") as f:
        return json.load(f)


def _normalize_name(name: str) -> str:
    """标准化行名：去除特殊前缀、标点、空格。"""
    name = re.sub(r"[△▲]", "", name)
    name = re.sub(r"^[一二三四五六七八九十]+、\s*", "", name)
    name = re.sub(r"^(加：|减：|其中：|加:|减:|其中:)\s*", "", name)
    name = name.replace("：", "").replace(":", "").replace(" ", "").replace("\u3000", "").strip()
    return name


# ---------------------------------------------------------------------------
# 特殊公式规则（手工精确定义，最高优先级）
# ---------------------------------------------------------------------------

_BS_SPECIAL: dict[str, str] = {
    # ===== 流动资产 =====
    "货币资金": "TB('1001','期末余额')+TB('1002','期末余额')+TB('1012','期末余额')",
    "交易性金融资产": "TB('1101','期末余额')",
    "衍生金融资产": "TB('1102','期末余额')",
    # 🔴 应收类 / 合同资产按净额、只扣本科目坏账细分码（与 report_config BS-005/006/008/011 同源，2026-12）
    "应收票据": "TB('1121','期末余额') - TB('1231-01','期末余额')",
    "应收账款": "TB('1122','期末余额') - TB('1231-02','期末余额')",
    "应收款项融资": "TB('1124','期末余额')",
    "预付款项": "TB('1123','期末余额') - TB('1231-04','期末余额')",
    "其他应收款": "TB('1221','期末余额')",
    "存货": "SUM_TB('1400~1499','期末余额')",
    "合同资产": "TB('1141','期末余额') - TB('1142','期末余额') - TB('1231-05','期末余额')",
    "持有待售资产": "TB('1481','期末余额')",
    # 🔴 一年内到期的非流动资产 / 其他流动资产：重分类/「其他」性质汇总派生行，
    #    无单一科目（V138 置 NULL）→ 删除按名条目，由派生行拦截门兜住
    "应收利息": "TB('1132','期末余额')",
    "应收股利": "TB('1131','期末余额')",
    "买入返售金融资产": "TB('1111','期末余额')",
    # ===== 非流动资产 =====
    "债权投资": "TB('1504','期末余额')",
    "其他债权投资": "TB('1505','期末余额')",
    "长期应收款": "TB('1531','期末余额')",
    "长期股权投资": "TB('1511','期末余额')",
    "其他权益工具投资": "TB('1503','期末余额')",
    "其他非流动金融资产": "TB('1509','期末余额')",
    "投资性房地产": "TB('1521','期末余额')-TB('1525','期末余额')-TB('1526','期末余额')-TB('1527','期末余额')",  # 账面价值，同 BS-027
    # 固定资产 = 原值 − 累计折旧 − 固定资产减值准备 + 固定资产清理（现行报表格式把固定资产清理并入本行；
    # 与 report_config BS-028 四个准则同源，spec formula-fetch-followup-defect-closure R6.4）。
    # 下方「固定资产清理」条目只给单列该行的旧格式报表用，现行四个准则都没有那一行（2026-10-24 现查）
    "固定资产": "TB('1601','期末余额')-TB('1602','期末余额')-TB('1603','期末余额')+TB('1606','期末余额')",
    "在建工程": "TB('1604','期末余额')",
    "生产性生物资产": "TB('1621','期末余额')",
    "油气资产": "TB('1631','期末余额')",
    # 🔴 双族并取（真源 `four_table.dual_family_codes`，与迁移 V145 逐字一致）：
    #    使用权资产在平台标准科目表里有两套并存编码 —— 旧族 1641/1642/1643 与
    #    新族 1651/1652。trial_balance 实证 1641=160,078.75 vs 1651=386,272,594.21
    #    ⇒ 只写旧族只取到 0.04%。两族在同一项目内互斥（9 项目逐个实证），故加和零双算。
    #    新族无减值准备码（不臆造 1653）。
    "使用权资产": (
        "TB('1641','期末余额')+TB('1651','期末余额')"
        "-TB('1642','期末余额')-TB('1652','期末余额')"
        "-TB('1643','期末余额')"
    ),
    # 无形资产 = 原值 − 累计摊销 − 无形资产减值准备（与 report_config BS-032 同源，R6.4）
    "无形资产": "TB('1701','期末余额')-TB('1702','期末余额')-TB('1703','期末余额')",
    # 🔴 开发支出 = 1704（1703 实为无形资产减值准备，把备抵当原值）；镜像 V138 的 BS-033
    "开发支出": "TB('1704','期末余额')",
    "商誉": "TB('1711','期末余额')",
    "长期待摊费用": "TB('1801','期末余额')",
    "递延所得税资产": "TB('1811','期末余额')",
    # 🔴 其他非流动资产是派生行（V138 置 NULL，守卫 test_report_formula_filler_mirror 禁止在名索引表加 key）。
    # 「其中：特准储备物资」使用项目公式覆盖：1922 不在平台标准科目表，不能在全局种子按名称硬编码。
    "固定资产清理": "TB('1606','期末余额')",
    "工程物资": "TB('1605','期末余额')",
    # ===== 流动负债 =====
    "短期借款": "TB('2001','期末余额')",
    "交易性金融负债": "TB('2101','期末余额')",
    # 🔴 衍生金融负债：CAS 衍生工具在 3201 而该码 standard 侧是利润分配（一码两义）→
    #    无可用单一科目（V138 置 NULL），删除按名条目，由派生行拦截门兜住
    "应付票据": "TB('2201','期末余额')",
    "应付账款": "TB('2202','期末余额')",
    "预收款项": "TB('2203','期末余额')",
    "合同负债": "TB('2205','期末余额')",
    "应付职工薪酬": "TB('2211','期末余额')",
    "应交税费": "TB('2221','期末余额')",
    "其他应付款": "TB('2241','期末余额')",
    "应付利息": "TB('2231','期末余额')",
    "应付股利": "TB('2232','期末余额')",
    "持有待售负债": "TB('2245','期末余额')",
    # 🔴 一年内到期的非流动负债（原写 2502 应付债券，同码双认领）/ 其他流动负债：
    #    重分类/「其他」性质汇总派生行，无单一科目（V138 置 NULL）→ 删除按名条目
    "卖出回购金融资产款": "TB('2003','期末余额')",
    "吸收存款及同业存放": "TB('2004','期末余额')",
    # ===== 非流动负债 =====
    "长期借款": "TB('2501','期末余额')",
    "应付债券": "TB('2502','期末余额')",
    # 🔴 双族并取（同上）。新族把未确认融资费用做成 2651.02 子科目，
    #    已含在 2651 父额内 ⇒ 加和公式里 2602 只减一次，不得为新族再减一次。
    "租赁负债": (
        "TB('2601','期末余额')+TB('2651','期末余额')-TB('2602','期末余额')"
    ),
    "长期应付款": "TB('2701','期末余额')",
    "预计负债": "TB('2801','期末余额')",
    "递延收益": "TB('2401','期末余额')",
    "递延所得税负债": "TB('2901','期末余额')",
    # 🔴 其他非流动负债在同一国企报表内有主表行和补充披露行，且不同模板 row_code 口径不同；
    #    禁止按名称写全局公式，否则会与长期应付职工薪酬/特准储备基金重复计数。具体项目走 row_code 覆盖。
    # 2705 = 长期应付职工薪酬；2711 = 专项应付款（平台标准科目表与 account_to_report_line_seed 同源）
    "长期应付职工薪酬": "TB('2705','期末余额')",
    "专项应付款": "TB('2711','期末余额')",
    # ===== 所有者权益 =====
    "实收资本": "TB('4001','期末余额')",
    "股本": "TB('4001','期末余额')",
    "资本公积": "TB('4002','期末余额')",
    # 🔴 库存股/减库存股 = 4201（4003 实为其他综合收益）；镜像 V138 的 BS-084
    "减库存股": "TB('4201','期末余额')",
    "库存股": "TB('4201','期末余额')",
    "其他综合收益": "TB('3102','期末余额')",
    # 🔴 专项储备 = 4301（4103 实为本年利润）；镜像 V138 的 BS-086 / EQ-015
    "专项储备": "TB('4301','期末余额')",
    "盈余公积": "TB('4101','期末余额')",
    "一般风险准备": "TB('4102','期末余额')",
    "未分配利润": "TB('4104','期末余额')",
    # 🔴 少数股东权益：合并抵销派生项，无单一科目（V138 置 NULL）→ 删除按名条目，
    #    由 fill_all_formulas 的派生行拦截门兜住
    "归属于母公司所有者权益合计": "TB('4001','期末余额')+TB('4002','期末余额')+TB('3102','期末余额')+TB('4101','期末余额')+TB('4301','期末余额')+TB('4104','期末余额')-TB('4201','期末余额')",
}

_IS_SPECIAL: dict[str, str] = {
    # ===== 营业收入 =====
    "营业收入": "TB('6001','本期发生额')+TB('6051','本期发生额')",
    "营业总收入": "TB('6001','本期发生额')+TB('6051','本期发生额')",
    "主营业务收入": "TB('6001','本期发生额')",
    "其他业务收入": "TB('6051','本期发生额')",
    # ===== 营业成本 =====
    "营业成本": "TB('6401','本期发生额')+TB('6402','本期发生额')",
    # 🔴 ADR-ISL-04 删除「营业总成本」→ 7 个科目直接求和：与权威模板的恒等式口径
    #    （国企 =SUM(C13:C30)+C34，即明细行 IS-008~IS-025 + IS-029）并存，且漏掉金融类明细与「其他」；
    #    唯一定义在种子（design §2），本表不再给它编公式。
    "主营业务成本": "TB('6401','本期发生额')",
    "其他业务成本": "TB('6402','本期发生额')",
    # ===== 税金及费用 =====
    "税金及附加": "TB('6403','本期发生额')",
    "销售费用": "TB('6601','本期发生额')",
    "管理费用": "TB('6602','本期发生额')",
    "研发费用": "TB('6604','本期发生额')",
    "财务费用": "TB('6603','本期发生额')",
    # 🔴 ADR-ISL-04 删除「利息费用」「利息收入」→ TB('6603')：二者是财务费用的「其中」项，
    #    各自映到财务费用全额会让两行都等于整笔财务费用；design §2 判为手工输入行。
    # ===== 收益类 =====
    "投资收益": "TB('6111','本期发生额')",
    "其中对联营企业和合营企业的投资收益": "TB('6111','本期发生额')",
    # 🔴 ADR-ISL-04 删除「以摊余成本计量的金融资产终止确认收益」→ TB('6111')：它是投资收益的
    #    「其中」项，映到投资收益全额会与父行重复；design §2 判为手工输入行。
    "净敞口套期收益": "TB('6113','本期发生额')",
    "公允价值变动收益": "TB('6101','本期发生额')",
    # 🔴 6701=资产减值损失 / 6702=信用减值损失（account_chart 零分歧，V137 已在
    #    report_config 修对）；filler 侧曾整整互换，此处按真源纠正
    # 🔴 减值损失列报为负（行名「损失以“－”号填列」）：试算表存正数，取数必带负号
    #    （spec income-statement-lower-section-formulas ADR-ISL-04，与 design §2 同源）
    "信用减值损失": "-TB('6702','本期发生额')",
    "资产减值损失": "-TB('6701','本期发生额')",
    "资产处置收益": "TB('6115','本期发生额')",
    "其他收益": "TB('6117','本期发生额')",
    # ===== 营业外 =====
    "营业外收入": "TB('6301','本期发生额')",
    "营业外支出": "TB('6711','本期发生额')",
    "非流动资产处置损失": "TB('6711','本期发生额')",
    # ===== 所得税 =====
    "所得税费用": "TB('6801','本期发生额')",
    # 🔴 ADR-ISL-04 删除 5 条错误映射（原值写在注释里，便于核对，不要恢复）：
    #    「汇兑收益」→ TB('6603')（财务费用，不是汇兑收益）
    #    「其他综合收益的税后净额」→ TB('3102')（活项目其他综合收益科目码是 4003；且该行是恒等行，由 design §2 定义）
    #    「综合收益总额」→ TB('6801')（所得税费用；该行是恒等行 = 净利润 + 其他综合收益）
    #    「基本每股收益」/「稀释每股收益」→ TB('6901'/'6902')（无此损益科目，属手工输入行）
}

_EQ_SPECIAL: dict[str, str] = {
    # ── 年末余额行（从试算表期末余额取数） ──
    "实收资本": "TB('4001','期末余额')",
    "股本": "TB('4001','期末余额')",
    "资本公积": "TB('4002','期末余额')",
    "其他综合收益": "TB('3102','期末余额')",
    # 🔴 专项储备 = 4301（4103 实为本年利润）；镜像 V138 的 EQ-015
    "专项储备": "TB('4301','期末余额')",
    "盈余公积": "TB('4101','期末余额')",
    "未分配利润": "TB('4104','期末余额')",
    "利润分配": "TB('4104','期末余额')",
    # ── 年初余额行（从试算表年初余额取数） ──
    "上年年末余额": "TB('4001','年初余额')+TB('4002','年初余额')+TB('3102','年初余额')+TB('4101','年初余额')+TB('4104','年初余额')",
    # ── 本年增减变动行（从利润表/试算表计算） ──
    "净利润": "ROW('IS-019')",
    "综合收益总额": "ROW('IS-019')+TB('3102','期末余额')-TB('3102','年初余额')",
    "其他综合收益本年变动": "TB('3102','期末余额')-TB('3102','年初余额')",
    "提取盈余公积": "TB('4101','期末余额')-TB('4101','年初余额')",
    "提取专项储备": "TB('4301','期末余额')-TB('4301','年初余额')",
    "对所有者的分配": "TB('4104','年初余额')+ROW('IS-019')-TB('4104','期末余额')-TB('4101','期末余额')+TB('4101','年初余额')",
    "利润分配变动": "TB('4104','期末余额')-TB('4104','年初余额')",
    "实收资本增减": "TB('4001','期末余额')-TB('4001','年初余额')",
    "资本公积增减": "TB('4002','期末余额')-TB('4002','年初余额')",
    # ── 所有者权益合计 ──
    "所有者权益合计": "TB('4001','期末余额')+TB('4002','期末余额')+TB('3102','期末余额')+TB('4101','期末余额')+TB('4301','期末余额')+TB('4104','期末余额')",
}

# ---------------------------------------------------------------------------
# CFS 间接法公式（从净利润调整到经营活动现金流）
# Requirements: 13.3, 18.6, 20.3
# ---------------------------------------------------------------------------

_CFS_INDIRECT_SPECIAL: dict[str, str] = {
    # 经营活动产生的现金流量 — 间接法调整项
    "净利润": "ROW('IS-019')",
    "资产减值准备": "TB('6701','本期发生额')+TB('6702','本期发生额')",
    # 🔴 6701=资产减值损失 / 6702=信用减值损失（真源，V137 已在 report_config 修对）
    "资产减值损失": "TB('6701','本期发生额')",
    "信用减值损失": "TB('6702','本期发生额')",
    "固定资产折旧": "TB('1602','期末余额')-TB('1602','年初余额')",
    "折旧摊销": "TB('1602','期末余额')-TB('1602','年初余额')+TB('1702','期末余额')-TB('1702','年初余额')",
    "无形资产摊销": "TB('1702','期末余额')-TB('1702','年初余额')",
    "长期待摊费用摊销": "TB('1801','年初余额')-TB('1801','期末余额')",
    "处置固定资产无形资产和其他长期资产的损失": "TB('6115','本期发生额')",
    "处置固定资产损失": "TB('6115','本期发生额')",
    "资产处置收益": "TB('6115','本期发生额')",
    "固定资产报废损失": "TB('6711','本期发生额')",
    "公允价值变动损失": "TB('6101','本期发生额')",
    "财务费用": "TB('6603','本期发生额')",
    "投资损失": "TB('6111','本期发生额')",
    "投资收益": "TB('6111','本期发生额')",
    # 存货跌价准备 = 1416 / 1461（两套变体；1471 是合同取得成本，2026-12 改正）
    "存货跌价准备": "TB('1416','本期发生额') + TB('1461','本期发生额')",
    "坏账准备": "TB('1231','本期发生额')",
    "递延所得税资产减少": "TB('1811','年初余额')-TB('1811','期末余额')",
    "递延所得税负债增加": "TB('2901','期末余额')-TB('2901','年初余额')",
    "存货的减少": "SUM_TB('1400~1499','年初余额')-SUM_TB('1400~1499','期末余额')",
    "经营性应收项目的减少": "TB('1122','年初余额')-TB('1122','期末余额')+TB('1123','年初余额')-TB('1123','期末余额')+TB('1221','年初余额')-TB('1221','期末余额')",
    "经营性应付项目的增加": "TB('2202','期末余额')-TB('2202','年初余额')+TB('2211','期末余额')-TB('2211','年初余额')+TB('2221','期末余额')-TB('2221','年初余额')+TB('2241','期末余额')-TB('2241','年初余额')",
}

# ---------------------------------------------------------------------------
# 资产减值准备表公式（国企版 企财06表）
# 行=各类减值准备，取对应备抵科目期末余额
# Requirements: 致同 2025 修订版
# ---------------------------------------------------------------------------

_IMP_SPECIAL: dict[str, str] = {
    # ── 期末余额（从备抵科目取数） ──
    # 🔴 2026-12 按标准科目表逐码改正（spec d5-d6-d7 §10，report_config IMP 行同批经同步内核发布）：原 1241 / 1412 /
    #    1522 / 1322 不存在，1471 / 1321 / 1604 / 1623 / 1632 / 1704 / 1801 / 1811 都不是减值备抵；没有备抵科目的删除。
    "坏账准备": "TB('1231','期末余额') - TB('1231-05','期末余额')",
    "应收账款坏账准备": "TB('1231-02','期末余额')",
    "其他应收款坏账准备": "TB('1231-03','期末余额')",
    "存货跌价准备": "TB('1416','期末余额') + TB('1461','期末余额')",
    "合同资产减值准备": "TB('1142','期末余额') + TB('1231-05','期末余额')",
    "债权投资减值准备": "TB('1505','期末余额')",
    "长期股权投资减值准备": "TB('1512','期末余额')",
    "投资性房地产减值准备": "TB('1527','期末余额')",
    "固定资产减值准备": "TB('1603','期末余额')",
    "持有待售资产减值准备": "TB('1482','期末余额')",
    "使用权资产减值准备": "TB('1643','期末余额') + TB('1653','期末余额')",
    "无形资产减值准备": "TB('1703','期末余额')",
    # 🔴 商誉减值准备：1712 全库零命中、1711 是商誉原值（把原值当备抵）→ 无单一科目
    #    （V138 置 NULL），删除按名条目，由派生行拦截门兜住
    # ── 本年计提（从损益科目取本期发生额） ──
    # 🔴 计提坏账走信用减值损失 6702（金融工具准则）；计提存货跌价走资产减值损失 6701
    "本年计提坏账": "TB('6702','本期发生额')",
    "本年计提存货跌价": "TB('6701','本期发生额')",
    # 🔴 6701=资产减值损失 / 6702=信用减值损失（真源）
    "信用减值损失": "TB('6702','本期发生额')",
    "资产减值损失": "TB('6701','本期发生额')",
    # ── 年初余额（从备抵科目年初取数） ──
    "坏账准备年初": "TB('1231','年初余额') - TB('1231-05','年初余额')",
    "存货跌价准备年初": "TB('1416','年初余额') + TB('1461','年初余额')",
    "固定资产减值准备年初": "TB('1603','年初余额')",
    "无形资产减值准备年初": "TB('1703','年初余额')",
    "长期股权投资减值准备年初": "TB('1512','年初余额')",
    # ── 合计行 ──
    # 各类减值准备之和（与 report_config IMP-019 同为 ROW 求和；不含「其中」行 IMP-002）
    "合计": "ROW('IMP-001') + ROW('IMP-003') + ROW('IMP-004') + ROW('IMP-005') + ROW('IMP-006') + ROW('IMP-007') + ROW('IMP-008') + ROW('IMP-009') + ROW('IMP-010') + ROW('IMP-011') + ROW('IMP-012') + ROW('IMP-013') + ROW('IMP-014') + ROW('IMP-015') + ROW('IMP-016') + ROW('IMP-017') + ROW('IMP-018')",  # noqa: E501
}


def _get_special(row_name: str, report_type: str) -> str | None:
    """从特殊公式表查找匹配。"""
    norm = _normalize_name(row_name)
    if report_type == "balance_sheet":
        return _BS_SPECIAL.get(norm)
    elif report_type == "income_statement":
        return _IS_SPECIAL.get(norm)
    elif report_type == "equity_statement":
        return _EQ_SPECIAL.get(norm)
    elif report_type in ("cash_flow_supplement", "cash_flow_statement"):
        return _CFS_INDIRECT_SPECIAL.get(norm)
    elif report_type == "impairment_provision":
        return _IMP_SPECIAL.get(norm)
    return None


# ---------------------------------------------------------------------------
# CAS 公式转换
# ---------------------------------------------------------------------------


def _build_cas_name_formulas() -> dict[str, dict[str, str | None]]:
    """从 multi_standard_report_formats.json 构建 {report_key: {normalized_name: formula}}。"""
    data = _load_json("multi_standard_report_formats.json")
    cas = data.get("standards", {}).get("CAS", {})
    result: dict[str, dict[str, str | None]] = {}
    for key, rows in cas.items():
        name_map: dict[str, str | None] = {}
        for row in rows:
            name = _normalize_name(row.get("row_name", ""))
            formula = row.get("formula")
            if name:
                name_map[name] = formula
        result[key] = name_map
    return result


def _convert_formula(formula: str | None, col: str) -> str | None:
    """将 CAS 简写公式转换为引擎可执行格式。

    TB(1001) → TB('1001','col')
    SUM_TB(14) → SUM_TB('1400~1499','col')
    ROW(X:Y) → SUM_ROW('X','Y')
    ROW(X) → ROW('X')
    """
    if not formula:
        return None
    result = formula

    # SUM_TB
    def _sum_tb(m):
        cr = m.group(1)
        if "~" in cr:
            return f"SUM_TB('{cr}','{col}')"
        p = cr
        return f"SUM_TB('{p}00~{p}99','{col}')" if len(p) == 2 else f"SUM_TB('{p}0~{p}9','{col}')"

    result = re.sub(r"SUM_TB\(([^)]+)\)", _sum_tb, result)
    # ROW range
    result = re.sub(
        r"ROW\(([A-Z]+-\d+):([A-Z]+-\d+)\)",
        lambda m: f"SUM_ROW('{m.group(1)}','{m.group(2)}')",
        result,
    )
    # ROW single
    result = re.sub(
        r"ROW\(([A-Z]+-\d+)\)",
        lambda m: f"ROW('{m.group(1)}')",
        result,
    )
    # TB (支持纯数字如 TB(1122) 和带连字符如 TB(1231-01))
    result = re.sub(
        r"TB\(([\d]+(?:-[\d]+)?)\)",
        lambda m: f"TB('{m.group(1)}','{col}')",
        result,
    )
    return result


# ---------------------------------------------------------------------------
# 合计行公式
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Fallback 公式生成（按 row_name 关键词推断科目编码）
# ---------------------------------------------------------------------------

# 行名关键词 → 科目编码映射（用于 fallback）
_NAME_TO_ACCOUNT: dict[str, str] = {
    # ===== 资产类 =====
    "货币资金": "1001",
    "库存现金": "1001",
    "银行存款": "1002",
    "其他货币资金": "1012",
    "交易性金融资产": "1101",
    "衍生金融资产": "1102",
    "应收票据": "1121",
    "应收账款": "1122",
    "应收款项融资": "1124",
    "预付款项": "1123",
    "应收利息": "1132",
    "应收股利": "1131",
    "其他应收款": "1221",
    "存货": "1401",
    "合同资产": "1141",
    "持有待售资产": "1481",
    # 🔴 一年内到期的非流动资产 / 其他流动资产：派生行无单一科目，删除（拦截门兜底）
    "债权投资": "1504",
    "其他债权投资": "1505",
    "长期应收款": "1531",
    "长期股权投资": "1511",
    "其他权益工具投资": "1503",
    "其他非流动金融资产": "1509",
    "投资性房地产": "1521",
    "固定资产": "1601",
    "在建工程": "1604",
    "固定资产清理": "1606",
    "工程物资": "1605",
    "生产性生物资产": "1621",
    "油气资产": "1631",
    "使用权资产": "1641",
    "无形资产": "1701",
    # 🔴 开发支出 = 1704（1703 实为无形资产减值准备）
    "开发支出": "1704",
    "商誉": "1711",
    "长期待摊费用": "1801",
    "递延所得税资产": "1811",
    # 🔴 其他非流动资产及其「其中：特准储备物资」不做名称级 fallback：前者是派生行，后者 1922
    #    不在平台标准科目表；具体项目按 row_code 配公式。
    # ===== 负债类 =====
    "短期借款": "2001",
    "交易性金融负债": "2101",
    # 🔴 衍生金融负债：派生行无可用单一科目，删除（拦截门兜底）
    "应付票据": "2201",
    "应付账款": "2202",
    "预收款项": "2203",
    "合同负债": "2205",
    "应付职工薪酬": "2211",
    "应交税费": "2221",
    "其他应付款": "2241",
    "应付利息": "2231",
    "应付股利": "2232",
    "持有待售负债": "2245",
    # 🔴 一年内到期的非流动负债（原写 2502 = 应付债券，同码双认领）/ 其他流动负债：
    #    派生行无单一科目，删除（拦截门兜底）
    "长期借款": "2501",
    "应付债券": "2502",
    "租赁负债": "2601",
    "长期应付款": "2701",
    # 2705 = 长期应付职工薪酬（2711 实为专项应付款，见 j_cycle_account_scope 与 L6 fallback_codes）
    "长期应付职工薪酬": "2705",
    "专项应付款": "2711",
    "预计负债": "2801",
    "递延收益": "2401",
    "递延所得税负债": "2901",
    # 🔴 其他非流动负债是跨模板歧义行，禁用名称级 fallback；项目按 row_code 覆盖。
    # 「其中：特准储备基金」的 2922 不在平台标准科目表，也不在此处全局硬编码。
    # ===== 权益类 =====
    "实收资本": "4001",
    "股本": "4001",
    "资本公积": "4002",
    # 🔴 库存股 = 4201（4003 实为其他综合收益）
    "库存股": "4201",
    "其他综合收益": "3102",
    # 🔴 专项储备 = 4301（4103 实为本年利润）
    "专项储备": "4301",
    "盈余公积": "4101",
    "一般风险准备": "4102",
    "未分配利润": "4104",
    # 🔴 少数股东权益：合并抵销派生行，无单一科目，删除（拦截门兜底）
}

# 行名关键词 → 损益科目编码映射（用于 IS fallback）
_NAME_TO_IS_ACCOUNT: dict[str, str] = {
    "营业收入": "6001",
    "主营业务收入": "6001",
    "其他业务收入": "6051",
    "营业成本": "6401",
    "主营业务成本": "6401",
    "其他业务成本": "6402",
    "税金及附加": "6403",
    "销售费用": "6601",
    "管理费用": "6602",
    "财务费用": "6603",
    "研发费用": "6604",
    "投资收益": "6111",
    "公允价值变动收益": "6101",
    # 🔴 6701=资产减值损失 / 6702=信用减值损失（真源）
    "信用减值损失": "6702",
    "资产减值损失": "6701",
    "资产处置收益": "6115",
    "其他收益": "6117",
    "营业外收入": "6301",
    "营业外支出": "6711",
    "所得税费用": "6801",
}


def _generate_fallback_formula(row_code: str, row_name: str, col: str) -> str | None:
    """根据行名关键词生成 fallback TB() 公式。

    支持 BS/EQ（期末余额）和 IS（本期发生额）两种模式。
    """
    if not row_name:
        return None
    norm = _normalize_name(row_name)

    # 先尝试 BS/EQ 类科目
    account_code = _NAME_TO_ACCOUNT.get(norm)
    if account_code:
        return f"TB('{account_code}','{col}')"

    # 再尝试 IS 类科目（损益类）
    is_account = _NAME_TO_IS_ACCOUNT.get(norm)
    if is_account:
        return f"TB('{is_account}','本期发生额')"

    return None


def _generate_sum_formula(configs: list, current_idx: int, warnings: list[str] | None = None) -> str | None:
    """为合计行自动生成 SUM_ROW 公式。

    策略：
    1. 向上查找 indent_level 更深的子行（直到遇到同级或更浅的行）
    2. 如果没有子行，查找同级行（直到遇到另一个合计行或标题行）
    3. 对找到的子行范围生成 SUM_ROW('first','last')

    约束（ADR-FHIC-23，判定在 report_total_formula_guard）：本行已有显式定义 ⇒ 不生成；
    SUM_ROW 区间含其他 is_total_row 行 ⇒ 不生成，warning 追加到 ``warnings``。
    """
    current = configs[current_idx]
    if has_explicit_formula(current):
        return None
    ci = current.indent_level
    child_codes: list[str] = []

    # 向上查找子行（indent_level > current）
    for i in range(current_idx - 1, -1, -1):
        row = configs[i]
        if row.indent_level <= ci:
            break
        # 跳过标题行（以冒号结尾的分类行）
        rn = row.row_name or ""
        if rn.endswith(":") or rn.endswith("："):
            continue
        child_codes.append(row.row_code)

    # 如果没有子行，查找同级行
    if not child_codes:
        for i in range(current_idx - 1, -1, -1):
            row = configs[i]
            if row.indent_level < ci:
                break
            if row.indent_level == ci:
                rn = row.row_name or ""
                # 遇到另一个合计行或标题行则停止
                if any(k in rn for k in ("合计", "小计", "总计", "总额")):
                    break
                if rn.endswith(":") or rn.endswith("："):
                    break
                child_codes.append(row.row_code)

    if len(child_codes) >= 2:
        if range_blocked(configs, current_idx, child_codes[-1], child_codes[0], warnings):
            return None
        return f"SUM_ROW('{child_codes[-1]}','{child_codes[0]}')"
    elif len(child_codes) == 1:
        return f"ROW('{child_codes[0]}')"
    return None


# ---------------------------------------------------------------------------
# Service 类
# ---------------------------------------------------------------------------

_TYPE_TO_CAS = {
    "balance_sheet": "BS",
    "income_statement": "IS",
    "cash_flow_statement": "CFS",
    "equity_statement": "EQ",
    "impairment_provision": "IMP",
}

# _SPECIAL 字典按报表类型的映射（用于 fill_all_formulas 注入预设公式）
_TYPE_TO_SPECIAL: dict[str, dict[str, str]] = {
    "equity_statement": _EQ_SPECIAL,
    "impairment_provision": _IMP_SPECIAL,
}

_TYPE_TO_COL = {
    "balance_sheet": "期末余额",
    "income_statement": "本期发生额",
    "cash_flow_statement": "期末余额",
    "equity_statement": "期末余额",
    "cash_flow_supplement": "期末余额",
    "impairment_provision": "期末余额",
}

_STANDARD_GROUPS = {
    "all": ["soe_consolidated", "soe_standalone", "listed_consolidated", "listed_standalone"],
    "soe": ["soe_consolidated", "soe_standalone"],
    "listed": ["listed_consolidated", "listed_standalone"],
}


class ReportFormulaService:
    """报表公式填充服务。

    幂等：已有 formula 的行跳过不覆盖。
    返回统计信息：{total, updated, skipped, coverage_pct}
    """

    def __init__(self):
        self._cas_formulas: dict[str, dict[str, str | None]] | None = None

    def _get_cas_formulas(self) -> dict[str, dict[str, str | None]]:
        """懒加载 CAS 公式映射（只读一次 JSON）。"""
        if self._cas_formulas is None:
            self._cas_formulas = _build_cas_name_formulas()
        return self._cas_formulas

    async def fill_all_formulas(
        self,
        db: AsyncSession,
        standard: str = "all",
        *,
        user_id: uuid.UUID | None = None,
    ) -> dict:
        """填充 report_config 表的 formula 字段。

        只 flush 不 commit。填出的公式按准则各做一次全局发布（spec formula-global-settings-sync R9.1：
        版本 +1、跟随全局的本项目行随之更新、本项目改过的行进待确认），不再绕过同步内核直接改准则行；
        返回值的 ``events``（有效定义变化的项目）须由调用方在 commit 之后交 ``publish_events``。

        Args:
            db: 异步数据库会话
            standard: "all" | "soe" | "listed" | 具体标准名
            user_id: 操作人（留痕）

        Returns:
            {total, updated, skipped, no_formula, coverage_pct, events, warnings}（warnings：合计行未自动生成的原因）
        """
        from app.services.formula_settings.publish import publish_global
        from app.services.formula_settings.stores import report_slot_key

        cas_formulas = self._get_cas_formulas()

        # 解析 standard 参数
        if standard in _STANDARD_GROUPS:
            standards = _STANDARD_GROUPS[standard]
        else:
            standards = [standard]

        stats = {"total": 0, "updated": 0, "skipped": 0, "no_formula": 0}
        events: list[dict] = []
        warnings: list[str] = []

        for std in standards:
            std_changes: dict[str, dict] = {}
            result = await db.execute(
                sa.select(ReportConfig).where(
                    ReportConfig.applicable_standard == std,
                    ReportConfig.is_deleted == sa.false(),
                ).order_by(ReportConfig.report_type, ReportConfig.row_number)
            )
            configs = result.scalars().all()
            if not configs:
                logger.info("fill_all_formulas: 未找到 %s 的配置行", std)
                continue

            # 按报表类型分组
            by_type: dict[str, list] = {}
            for cfg in configs:
                rt = cfg.report_type.value if hasattr(cfg.report_type, "value") else str(cfg.report_type)
                by_type.setdefault(rt, []).append(cfg)

            for report_type, type_configs in by_type.items():
                cas_key = _TYPE_TO_CAS.get(report_type, "")
                col = _TYPE_TO_COL.get(report_type, "期末余额")
                cas_map = cas_formulas.get(cas_key, {})

                for idx, cfg in enumerate(type_configs):
                    stats["total"] += 1

                    # 幂等：已有公式则跳过
                    if cfg.formula:
                        stats["skipped"] += 1
                        continue

                    row_name = cfg.row_name or ""

                    # 标题行跳过：以冒号结尾的行视为分类标题，不填充公式
                    if row_name.endswith("：") or row_name.endswith(":"):
                        stats["no_formula"] += 1
                        continue

                    norm = _normalize_name(row_name)

                    # 🔴 派生行拦截门（report-config-account-code-integrity Task 7）：
                    # 重分类/合并抵销/变动额派生行不对应单一会计科目，V138 已将其
                    # report_config.formula 置 NULL。第二写入路径若按名回填错码会**静默抹掉
                    # V138 成果**（该路径 `if cfg.formula: skip` 只填 NULL 行，恰好命中它们）。
                    # 必须在任何填充策略之前拦截 + continue（真源见
                    # four_table.report_config_account_names.DERIVED_ROW_NAMES_WITHOUT_ACCOUNT）。
                    if norm in DERIVED_ROW_NAMES_WITHOUT_ACCOUNT:
                        stats["no_formula"] += 1
                        continue

                    formula: str | None = None
                    source: str | None = None

                    # 策略 1: 特殊公式表（最高优先级）
                    formula = _get_special(row_name, report_type)
                    if formula:
                        source = "special"

                    # 策略 2: CAS 标准公式
                    if not formula and norm in cas_map:
                        raw = cas_map[norm]
                        formula = _convert_formula(raw, col)
                        if formula:
                            source = "cas"

                    # 策略 3: 合计行关键词
                    if not formula and any(kw in row_name for kw in ("合计", "小计", "总计", "总额")):
                        formula = _generate_sum_formula(type_configs, idx, warnings)
                        if formula:
                            source = "auto_total"

                    # 策略 4: is_total_row 标记
                    if not formula and cfg.is_total_row:
                        formula = _generate_sum_formula(type_configs, idx, warnings)
                        if formula:
                            source = "auto_total_flag"

                    # 策略 5: row_code 前缀匹配 TB 科目编码 (fallback)
                    # 对无公式行，尝试从 row_name 推断科目编码
                    if not formula:
                        fallback = _generate_fallback_formula(cfg.row_code, cfg.row_name, col)
                        if fallback:
                            formula = fallback
                            source = "fallback_prefix"

                    if formula:
                        slot = report_slot_key(cfg.report_type, cfg.row_code)
                        # 同一准则同一公式位有重复行时只取第一行（与读取口径一致）
                        std_changes.setdefault(slot, {
                            "slot_key": slot, "label": row_name, "expected_version": cfg.formula_version or 1,
                            "definition": {"formula": formula, "formula_source": source,
                                           "formula_category": "auto_calc"},
                        })
                        stats["updated"] += 1
                    else:
                        stats["no_formula"] += 1

            if std_changes:
                published = await publish_global(
                    db, domain="report", scope=std, changes=list(std_changes.values()), user_id=user_id,
                    source="seed", note="报表公式自动填充（只填空公式的行）",
                )
                events.extend(published.get("events") or [])

        stats["events"] = events
        stats["warnings"] = list(dict.fromkeys(warnings))  # 策略 3、4 对同一行各调一次生成器 ⇒ 去重
        for text in stats["warnings"]:
            logger.warning("fill_all_formulas: %s", text)
        # 计算覆盖率
        fillable = stats["total"] - stats["skipped"]
        coverage_pct = round(stats["updated"] / max(fillable, 1) * 100, 1)
        stats["coverage_pct"] = coverage_pct

        logger.info(
            "fill_all_formulas 完成: total=%d updated=%d skipped=%d coverage=%.1f%%",
            stats["total"],
            stats["updated"],
            stats["skipped"],
            coverage_pct,
        )
        return stats


# 模块级单例
report_formula_service = ReportFormulaService()
