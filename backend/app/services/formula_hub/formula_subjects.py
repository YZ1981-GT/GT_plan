"""公式中心科目（Subject）登记（spec formula-center-generalization-and-coverage C1，R2.1 / R4.1 / R5.1）。

每个接入公式元数据机制的科目登记一项 :class:`SubjectSpec`，各层实现用「模块路径:属性名」字符串登记、用时经
:func:`resolve` 懒加载：``formula_push.rules`` 与 ``checklist_*`` 都会 import 本模块，不能在 import 时拉起实例服务。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_meta`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.formula_hub import formula_meta

_HUB = "app.services.formula_hub"


@dataclass(frozen=True)
class SubjectSpec:
    #: 科目代号（= 底稿编码 = 元数据文件名去扩展名的大写）
    code: str
    #: 页签名 → 本科目子表编码
    sheet_resolver: str
    #: 与另一张表共用条目的表映射（无共用登记填 ``""``）
    shared_sheets: str = ""
    #: 展开插件（``@expand`` 名 → 插件）
    expand_plugins: tuple[str, ...] = ()
    #: 读 checklist 后算插件所需事实；None = 不读 checklist
    facts_loader: str | None = None
    #: 本科目值绑定（``formula_value_bindings.SubjectBindings``）
    bindings: str = ""
    #: 勾稽产出 ``subject_checks(entries, tb_rows)``；None = 本科目无勾稽
    check_producer: str | None = None
    #: 本科目值来源条目前缀（来源标签按前缀找科目；守卫用来查跨科目撞键）
    item_prefixes: tuple[str, ...] = ()
    #: 在公式中心单独成节点的非编码表（不归审定表 ``{code}-1``）；全册顺序排在编码表之后、其余非编码表之前，
    #: 之间按本元组顺序。这些是页面自带页签、不在底稿页签清册里 ⇒ 实例清单视为始终可见（不按清册过滤）
    own_node_sheets: tuple[str, ...] = ()


#: D2「截止测试」页签单独成节点（用户 2026-12-14 决定）；它是宿主自带的 HTML 页签、不在底稿页签清册里，
#: 实例清单不按清册过滤这类表（``formula_instance._canonical_sheets``）
D2_OWN_NODE_SHEETS: tuple[str, ...] = ("截止测试",)


SUBJECTS: dict[str, SubjectSpec] = {
    "D1": SubjectSpec(
        code="D1",
        sheet_resolver=f"{_HUB}.d1_formula_instance:resolve_d1_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d1:D1_SHARED_SHEETS",
        expand_plugins=(f"{_HUB}.d1_formula_instance:NOTE_TYPE_PLUGIN", f"{_HUB}.d1_formula_instance:AGING_PLUGIN"),
        facts_loader=f"{_HUB}.d1_formula_instance:facts_loader",
        bindings=f"{_HUB}.d1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d1_disclosure_extract:subject_checks",
        item_prefixes=("D1-",),
    ),
    # spec formula-center-generalization-and-coverage 任务 15.1：D2 无展开维度、不读 checklist
    "D2": SubjectSpec(
        code="D2",
        sheet_resolver=f"{_HUB}.d2_formula_instance:resolve_d2_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D2_SHARED_SHEETS",
        bindings=f"{_HUB}.d2_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d2_extra_checks:subject_checks",
        item_prefixes=("D2-",),
        own_node_sheets=D2_OWN_NODE_SHEETS,
    ),
    # spec d3-value-coverage-and-crosscheck 任务 3：D3 已登记账龄↔试算表结构化勾稽（方向 a，两侧同源已核实）；
    # 无展开维度、不读 checklist
    "D3": SubjectSpec(
        code="D3",
        sheet_resolver=f"{_HUB}.d3_formula_instance:resolve_d3_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D3_SHARED_SHEETS",
        bindings=f"{_HUB}.d3_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d3_aging_tb_check:subject_checks",
        item_prefixes=("D3-",),
    ),
    # spec formula-center-subject-rollout 批 1：D6/D7 无展开维度、不读 checklist；
    # D4 / D5 的勾稽产出见 spec d4-formula-second-tier / P1a（d4_extra_checks / d5_extra_checks）；
    # D6 勾稽产出见 spec d6-value-coverage-and-crosscheck R1（d6_extra_checks）
    "D4": SubjectSpec(
        code="D4",
        sheet_resolver=f"{_HUB}.d4_formula_instance:resolve_d4_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D4_SHARED_SHEETS",
        bindings=f"{_HUB}.d4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d4_extra_checks:subject_checks",
        item_prefixes=("D4-",),
    ),
    "D5": SubjectSpec(
        code="D5",
        sheet_resolver=f"{_HUB}.d5_formula_instance:resolve_d5_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D5_SHARED_SHEETS",
        bindings=f"{_HUB}.d5_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d5_extra_checks:subject_checks",
        item_prefixes=("D5-",),
    ),
    # spec d6-value-coverage-and-crosscheck R1：D6 已登记六条结构化勾稽（d6_extra_checks，warn=False 留痕级）
    "D6": SubjectSpec(
        code="D6",
        sheet_resolver=f"{_HUB}.d6_formula_instance:resolve_d6_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D6_SHARED_SHEETS",
        bindings=f"{_HUB}.d6_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d6_extra_checks:subject_checks",
        item_prefixes=("D6-",),
    ),
    # spec d-cycle-formula-second-tier-closure R1：D7 六条结构化勾稽（d7_extra_checks，warn=False 留痕级）
    "D7": SubjectSpec(
        code="D7",
        sheet_resolver=f"{_HUB}.d7_formula_instance:resolve_d7_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D7_SHARED_SHEETS",
        bindings=f"{_HUB}.d7_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d7_extra_checks:subject_checks",
        item_prefixes=("D7-",),
    ),
    # spec formula-center-subject-rollout 批 2：E1 / F1~F5 无展开维度、不读 checklist、无勾稽产出。
    # E1 另有运行时动态条目（TB 核对 / 四表叶子取数）与 F2 灰度动态条目，接线保留在
    # wp_formula._build_surfaced_formulas（META_SUBJECTS 分支追加，不整段短路）。
    # 2026-12-17：E1 已补四条结构化勾稽（e1_extra_checks，warn=False 留痕级，参照 D5/D6 样板）
    "E1": SubjectSpec(
        code="E1",
        sheet_resolver=f"{_HUB}.e1_formula_instance:resolve_e1_sheet_code",
        bindings=f"{_HUB}.e1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.e1_extra_checks:subject_checks",
        item_prefixes=("E1-",),
    ),
    # spec f-cycle-formula-second-tier-closure R2：F1 两条结构化勾稽（f_extra_checks，warn=False 留痕级）
    "F1": SubjectSpec(
        code="F1",
        sheet_resolver=f"{_HUB}.f1_formula_instance:resolve_f1_sheet_code",
        bindings=f"{_HUB}.f1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.f_extra_checks:f1_subject_checks",
        item_prefixes=("F1-",),
    ),
    # F2 元数据无附注条目、旧目录的 F2-4/6/8/9→F2-3 等共用映射在元数据里没有对应表 ⇒ 无 shared 登记
    "F2": SubjectSpec(
        code="F2",
        sheet_resolver=f"{_HUB}.f2_formula_instance:resolve_f2_sheet_code",
        bindings=f"{_HUB}.f2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("F2-",),
    ),
    # spec f-cycle-formula-second-tier-closure R2：F3 两条结构化勾稽（f_extra_checks，warn=False 留痕级）
    "F3": SubjectSpec(
        code="F3",
        sheet_resolver=f"{_HUB}.f3_formula_instance:resolve_f3_sheet_code",
        shared_sheets="app.routers.wp_surfaced_f:F3_SHARED_SHEETS",
        bindings=f"{_HUB}.f3_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.f_extra_checks:f3_subject_checks",
        item_prefixes=("F3-",),
    ),
    # F4 两版附注计算不同（上市按性质、国企按账龄），各有条目、不共用
    # spec f-cycle-formula-second-tier-closure R2：F4 两条结构化勾稽（f_extra_checks，warn=False 留痕级）
    "F4": SubjectSpec(
        code="F4",
        sheet_resolver=f"{_HUB}.f4_formula_instance:resolve_f4_sheet_code",
        bindings=f"{_HUB}.f4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.f_extra_checks:f4_subject_checks",
        item_prefixes=("F4-",),
    ),
    # F5 没有附注页签
    # spec f-cycle-formula-second-tier-closure R2：F5 三条结构化勾稽（f_extra_checks，warn=False 留痕级）
    "F5": SubjectSpec(
        code="F5",
        sheet_resolver=f"{_HUB}.f5_formula_instance:resolve_f5_sheet_code",
        bindings=f"{_HUB}.f5_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.f_extra_checks:f5_subject_checks",
        item_prefixes=("F5-",),
    ),
    # spec formula-center-subject-rollout 批 3：G1~G14 无展开维度、不读 checklist、无勾稽产出；
    # 共享库 G 系值来源现扫 0 条（2026-12-16）⇒ 全部 REALTIME，键清单为空即不登记绑定。
    # spec g-cycle-formula-second-tier-closure 波次 4：G1/G4/G5/G6 结构化勾稽
    # （g_extra_checks，warn=False 留痕级）；G2/G3/G7~G14 无勾稽产出方（CHECK_FACTS 裁决），不登记。
    "G1": SubjectSpec(
        code="G1",
        sheet_resolver=f"{_HUB}.g1_formula_instance:resolve_g1_sheet_code",
        bindings=f"{_HUB}.g1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.g_extra_checks:g1_subject_checks",
        item_prefixes=("G1-",),
    ),  # 交易性金融资产
    "G2": SubjectSpec(
        code="G2",
        sheet_resolver=f"{_HUB}.g2_formula_instance:resolve_g2_sheet_code",
        bindings=f"{_HUB}.g2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G2-",),
    ),  # 应收利息
    "G3": SubjectSpec(
        code="G3",
        sheet_resolver=f"{_HUB}.g3_formula_instance:resolve_g3_sheet_code",
        bindings=f"{_HUB}.g3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G3-",),
    ),  # 应收股利
    "G4": SubjectSpec(
        code="G4",
        sheet_resolver=f"{_HUB}.g4_formula_instance:resolve_g4_sheet_code",
        bindings=f"{_HUB}.g4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.g_extra_checks:g4_subject_checks",
        item_prefixes=("G4-",),
    ),  # 债权投资（三宿主 Main/Ecl/Sppi）
    "G5": SubjectSpec(
        code="G5",
        sheet_resolver=f"{_HUB}.g5_formula_instance:resolve_g5_sheet_code",
        bindings=f"{_HUB}.g5_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.g_extra_checks:g5_subject_checks",
        item_prefixes=("G5-",),
    ),  # 长期应收款
    "G6": SubjectSpec(
        code="G6",
        sheet_resolver=f"{_HUB}.g6_formula_instance:resolve_g6_sheet_code",
        bindings=f"{_HUB}.g6_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.g_extra_checks:g6_subject_checks",
        item_prefixes=("G6-",),
    ),  # 其他债权投资（三宿主 Main/Ecl/Sppi）
    "G7": SubjectSpec(
        code="G7",
        sheet_resolver=f"{_HUB}.g7_formula_instance:resolve_g7_sheet_code",
        bindings=f"{_HUB}.g7_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G7-",),
    ),  # 长期股权投资（三宿主 Main/EquityMethod/EquitySubsidiary）
    "G8": SubjectSpec(
        code="G8",
        sheet_resolver=f"{_HUB}.g8_formula_instance:resolve_g8_sheet_code",
        bindings=f"{_HUB}.g8_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G8-",),
    ),  # 其他权益工具投资
    "G9": SubjectSpec(
        code="G9",
        sheet_resolver=f"{_HUB}.g9_formula_instance:resolve_g9_sheet_code",
        bindings=f"{_HUB}.g9_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G9-",),
    ),  # 其他非流动金融资产
    "G10": SubjectSpec(
        code="G10",
        sheet_resolver=f"{_HUB}.g10_formula_instance:resolve_g10_sheet_code",
        bindings=f"{_HUB}.g10_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G10-",),
    ),  # 交易性金融负债
    "G11": SubjectSpec(
        code="G11",
        sheet_resolver=f"{_HUB}.g11_formula_instance:resolve_g11_sheet_code",
        bindings=f"{_HUB}.g11_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G11-",),
    ),  # 投资收益
    "G12": SubjectSpec(
        code="G12",
        sheet_resolver=f"{_HUB}.g12_formula_instance:resolve_g12_sheet_code",
        bindings=f"{_HUB}.g12_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G12-",),
    ),  # 套期
    "G13": SubjectSpec(
        code="G13",
        sheet_resolver=f"{_HUB}.g13_formula_instance:resolve_g13_sheet_code",
        bindings=f"{_HUB}.g13_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G13-",),
    ),  # 公允价值变动损益
    "G14": SubjectSpec(
        code="G14",
        sheet_resolver=f"{_HUB}.g14_formula_instance:resolve_g14_sheet_code",
        bindings=f"{_HUB}.g14_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("G14-",),
    ),  # 信用减值损失
    # spec formula-center-subject-rollout 批 4：H1~H10 无展开维度、不读 checklist；
    # H 系附注条目用 h{c}-note.* 各挂各表、不共用 ⇒ 无 shared_sheets 登记。
    # spec h-cycle-formula-second-tier-closure R3：H1/H2/H5/H8 登记 check_producer（h{c}_extra_checks，
    # warn=False 留痕级）；H3/H4/H6/H9/H10 无勾稽产出方（波次 1~3 裁决）、H7 审定表前端未实现 ⇒ 不登记。
    "H1": SubjectSpec(
        code="H1",
        sheet_resolver=f"{_HUB}.h1_formula_instance:resolve_h1_sheet_code",
        bindings=f"{_HUB}.h1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.h1_extra_checks:subject_checks",
        item_prefixes=("H1-",),
    ),  # 固定资产
    "H2": SubjectSpec(
        code="H2",
        sheet_resolver=f"{_HUB}.h2_formula_instance:resolve_h2_sheet_code",
        bindings=f"{_HUB}.h2_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.h2_extra_checks:subject_checks",
        item_prefixes=("H2-",),
    ),  # 在建工程
    "H3": SubjectSpec(
        code="H3",
        sheet_resolver=f"{_HUB}.h3_formula_instance:resolve_h3_sheet_code",
        bindings=f"{_HUB}.h3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("H3-",),
    ),  # 投资性房地产
    "H4": SubjectSpec(
        code="H4",
        sheet_resolver=f"{_HUB}.h4_formula_instance:resolve_h4_sheet_code",
        bindings=f"{_HUB}.h4_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("H4-",),
    ),  # 工程物资
    "H5": SubjectSpec(
        code="H5",
        sheet_resolver=f"{_HUB}.h5_formula_instance:resolve_h5_sheet_code",
        bindings=f"{_HUB}.h5_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.h5_extra_checks:subject_checks",
        item_prefixes=("H5-",),
    ),  # 油气资产
    "H6": SubjectSpec(
        code="H6",
        sheet_resolver=f"{_HUB}.h6_formula_instance:resolve_h6_sheet_code",
        bindings=f"{_HUB}.h6_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("H6-",),
    ),  # 资产处置清理
    "H7": SubjectSpec(
        code="H7",
        sheet_resolver=f"{_HUB}.h7_formula_instance:resolve_h7_sheet_code",
        bindings=f"{_HUB}.h7_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("H7-",),
    ),  # 生产性生物资产
    "H8": SubjectSpec(
        code="H8",
        sheet_resolver=f"{_HUB}.h8_formula_instance:resolve_h8_sheet_code",
        bindings=f"{_HUB}.h8_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.h8_extra_checks:subject_checks",
        item_prefixes=("H8-",),
    ),  # 使用权资产
    "H9": SubjectSpec(
        code="H9",
        sheet_resolver=f"{_HUB}.h9_formula_instance:resolve_h9_sheet_code",
        bindings=f"{_HUB}.h9_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("H9-",),
    ),  # 租赁负债
    "H10": SubjectSpec(
        code="H10",
        sheet_resolver=f"{_HUB}.h10_formula_instance:resolve_h10_sheet_code",
        bindings=f"{_HUB}.h10_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("H10-",),
    ),  # 资产处置收益
    # spec i-cycle-formula-second-tier-closure R2：I1~I4/I6 各有结构化勾稽（i_extra_checks，warn=False 留痕级）；
    # I5 后端没有与页面同口径的核对结果，不登记 check_producer。
    "I1": SubjectSpec(
        code="I1",
        sheet_resolver=f"{_HUB}.i1_formula_instance:resolve_i1_sheet_code",
        bindings=f"{_HUB}.i1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.i_extra_checks:i1_subject_checks",
        item_prefixes=("I1-",),
    ),  # 无形资产
    "I2": SubjectSpec(
        code="I2",
        sheet_resolver=f"{_HUB}.i2_formula_instance:resolve_i2_sheet_code",
        bindings=f"{_HUB}.i2_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.i_extra_checks:i2_subject_checks",
        item_prefixes=("I2-",),
    ),  # 开发支出
    "I3": SubjectSpec(
        code="I3",
        sheet_resolver=f"{_HUB}.i3_formula_instance:resolve_i3_sheet_code",
        bindings=f"{_HUB}.i3_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.i_extra_checks:i3_subject_checks",
        item_prefixes=("I3-",),
    ),  # 商誉
    "I4": SubjectSpec(
        code="I4",
        sheet_resolver=f"{_HUB}.i4_formula_instance:resolve_i4_sheet_code",
        bindings=f"{_HUB}.i4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.i_extra_checks:i4_subject_checks",
        item_prefixes=("I4-",),
    ),  # 长期待摊费用
    "I5": SubjectSpec(
        code="I5",
        sheet_resolver=f"{_HUB}.i5_formula_instance:resolve_i5_sheet_code",
        bindings=f"{_HUB}.i5_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("I5-",),
    ),  # 其他非流动资产
    "I6": SubjectSpec(
        code="I6",
        sheet_resolver=f"{_HUB}.i6_formula_instance:resolve_i6_sheet_code",
        bindings=f"{_HUB}.i6_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.i_extra_checks:i6_subject_checks",
        item_prefixes=("I6-",),
    ),  # 研发费用
    # spec jk-cycle-formula-second-tier-closure 波次 3：J1/K1 结构化勾稽（jk_extra_checks，warn=False 留痕级）；
    # J2/K2~K13 无同口径勾稽候选（CHECKS.md 裁决），不登记 check_producer。
    "J1": SubjectSpec(
        code="J1",
        sheet_resolver=f"{_HUB}.j1_formula_instance:resolve_j1_sheet_code",
        bindings=f"{_HUB}.j1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.jk_extra_checks:j1_subject_checks",
        item_prefixes=("J1-",),
    ),  # 应付职工薪酬
    "J2": SubjectSpec(
        code="J2",
        sheet_resolver=f"{_HUB}.j2_formula_instance:resolve_j2_sheet_code",
        bindings=f"{_HUB}.j2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("J2-",),
    ),  # 离职后福利
    "J3": SubjectSpec(
        code="J3",
        sheet_resolver=f"{_HUB}.j3_formula_instance:resolve_j3_sheet_code",
        bindings=f"{_HUB}.j3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("J3-",),
    ),  # 股份支付
    # spec formula-center-subject-rollout 批 6：K1~K13 无展开维度、不读 checklist、无勾稽产出；
    # 共享库 K 值来源现扫 0 条（2026-12-17）⇒ 全部 REALTIME，键清单为空即不登记绑定。
    # spec jk-cycle-formula-second-tier-closure 波次 3：K1 补 check_producer（jk_extra_checks 四条），
    # K2~K13 无同口径勾稽候选维持不登记（CHECKS.md 裁决）。
    "K1": SubjectSpec(
        code="K1",
        sheet_resolver=f"{_HUB}.k1_formula_instance:resolve_k1_sheet_code",
        bindings=f"{_HUB}.k1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.jk_extra_checks:k1_subject_checks",
        item_prefixes=("K1-",),
    ),  # 其他应收款
    "K2": SubjectSpec(
        code="K2",
        sheet_resolver=f"{_HUB}.k2_formula_instance:resolve_k2_sheet_code",
        bindings=f"{_HUB}.k2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K2-",),
    ),  # 其他流动资产
    "K3": SubjectSpec(
        code="K3",
        sheet_resolver=f"{_HUB}.k3_formula_instance:resolve_k3_sheet_code",
        bindings=f"{_HUB}.k3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K3-",),
    ),  # 其他应付款
    "K4": SubjectSpec(
        code="K4",
        sheet_resolver=f"{_HUB}.k4_formula_instance:resolve_k4_sheet_code",
        bindings=f"{_HUB}.k4_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K4-",),
    ),  # 其他流动负债
    "K5": SubjectSpec(
        code="K5",
        sheet_resolver=f"{_HUB}.k5_formula_instance:resolve_k5_sheet_code",
        bindings=f"{_HUB}.k5_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K5-",),
    ),  # 预计负债
    "K6": SubjectSpec(
        code="K6",
        sheet_resolver=f"{_HUB}.k6_formula_instance:resolve_k6_sheet_code",
        bindings=f"{_HUB}.k6_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K6-",),
    ),  # 持有待售
    "K7": SubjectSpec(
        code="K7",
        sheet_resolver=f"{_HUB}.k7_formula_instance:resolve_k7_sheet_code",
        bindings=f"{_HUB}.k7_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K7-",),
    ),  # 递延收益
    "K8": SubjectSpec(
        code="K8",
        sheet_resolver=f"{_HUB}.k8_formula_instance:resolve_k8_sheet_code",
        bindings=f"{_HUB}.k8_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K8-",),
    ),  # 销售费用
    "K9": SubjectSpec(
        code="K9",
        sheet_resolver=f"{_HUB}.k9_formula_instance:resolve_k9_sheet_code",
        bindings=f"{_HUB}.k9_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K9-",),
    ),  # 管理费用
    "K10": SubjectSpec(
        code="K10",
        sheet_resolver=f"{_HUB}.k10_formula_instance:resolve_k10_sheet_code",
        bindings=f"{_HUB}.k10_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K10-",),
    ),  # 其他收益
    "K11": SubjectSpec(
        code="K11",
        sheet_resolver=f"{_HUB}.k11_formula_instance:resolve_k11_sheet_code",
        bindings=f"{_HUB}.k11_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K11-",),
    ),  # 资产减值损失
    "K12": SubjectSpec(
        code="K12",
        sheet_resolver=f"{_HUB}.k12_formula_instance:resolve_k12_sheet_code",
        bindings=f"{_HUB}.k12_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K12-",),
    ),  # 营业外收入
    "K13": SubjectSpec(
        code="K13",
        sheet_resolver=f"{_HUB}.k13_formula_instance:resolve_k13_sheet_code",
        bindings=f"{_HUB}.k13_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("K13-",),
    ),  # 营业外支出
    # spec formula-center-subject-rollout 批 7：L1~L8、M1~M10、N1~N5 无展开维度、不读 checklist、
    # 无勾稽产出；共享库 L/M/N 值来源现扫 0 条（2026-12-17）⇒ 全部 REALTIME，键清单为空即不登记绑定。
    "L1": SubjectSpec(
        code="L1",
        sheet_resolver=f"{_HUB}.l1_formula_instance:resolve_l1_sheet_code",
        bindings=f"{_HUB}.l1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l1_subject_checks",
        item_prefixes=("L1-",),
    ),  # 短期借款
    "L2": SubjectSpec(
        code="L2",
        sheet_resolver=f"{_HUB}.l2_formula_instance:resolve_l2_sheet_code",
        bindings=f"{_HUB}.l2_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l2_subject_checks",
        item_prefixes=("L2-",),
    ),  # 应付利息
    "L3": SubjectSpec(
        code="L3",
        sheet_resolver=f"{_HUB}.l3_formula_instance:resolve_l3_sheet_code",
        bindings=f"{_HUB}.l3_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l3_subject_checks",
        item_prefixes=("L3-",),
    ),  # 长期借款
    "L4": SubjectSpec(
        code="L4",
        sheet_resolver=f"{_HUB}.l4_formula_instance:resolve_l4_sheet_code",
        bindings=f"{_HUB}.l4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l4_subject_checks",
        item_prefixes=("L4-",),
    ),  # 应付债券
    "L5": SubjectSpec(
        code="L5",
        sheet_resolver=f"{_HUB}.l5_formula_instance:resolve_l5_sheet_code",
        bindings=f"{_HUB}.l5_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l5_subject_checks",
        item_prefixes=("L5-",),
    ),  # 长期应付款
    "L6": SubjectSpec(
        code="L6",
        sheet_resolver=f"{_HUB}.l6_formula_instance:resolve_l6_sheet_code",
        bindings=f"{_HUB}.l6_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l6_subject_checks",
        item_prefixes=("L6-",),
    ),  # 专项应付款
    "L7": SubjectSpec(
        code="L7",
        sheet_resolver=f"{_HUB}.l7_formula_instance:resolve_l7_sheet_code",
        bindings=f"{_HUB}.l7_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l7_subject_checks",
        item_prefixes=("L7-",),
    ),  # 其他非流动负债
    "L8": SubjectSpec(
        code="L8",
        sheet_resolver=f"{_HUB}.l8_formula_instance:resolve_l8_sheet_code",
        bindings=f"{_HUB}.l8_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.l_extra_checks:l8_subject_checks",
        item_prefixes=("L8-",),
    ),  # 财务费用
    "M1": SubjectSpec(
        code="M1",
        sheet_resolver=f"{_HUB}.m1_formula_instance:resolve_m1_sheet_code",
        bindings=f"{_HUB}.m1_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M1-",),
    ),  # 应付股利
    "M2": SubjectSpec(
        code="M2",
        sheet_resolver=f"{_HUB}.m2_formula_instance:resolve_m2_sheet_code",
        bindings=f"{_HUB}.m2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M2-",),
    ),  # 实收资本/股本
    "M3": SubjectSpec(
        code="M3",
        sheet_resolver=f"{_HUB}.m3_formula_instance:resolve_m3_sheet_code",
        bindings=f"{_HUB}.m3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M3-",),
    ),  # 库存股
    "M4": SubjectSpec(
        code="M4",
        sheet_resolver=f"{_HUB}.m4_formula_instance:resolve_m4_sheet_code",
        bindings=f"{_HUB}.m4_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M4-",),
    ),  # 资本公积
    "M5": SubjectSpec(
        code="M5",
        sheet_resolver=f"{_HUB}.m5_formula_instance:resolve_m5_sheet_code",
        bindings=f"{_HUB}.m5_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M5-",),
    ),  # 盈余公积
    "M6": SubjectSpec(
        code="M6",
        sheet_resolver=f"{_HUB}.m6_formula_instance:resolve_m6_sheet_code",
        bindings=f"{_HUB}.m6_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.m_extra_checks:m6_subject_checks",
        item_prefixes=("M6-",),
    ),  # 利润分配—未分配利润
    "M7": SubjectSpec(
        code="M7",
        sheet_resolver=f"{_HUB}.m7_formula_instance:resolve_m7_sheet_code",
        bindings=f"{_HUB}.m7_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M7-",),
    ),  # 专项储备
    "M8": SubjectSpec(
        code="M8",
        sheet_resolver=f"{_HUB}.m8_formula_instance:resolve_m8_sheet_code",
        bindings=f"{_HUB}.m8_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M8-",),
    ),  # 一般风险准备
    "M9": SubjectSpec(
        code="M9",
        sheet_resolver=f"{_HUB}.m9_formula_instance:resolve_m9_sheet_code",
        bindings=f"{_HUB}.m9_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M9-",),
    ),  # 其他综合收益
    "M10": SubjectSpec(
        code="M10",
        sheet_resolver=f"{_HUB}.m10_formula_instance:resolve_m10_sheet_code",
        bindings=f"{_HUB}.m10_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("M10-",),
    ),  # 其他权益工具
    "N1": SubjectSpec(
        code="N1",
        sheet_resolver=f"{_HUB}.n1_formula_instance:resolve_n1_sheet_code",
        bindings=f"{_HUB}.n1_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("N1-",),
    ),  # 递延所得税资产
    "N2": SubjectSpec(
        code="N2",
        sheet_resolver=f"{_HUB}.n2_formula_instance:resolve_n2_sheet_code",
        bindings=f"{_HUB}.n2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("N2-",),
    ),  # 应交税费
    "N3": SubjectSpec(
        code="N3",
        sheet_resolver=f"{_HUB}.n3_formula_instance:resolve_n3_sheet_code",
        bindings=f"{_HUB}.n3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("N3-",),
    ),  # 递延所得税负债
    "N4": SubjectSpec(
        code="N4",
        sheet_resolver=f"{_HUB}.n4_formula_instance:resolve_n4_sheet_code",
        bindings=f"{_HUB}.n4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.n_extra_checks:n4_subject_checks",
        item_prefixes=("N4-",),
    ),  # 税金及附加
    "N5": SubjectSpec(
        code="N5",
        sheet_resolver=f"{_HUB}.n5_formula_instance:resolve_n5_sheet_code",
        bindings=f"{_HUB}.n5_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("N5-",),
    ),  # 所得税费用
}


META_SUBJECTS = frozenset(SUBJECTS)


def meta_path(code: str) -> Path:
    """科目元数据生成物路径（委托 :func:`formula_meta.meta_path`）。"""
    return formula_meta.meta_path(code)


@lru_cache(maxsize=None)
def resolve(dotted: str) -> Any:
    """``"模块路径:属性名"`` → 对象；路径写错抛 ``ImportError`` / ``AttributeError`` / ``ValueError``。"""
    module, sep, attr = dotted.partition(":")
    if not sep or not module or not attr:
        raise ValueError(f"登记路径须为「模块路径:属性名」：{dotted!r}")
    return getattr(importlib.import_module(module), attr)


def subject_for_item(item: str) -> str | None:
    """值来源条目 → 科目代号（按 ``item_prefixes`` 最长前缀匹配）；都不匹配返回 None。"""
    best: tuple[int, str] | None = None
    for code, spec in SUBJECTS.items():
        for prefix in spec.item_prefixes:
            if item.startswith(prefix) and (best is None or len(prefix) > best[0]):
                best = (len(prefix), code)
    return best[1] if best else None
