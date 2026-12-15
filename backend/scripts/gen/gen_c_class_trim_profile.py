#!/usr/bin/env python
"""生成 C 类一键裁剪清单 ``backend/data/c_class_trim_profile.json``（spec c-class-one-click-trim R1）。

读 ``backend/wp_templates/D~N`` 模板的页签名，按 ``c_class_trim_profile.sheet_trim_key`` 取键，按规则与逐张判定表
分类并套用 2026-12-15 拍板结论得默认处理；K 循环程序表里标注 IPO 等的程序行另列。清单里已有条目的分类、说明与
处理保留（清单可手工调整），模板增减页签时补齐 / 删除对应条目。

用法（仓库根）：
    python backend/scripts/gen/gen_c_class_trim_profile.py            # 生成并写入
    python backend/scripts/gen/gen_c_class_trim_profile.py --check    # 只比较不写，不一致 exit 2
    python backend/scripts/gen/gen_c_class_trim_profile.py --reset    # 丢弃清单里已有的处理，按规则重来
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.services.c_class_trim_profile import (  # noqa: E402
    CYCLES, INDEX_KEY, LOCKED_CATEGORIES, NOTE_LISTED_KEY, NOTE_SOE_KEY, PROFILE_PATH,
    account_of_table, is_sheet_code, program_row_key, sheet_trim_key,
)
from app.services.procedure_scope_retention import TrimmedScope  # noqa: E402

TEMPLATES = BACKEND / "wp_templates"
DATA = BACKEND / "data"
PROFILE_VERSION = "2026-12-15"
DEFAULT_REASON = ("C 类业务（一般审计业务）风险较低，按简化方案只保留审定表、披露表、调整表、明细表、抽凭表、"
                  "截止测试表及与披露表关联的底稿表")

CATEGORY_LABELS = {
    "index": "底稿目录", "program": "程序表", "subprogram": "子程序表", "audited": "审定表", "disclosure": "披露表",
    "detail": "明细表", "adjustment": "调整表", "voucher": "抽凭表", "cutoff": "截止测试", "disc_link": "披露关联",
    "confirm": "函证", "count": "监盘盘点", "pending_keep": "待确认（建议保留）", "pending_trim": "待确认（建议裁剪）",
    "trim": "裁剪", "program_row": "IPO 等专项程序行",
}
CONFIRM_ACCOUNTS = {"D0": "收入循环函证", "E0": "银行函证", "F0": "存货循环函证", "G0": "投资循环函证",
                    "H0": "固定资产循环函证", "K0": "管理循环函证", "L0": "债务循环函证"}
#: 子程序表 → 所在组的首个编码（组内其余表全部裁剪时才随组裁剪）
SUBPROGRAM_HEAD = {"D4-22A": "D4-22", "E26A": "E1-26", "F2-21A": "F2-21", "F2-55A": "F2-55", "F2-61A": "F2-61"}
#: 拍板结论（2026-12-15）：监盘盘点只在 H 循环（固定资产、在建工程、投资性房地产、工程物资、油气、生物资产）默认裁剪
COUNT_TRIM_CYCLES = frozenset("H")
IPO_NOTE_TOKEN = "IPO"

#: 舞弊应对 / IPO 专项的名称特征词
FRAUD_TOKENS = ("IPO", "舞弊", "访谈", "核查清单", "客户信息", "供应商信息", "资金流水", "第三方回款", "经销商",
                "境外销售", "识别未披露", "开具发票", "流水双向", "董监高", "产能", "单耗", "采购价格分析",
                "单价分析", "重要供应商", "定价公允性", "现金交易分析", "银行账户分析", "存款规模")
#: 名为「检查表」但属专项检查（不是本科目的抽凭）的特征词
SPECIFIC_CHECK_TOKENS = ("关联", "挂款", "挂账", "账龄", "政策", "质押", "权属", "闲置", "逾期", "长期未收回", "适当性",
                         "保修", "弃置", "诉讼", "不再满足", "初始确认", "权益与负债", "负债与权益", "非货币性", "辞退",
                         "计提情况", "分配情况", "高新", "弥补的亏损", "委外", "研发材料", "研发人员", "未入账",
                         "供应商融资", "保理", "经营租出", "融资租出", "合同检查", "简化处理", "衍生", "委托加工")

# 逐张判定表：编码 分类 说明（说明可空；disc_link 的说明 = 它供数的附注表）。逐科目对照附注模板（上市、国企）定。
_OVERRIDES = """
D1-4 detail 兼供数「本期计提、收回或转回的坏账准备」
D1-6 trim 金融工具分类判断（业务模式）
D1-7 disc_link 期末因出票人未履约而转应收账款的票据
D1-8 disc_link 期末已背书或贴现但尚未到期的应收票据
D1-9 trim 测算复核（贴息）
D1-10 count 票据监盘：存在认定的主要证据
D1-12 disc_link 期末已质押的应收票据
D1-15 disc_link 按单项计提坏账准备的应收票据
D1-16 disc_link 本期转回或收回金额重要的坏账准备、本期实际核销
D2-3 detail 兼供数「本期计提、收回或转回的坏账准备」
D2-9 disc_link 按坏账计提方法分类披露、单项计提、组合计提项目
D2-10 pending_trim 预期信用损失率的测算依据（迁徙矩阵）；C 类可直接用既定组合比例，组合比例本期有调整时建议保留
D2-11 disc_link 转回或收回金额重要的坏账准备、本期实际核销
D2-12 disc_link 因金融资产转移而终止确认、转移且继续涉入形成的资产负债
D2-13 trim 金融工具分类判断（业务模式）
D3-5 disc_link 账龄超过 1 年的重要预收款项
D4-5 trim 会计政策检查
D4-12 pending_keep 收入确认依赖合同条款判断；收入舞弊风险推定不因 C 类免除
D4-13 trim 账面与 ERP 系统核对（信息系统专项）
D4-14 voucher 发生认定
D4-15 voucher 完整性认定（逆查）
D4-16 trim 出口收入电子口岸核对（有出口收入时再恢复）
D4-19 trim 销售折扣与折让专项
D4-20 trim 销售退货专项
D4-21 trim 关联方检查
D4-33 trim 分析程序
D4-34 trim 测算复核（其他业务合同）
D4-35 voucher 其他业务收入
D5-4 pending_keep 以公允价值计量，测算结果直接决定账面价值
D6-3 detail 兼供数「本期计提、收回或转回的合同资产减值准备」
D6-8 disc_link 减值准备计提情况、单项计提、组合计提项目
D6-9 disc_link 本期计提、收回或转回的合同资产减值准备情况
D7-5 disc_link 账龄超过 1 年的重要合同负债
E1-6 pending_keep 银行存款存在认定的核心程序，C 类也应执行
E1-7 count 库存现金监盘
E1-8 count 库存现金监盘（外币）
E1-9 count 银行存单盘点
E1-10 pending_keep 银行账户完整性（账外账户）
E1-11 trim 管理层声明类附表
E1-18 trim 企业信用报告查询（借款、担保完整性；有借款时建议恢复）
E1-19 trim 企业信用报告与账面核对
E1-20 trim 测算复核（应计利息）
E1-23 voucher 收支检查
E1-27 trim 舞弊应对 / IPO 专项
E1-28 trim 舞弊应对 / IPO 专项
F1-5 disc_link 账龄超过 1 年的重要预付款项
F2-9 detail
F2-10 detail
F2-11 detail
F2-12 detail
F2-13 detail
F2-16 trim 会计政策检查
F2-24 count 账面与仓储台账核对（监盘组）
F2-25 count 抽盘结果汇总（监盘组）
F2-26 count 盘点倒轧（监盘组）
F2-33 voucher 采购入库
F2-34 voucher 材料领用
F2-35 trim 委托加工物资专项
F2-38 pending_trim 计价测试：存货计价的主要证据，存货重要时建议保留
F2-39 pending_trim 计价测试（先进先出）
F2-40 pending_trim 计价测试（标准成本差异）
F2-41 pending_trim 计价测试附表（生产成本）
F2-42 pending_trim 计价测试附表（直接人工）
F2-43 pending_trim 计价测试附表（制造费用）
F2-44 pending_trim 计价测试附表（成本分配）
F2-47 disc_link 存货跌价准备及合同履约成本减值准备、按组合计提存货跌价准备
F2-48 disc_link 按库龄组合计提存货跌价准备
F2-49 disc_link 存货跌价准备本期转回或转销
F2-55 detail 合同履约成本构成（无该类余额时整组可裁）
F2-56 voucher 合同履约成本
F2-57 disc_link 合同履约成本减值准备
F2-58 trim 亏损合同测算
F3-4 trim 测算复核（票据利息）
F3-5 trim 逾期票据专项（附注无对应表）
F4-5 disc_link 账龄超过 1 年的重要应付账款
F4-7 cutoff 查找未入账负债（完整性 / 截止）
F4-9 pending_trim 供应商融资安排（有该业务时需披露，建议按实际恢复）
F5-6 pending_keep 营业成本没有单独的抽凭表，数量核对是成本结转的主要测试
F5-7 trim 成本倒轧（分析）
F5-8 trim 重大调整专项
"""
_OVERRIDES += """
G1-4 detail 结存表（持仓增减变动）
G1-5 trim 测算复核（收益）
G1-6 pending_keep 以公允价值计量，测试结果直接决定账面价值
G1-7 trim 第三层次调节（仅有第三层次时需要）
G1-11 count 有价证券监盘
G1-12 count 盘点倒轧
G1-13 voucher
G2-3 detail 兼供数坏账准备
G2-5 trim 测算复核（利息）
G2-6 disc_link 重要逾期利息
G2-7 disc_link 应收利息坏账准备
G3-4 voucher 测算及检查
G3-5 disc_link 重要的账龄超过 1 年的应收股利
G4-4 trim 测算复核（利息）
G4-7 count 有价证券盘点
G4-8 count 盘点倒轧
G4-9 disc_link 期末 / 上年年末处于第一、二、三阶段的减值准备
G4-10 disc_link 债权投资减值准备本期变动情况
G4-11 trim 预期信用损失计量测试
G4-12 disc_link 本期实际核销的债权投资、重要核销
G5-5 trim 测算复核（未实现融资收益-租赁）
G5-6 trim 测算复核（未实现融资收益-销售）
G5-7 trim 保理专项
G5-9 trim 三阶段划分（长期应收款附注无阶段表）
G5-10 disc_link 坏账准备计提情况、单项计提、组合计提
G5-11 disc_link 本期实际核销的长期应收款
G6-3 detail 兼供数减值准备
G6-5 pending_keep 以公允价值计量，测试结果直接决定账面价值
G6-6 trim 测算复核（利息）
G6-9 count 有价证券盘点
G6-10 count 盘点倒轧
G6-11 disc_link 期末 / 上年年末处于第一、二、三阶段的减值准备
G6-12 disc_link 其他债权投资减值准备本期变动情况
G6-13 trim 预期信用损失计量测试
G6-14 disc_link 本期实际核销的其他债权投资、重要核销
G7-4 trim 被投资单位基本信息（「在其他主体中的权益」章节另行编制）
G7-5 pending_keep 权益法核算的数据来源，也供「重要合营 / 联营企业主要财务信息」披露
G7-7 trim 初始判断
G7-8 trim 子公司初始计量（同控）
G7-9 trim 子公司初始计量（非同控）
G7-10 trim 子公司后续计量
G7-11 trim 处置子公司
G7-12 trim 处置子公司（一揽子）
G7-13 trim 合营联营投资成本测试
G7-14 disc_link 长期股权投资变动表（权益法下确认的投资损益、其他综合收益、其他权益变动）
G7-15 trim 未实现内部交易抵销
G7-16 trim 未确认投资损失
G7-17 pending_trim 减值测试（变动表「计提减值准备」列；有减值迹象时保留）
G8-4 pending_keep 以公允价值计量，测试结果直接决定账面价值
G9-4 pending_keep 以公允价值计量，测试结果直接决定账面价值
G9-5 trim 第三层次调节
G10-5 pending_keep 以公允价值计量，测试结果直接决定账面价值
G10-6 trim 第三层次调节
G11-2 detail
G12-4 trim 测算复核（公允价值）
G12-5 trim 风险净敞口专项
H1-4 disc_link 暂时闲置的固定资产情况
H1-14 trim 减值测算（有减值迹象时恢复）
H1-16 disc_link 未办妥产权证书的固定资产情况
H1-17 disc_link 未办妥产权证书的固定资产情况
H1-19 disc_link 通过经营租赁租出的固定资产
H1-20 trim 融资租出专项
H2-5 trim 转固时点专项
H2-6 trim 工程审核记录
H2-7 trim 工程造价比较（分析）
H2-10 disc_link 重要在建工程项目变动情况（利息资本化列）
H2-11 disc_link 重要在建工程项目变动情况（利息资本化列）
H2-15 disc_link 在建工程减值准备情况
H3-6 trim 互转审核
H3-8 pending_keep 公允价值模式下复核结果直接决定账面价值（成本模式可裁）
H3-12 disc_link 未办妥产权证书的投资性房地产
H3-14 trim 测算复核（租金收入）
H5-4 trim 闲置检查（油气附注无对应表）
H5-16 trim 权属专项（油气附注无对应表）
H5-18 trim 经营租出专项
H5-19 trim 融资租出专项
H7-13 pending_keep 公允价值模式下复核结果直接决定账面价值（成本模式可裁）
H7-14 trim 互转审核
H8-4 trim 租赁识别
H8-5 trim 租赁期确定
H8-6 pending_keep 使用权资产 / 租赁负债金额的计算依据
H8-7 trim 租赁变更专项
H8-13 trim 简化处理租赁（「租赁」章节另行编制）
H9-3 detail 未确认融资费用
"""
_OVERRIDES += """
I1-6 voucher 减少明细
I1-7 trim 使用寿命复核
I1-8 disc_link 未办妥产权证书的土地使用权情况
I1-12 trim 减值测试（有减值迹象时恢复）
I2-6 disc_link 重要的资本化研发项目（资本化开始时点、依据）
I2-7 detail 研发项目构成
I2-15 disc_link 开发支出减值准备
I3-4 trim 入账价值测算（本期新增商誉时恢复）
I3-6 disc_link 商誉减值准备、商誉减值测试关键假设
I3-7 pending_keep 商誉每年须做减值测试（企业会计准则第 8 号），可收回金额是结论依据
I3-8 pending_trim 复核公司减值测试过程（与 I3-7 二选一即可）
J1-6 pending_trim 薪酬计提检查（短期薪酬变动表本期增加的依据）
J1-8 voucher
J2-4 pending_trim 设定受益计划计提检查
J3-1 audited 股份支付情况表（本科目无审定表）
K1-3 detail 兼供数坏账准备
K1-5 trim 大额款项分析（前五名取自明细表）
K1-7 disc_link 期末 / 上年年末处于第一、二、三阶段的坏账准备
K1-8 disc_link 本期计提、收回或转回的坏账准备情况
K1-9 disc_link 本期实际核销的其他应收款、重要核销
K1-10 trim 长期未收回专项
K2-4 disc_link 合同取得成本
K2-5 trim 测算复核（摊销）
K3-4 trim 大额款项分析
K3-5 disc_link 账龄超过 1 年的重要其他应付款
K5-4 pending_trim 产品质量保证（有该类预计负债时保留）
K5-5 pending_trim 弃置费用（有该类预计负债时保留）
K5-6 pending_keep 未决诉讼：审计准则要求了解诉讼与索赔，有诉讼时必须保留
K6-4 trim 初始确认检查
K6-5 disc_link 持有待售资产减值准备
K6-6 disc_link 持有待售处置组减值
K6-7 trim 不再满足持有待售专项
K7-4 disc_link 计入递延收益的政府补助（本期计入损益金额）
K8-5 trim 合同检查（抽凭以 K8-8 为准）
K9-5 trim 合同检查（抽凭以 K9-8 为准）
K10-4 disc_link 采用总额法计入当期损益的政府补助情况
K10-5 disc_link 应收政府补助情况
L1-4 pending_keep 征信报告核对：借款、担保完整性
L1-5 trim 测算复核（利息）
L1-6 trim 贷款合同专项（抽凭以 L1-9 为准）
L1-7 disc_link 已逾期未偿还的短期借款情况
L1-8 disc_link 借款分类（质押 / 抵押 / 保证 / 信用）、所有权受限资产
L3-4 pending_keep 征信报告核对：借款、担保完整性
L3-5 trim 测算复核（利息）
L3-6 trim 贷款合同专项（抽凭以 L3-9 为准）
L3-7 trim 逾期专项（长期借款附注无逾期表）
L3-8 disc_link 借款分类（质押 / 抵押 / 保证 / 信用）、所有权受限资产
L4-6 trim 初始计量
L4-7 disc_link 应付债券的增减变动（按面值计提利息、溢折价摊销）
L4-8 trim 账面核对
L5-5 trim 测算复核（未确认融资费用）
L8-4 trim 测算复核（利息支出）
M1-4 trim 外币汇率测算
M1-5 trim 测算复核（股利）
M2-4 trim 外币汇率测算
M3-4 trim 外币汇率测算
M5-4 trim 计提重算
M7-4 trim 计提测试
M7-5 voucher 支出检查
M8-4 trim 计提测试
M9-4 trim 核对表（附注按明细表）
N1-4 disc_link 未经抵销的递延所得税资产和递延所得税负债
N1-5 disc_link 未确认递延所得税资产的可抵扣亏损到期情况
N5-4 disc_link 所得税费用明细（当期所得税费用）
N5-5 disc_link 会计利润与所得税费用调整过程
N5-6 trim 税收优惠专项
N5-6-1 trim 加计扣除专项
N5-6-2 trim 高新技术企业认定专项
N5-7 trim 财产损失专项
N5-8 disc_link 所得税费用明细（递延所得税费用）
"""


def _parse_overrides(text: str) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        parts = line.split(maxsplit=2)
        if not parts:
            continue
        if len(parts) < 2:
            raise ValueError(f"判定表缺分类：{line}")
        code, category, note = parts[0], parts[1], parts[2] if len(parts) > 2 else ""
        if category not in CATEGORY_LABELS:
            raise ValueError(f"判定表分类不合法：{line}")
        if code in out:
            raise ValueError(f"判定表编码重复：{code}")
        out[code] = (category, note)
    return out


OVERRIDES = _parse_overrides(_OVERRIDES)


def _trim_note(name: str) -> str:
    if any(t in name for t in FRAUD_TOKENS):
        return "舞弊应对 / IPO 专项"
    for keys, why in ((("业务模式", "合同现金流量", "适当性"), "金融工具分类判断"), (("分析",), "分析程序"),
                      (("政策",), "会计政策检查"), (("关联",), "关联方检查"),
                      (("测算", "测试", "复核", "计算", "折旧", "摊销"), "测算复核")):
        if any(k in name for k in keys):
            return why
    return "专项检查"


def classify(account: str, key: str, name: str) -> tuple[str, str]:
    """一张页签的（分类, 说明）：逐张判定表优先，其余按名称规则。"""
    if key == INDEX_KEY:
        return "index", ""
    if key in (NOTE_LISTED_KEY, NOTE_SOE_KEY):
        return "disclosure", ""
    if key in OVERRIDES:
        return OVERRIDES[key]
    if key in SUBPROGRAM_HEAD:
        return "subprogram", f"随 {SUBPROGRAM_HEAD[key]} 所在组"
    if "程序表" in name or "实质性程序" in name:
        return "program", ""
    if account in CONFIRM_ACCOUNTS:
        return "confirm", "函证底稿（准则要求）"
    if "审定表" in name:
        return "audited", ""
    if "调整分录" in name:
        return "adjustment", ""
    if "截止" in name:
        return "cutoff", ""
    if "监盘" in name or "盘点" in name:
        return "count", ""
    if any(t in name for t in FRAUD_TOKENS):
        return "trim", "舞弊应对 / IPO 专项"
    if any(k in name for k in ("明细表", "明细汇总表", "明细分析表", "结存表")):
        return "detail", ""
    if any(k in name for k in ("检查表", "检查情况表", "针对性检查")) and not any(q in name for q in SPECIFIC_CHECK_TOKENS):
        return "voucher", ""
    return "trim", _trim_note(name)


def default_trim(category: str, cycle: str) -> bool:
    """拍板结论（2026-12-15）下的默认处理；子程序表另按组判定。"""
    if category in ("trim", "pending_trim", "program_row"):
        return True
    return category == "count" and cycle in COUNT_TRIM_CYCLES


def workbook_sheet_names(path: Path) -> list[str]:
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("xl/workbook.xml"))
    ns = {"m": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    sheets = root.findall("m:sheets/m:sheet", ns) if ns else root.findall("sheets/sheet")
    return [str(s.get("name") or "") for s in sheets]


def scan_templates(root: Path = TEMPLATES) -> list[tuple[str, list[str]]]:
    """[(相对路径, 页签名…)]，按循环与文件名排序；跳过 Office 临时文件与非 xlsx。"""
    out: list[tuple[str, list[str]]] = []
    for cycle in CYCLES:
        for f in sorted((root / cycle).rglob("*.xlsx")):
            if not f.name.startswith("~$"):
                out.append((f.relative_to(root).as_posix(), workbook_sheet_names(f)))
    return out


def _code_sort_key(key: str) -> tuple:
    m = re.match(r"^([A-N])(\d+)((?:-\d+)*)(A?)$", key)
    if not m:
        return ("~", 0, (), key)
    return (m.group(1), int(m.group(2)), tuple(int(x) for x in m.group(3).split("-")[1:]), m.group(4))


_HEAD_ORDER = {"index": 0, "program": 1, "subprogram": 2, "disclosure": 3}


def _sheet_order(entry: dict) -> tuple:
    rank = _HEAD_ORDER.get(entry["category"], 4)
    note_rank = 0 if entry["key"] == NOTE_LISTED_KEY else 1
    return (rank, note_rank if rank == 3 else 0, _code_sort_key(entry["key"]))


def _account_names() -> dict[str, str]:
    mappings = json.loads((DATA / "wp_account_mapping.json").read_text(encoding="utf-8"))["mappings"]
    names = {m["wp_code"]: str(m.get("account_name") or m.get("wp_name") or "") for m in mappings
             if re.fullmatch(r"[A-N]\d+", str(m.get("wp_code") or ""))}
    names.update(CONFIRM_ACCOUNTS)
    return names


def _library_scope() -> TrimmedScope:
    lib = json.loads((DATA / "gt_template_library.json").read_text(encoding="utf-8-sig"))["templates"]
    return TrimmedScope.from_rows((i.get("code") or i.get("wp_code"), "execute") for i in lib)


def _ipo_program_rows() -> dict[str, list[dict]]:
    """K 循环等程序表里标注 IPO 等的程序行：{科目: [行…]}。"""
    raw = json.loads((DATA / "procedure_table_templates.json").read_text(encoding="utf-8-sig"))
    tables = {k: v for k, v in raw.items() if isinstance(v, dict) and isinstance(v.get("items"), list)}
    tables.update({k: v for k, v in (raw.get("tables") or {}).items() if isinstance(v, dict)})
    out: dict[str, list[dict]] = {}
    for table, spec in sorted(tables.items(), key=lambda kv: _code_sort_key(kv[0])):
        account = account_of_table(table)
        if account[:1] not in CYCLES:
            continue
        for item in spec.get("items") or []:
            note = str(item.get("applicable_note") or "")
            if IPO_NOTE_TOKEN not in note:
                continue
            content = " ".join(str(item.get("content") or "").split())
            out.setdefault(account, []).append({
                "key": program_row_key(table, item["seq"]), "table": table, "seq": int(item["seq"]),
                "content": content[:60] + ("…" if len(content) > 60 else ""), "category": "program_row",
                "note": note, "trim": True,
            })
    return out


def _existing_decisions(existing: dict | None) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for account in (existing or {}).get("accounts") or []:
        for entry in (account.get("sheets") or []) + (account.get("program_rows") or []):
            out[(account["code"], entry["key"])] = entry
    return out


def build_profile(scanned: list[tuple[str, list[str]]], existing: dict | None = None) -> dict:
    """按模板页签生成清单；``existing`` 里已有条目的分类、说明、处理保留（``None`` = 全部按规则）。"""
    names_of = _account_names()
    keep = _existing_decisions(existing)
    file_account = {rel: (re.match(r"^([A-N]\d+)", Path(rel).stem) or [None, ""])[1] for rel, _ in scanned}
    known = {a for a in file_account.values() if a}
    sheets: dict[str, dict[str, dict]] = {}
    for rel, tabs in sorted(scanned, key=lambda x: -len(x[1])):  # 合并册在前，保留模板的自然顺序
        for tab in tabs:
            key = sheet_trim_key(tab)
            if key is None:
                continue
            owner = file_account[rel]
            if is_sheet_code(key) and account_of_table(key) in known:
                owner = account_of_table(key)
            entry = sheets.setdefault(owner, {}).get(key)
            if entry is None:
                category, note = classify(owner, key, tab.strip())
                entry = sheets[owner][key] = {"key": key, "names": [], "category": category, "note": note}
            if tab.strip() not in entry["names"]:
                entry["names"].append(tab.strip())
    scope = _library_scope()
    rows_by_account = _ipo_program_rows()
    accounts: list[dict] = []
    for code in sorted(sheets, key=_code_sort_key):
        entries = sorted(sheets[code].values(), key=_sheet_order)
        for entry in entries:
            old = keep.get((code, entry["key"]))
            if old and old.get("category") in CATEGORY_LABELS:
                entry.update(category=old["category"], note=old.get("note") or "", trim=bool(old.get("trim")))
            else:
                entry["trim"] = default_trim(entry["category"], code[:1])
            if entry["category"] in ("index", "program", "audited", "disclosure"):
                entry["trim"] = False
        by_key = {e["key"]: e for e in entries}
        for entry in entries:
            if entry["category"] != "subprogram":
                continue
            head = scope.decided_by(SUBPROGRAM_HEAD.get(entry["key"], ""))
            group = [k for k, e in by_key.items() if is_sheet_code(k) and e["category"] != "subprogram"
                     and (d := scope.decided_by(k)) is not None and head is not None and d[0] == head[0]]
            entry["group"] = group
            entry["trim"] = bool(group) and all(by_key[k]["trim"] for k in group)
        program_rows = rows_by_account.get(code, [])
        for row in program_rows:
            old = keep.get((code, row["key"]))
            if old is not None:
                row["trim"] = bool(old.get("trim"))
        account = {"code": code, "name": names_of.get(code) or code, "cycle": code[:1], "sheets": entries}
        if program_rows:
            account["program_rows"] = program_rows
        accounts.append(account)
    return {
        "version": PROFILE_VERSION,
        "description": "C 类一键裁剪按科目清单（spec c-class-one-click-trim）；由 backend/scripts/gen/"
                       "gen_c_class_trim_profile.py 生成，可手工调整分类 / 说明 / 处理，重新生成时保留",
        "default_reason": DEFAULT_REASON,
        "categories": {c: {"label": label, "locked": c in LOCKED_CATEGORIES} for c, label in CATEGORY_LABELS.items()},
        "accounts": accounts,
    }


def render(profile: dict) -> str:
    return json.dumps(profile, ensure_ascii=False, indent=1) + "\n"


def summarize(profile: dict) -> dict[str, int]:
    """计数摘要（报告与测试用）：科目数、页签数、各分类张数、默认裁剪张数、程序行数。"""
    counts: dict[str, int] = {"accounts": len(profile["accounts"]), "sheets": 0, "trim": 0, "program_rows": 0}
    for account in profile["accounts"]:
        for entry in account["sheets"]:
            counts["sheets"] += 1
            counts["trim"] += int(entry["trim"])
            counts[f"cat:{entry['category']}"] = counts.get(f"cat:{entry['category']}", 0) + 1
        counts["program_rows"] += len(account.get("program_rows") or [])
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="只比较不写；不一致 exit 2")
    parser.add_argument("--reset", action="store_true", help="丢弃清单里已有的处理，按规则与判定表重来")
    parser.add_argument("--output", type=Path, default=PROFILE_PATH)
    args = parser.parse_args(argv)
    existing = None
    if args.output.exists() and not args.reset:
        existing = json.loads(args.output.read_text(encoding="utf-8"))
    text = render(build_profile(scan_templates(), existing))
    current = args.output.read_text(encoding="utf-8") if args.output.exists() else ""
    if args.check:
        if text != current:
            print(f"清单与模板不一致：{args.output}（请运行 gen_c_class_trim_profile.py 重新生成）", file=sys.stderr)
            return 2
        print(f"清单与模板一致：{args.output}")
        return 0
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(summarize(json.loads(text)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
