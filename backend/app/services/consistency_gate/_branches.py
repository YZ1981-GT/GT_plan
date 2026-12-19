"""一致性门控 — 分支 ID 清单

ADR-FHIC-14 第 4 点。每个非比较出口都有一个唯一 ID，与源码出口一一对应。
AST 守卫验证双射。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


BranchKind = Literal[
    "missing", "unsaved", "partial", "not_applicable", "exception"
]


@dataclass(frozen=True, slots=True)
class BranchSpec:
    """分支规格"""
    check: str
    kind: BranchKind
    fixture: str = ""  # 任务 38 填入


BRANCHES: dict[str, BranchSpec] = {
    "bs_balance.1.missing": BranchSpec(check="bs_balance", kind="missing"),
    "bs_balance.2.exception": BranchSpec(check="bs_balance", kind="exception"),
    "bs_balance.exception": BranchSpec(check="bs_balance", kind="exception"),
    # spec d1-checks-consistency-gate：D1 应收票据勾稽（无底稿 / 未编制 / 勾稽空产出 / 方法级异常）
    "d1_receivable_reconciliation.nodata": BranchSpec(check="d1_receivable_reconciliation", kind="missing"),
    "d1_receivable_reconciliation.exception": BranchSpec(check="d1_receivable_reconciliation", kind="exception"),
    # spec d4-value-coverage-and-gate-closure 任务 3：D4 营业收入勾稽（无底稿 / 未编制 / 勾稽空产出 / 方法级异常，
    # 旧 d4_revenue_reconciliation 9 分支随 check_d4_revenue_reconciliation 退役）
    "d4_revenue_hub_checks.nodata": BranchSpec(check="d4_revenue_hub_checks", kind="missing"),
    "d4_revenue_hub_checks.exception": BranchSpec(check="d4_revenue_hub_checks", kind="exception"),
    # spec d-cycle-formula-second-tier-closure R3：D 循环五科目统一分支（每科目一个 .nodata，
    # 无底稿 / 未编制 / 勾稽空产出共用；异常是方法级 d_cycle_hub_checks.exception，由 @_guarded 产出）
    "d_cycle_hub_checks.d2.nodata": BranchSpec(check="d_cycle_hub_checks", kind="missing"),
    "d_cycle_hub_checks.d3.nodata": BranchSpec(check="d_cycle_hub_checks", kind="missing"),
    "d_cycle_hub_checks.d5.nodata": BranchSpec(check="d_cycle_hub_checks", kind="missing"),
    "d_cycle_hub_checks.d6.nodata": BranchSpec(check="d_cycle_hub_checks", kind="missing"),
    "d_cycle_hub_checks.d7.nodata": BranchSpec(check="d_cycle_hub_checks", kind="missing"),
    "d_cycle_hub_checks.exception": BranchSpec(check="d_cycle_hub_checks", kind="exception"),
    # spec f-cycle-formula-second-tier-closure R3：F 循环四科目统一分支（每科目一个 .nodata，
    # 无底稿 / 未编制 / 勾稽空产出共用；异常是方法级 f_cycle_hub_checks.exception，由 @_guarded 产出；
    # F2 无勾稽产出方不登记）
    "f_cycle_hub_checks.f1.nodata": BranchSpec(check="f_cycle_hub_checks", kind="missing"),
    "f_cycle_hub_checks.f3.nodata": BranchSpec(check="f_cycle_hub_checks", kind="missing"),
    "f_cycle_hub_checks.f4.nodata": BranchSpec(check="f_cycle_hub_checks", kind="missing"),
    "f_cycle_hub_checks.f5.nodata": BranchSpec(check="f_cycle_hub_checks", kind="missing"),
    "f_cycle_hub_checks.exception": BranchSpec(check="f_cycle_hub_checks", kind="exception"),
    # spec g-cycle-formula-second-tier-closure R4：G1/G4/G5/G6 四科目统一分支（每科目一个 .nodata，
    # 无底稿 / 未编制 / 勾稽空产出共用；异常是方法级 g_cycle_hub_checks.exception，由 @_guarded 产出；
    # G2/G3/G7~G14 无勾稽产出方不登记——tasks 4.3 裁决）
    "g_cycle_hub_checks.g1.nodata": BranchSpec(check="g_cycle_hub_checks", kind="missing"),
    "g_cycle_hub_checks.g4.nodata": BranchSpec(check="g_cycle_hub_checks", kind="missing"),
    "g_cycle_hub_checks.g5.nodata": BranchSpec(check="g_cycle_hub_checks", kind="missing"),
    "g_cycle_hub_checks.g6.nodata": BranchSpec(check="g_cycle_hub_checks", kind="missing"),
    "g_cycle_hub_checks.exception": BranchSpec(check="g_cycle_hub_checks", kind="exception"),
    "data_freshness.1.exception": BranchSpec(check="data_freshness", kind="exception"),
    "data_freshness.exception": BranchSpec(check="data_freshness", kind="exception"),
    # D~N 域公式管理体检（2026-12-19）：E1 货币资金勾稽统一分支（E1 单科目一个 .nodata，
    # 无底稿 / 未编制 / 勾稽空产出共用；异常是方法级 e1_cycle_hub_checks.exception，由 @_guarded 产出）
    "e1_cycle_hub_checks.e1.nodata": BranchSpec(check="e1_cycle_hub_checks", kind="missing"),
    "e1_cycle_hub_checks.exception": BranchSpec(check="e1_cycle_hub_checks", kind="exception"),
    "e1_cfs_reconciliation.1.missing": BranchSpec(check="e1_cfs_reconciliation", kind="missing"),
    "e1_cfs_reconciliation.2.exception": BranchSpec(check="e1_cfs_reconciliation", kind="exception"),
    "e1_cfs_reconciliation.3.missing": BranchSpec(check="e1_cfs_reconciliation", kind="missing"),
    "e1_cfs_reconciliation.4.exception": BranchSpec(check="e1_cfs_reconciliation", kind="exception"),
    "e1_cfs_reconciliation.5.missing": BranchSpec(check="e1_cfs_reconciliation", kind="missing"),
    "e1_cfs_reconciliation.6.exception": BranchSpec(check="e1_cfs_reconciliation", kind="exception"),
    "e1_cfs_reconciliation.exception": BranchSpec(check="e1_cfs_reconciliation", kind="exception"),
    "f5_f2_triangle_reconciliation.1.missing": BranchSpec(check="f5_f2_triangle_reconciliation", kind="missing"),
    "f5_f2_triangle_reconciliation.2.exception": BranchSpec(check="f5_f2_triangle_reconciliation", kind="exception"),
    "f5_f2_triangle_reconciliation.3.missing": BranchSpec(check="f5_f2_triangle_reconciliation", kind="missing"),
    "f5_f2_triangle_reconciliation.4.exception": BranchSpec(check="f5_f2_triangle_reconciliation", kind="exception"),
    "f5_f2_triangle_reconciliation.5.missing": BranchSpec(check="f5_f2_triangle_reconciliation", kind="missing"),
    "f5_f2_triangle_reconciliation.6.exception": BranchSpec(check="f5_f2_triangle_reconciliation", kind="exception"),
    "f5_f2_triangle_reconciliation.7.missing": BranchSpec(check="f5_f2_triangle_reconciliation", kind="missing"),
    "f5_f2_triangle_reconciliation.8.exception": BranchSpec(check="f5_f2_triangle_reconciliation", kind="exception"),
    "f5_f2_triangle_reconciliation.exception": BranchSpec(check="f5_f2_triangle_reconciliation", kind="exception"),
    "g_cycle_triangle_reconciliation.1.missing": BranchSpec(check="g_cycle_triangle_reconciliation", kind="missing"),
    "g_cycle_triangle_reconciliation.2.missing": BranchSpec(check="g_cycle_triangle_reconciliation", kind="missing"),
    "g_cycle_triangle_reconciliation.3.exception": BranchSpec(check="g_cycle_triangle_reconciliation", kind="exception"),
    "g_cycle_triangle_reconciliation.4.missing": BranchSpec(check="g_cycle_triangle_reconciliation", kind="missing"),
    "g_cycle_triangle_reconciliation.5.exception": BranchSpec(check="g_cycle_triangle_reconciliation", kind="exception"),
    "g_cycle_triangle_reconciliation.6.missing": BranchSpec(check="g_cycle_triangle_reconciliation", kind="missing"),
    "g_cycle_triangle_reconciliation.7.exception": BranchSpec(check="g_cycle_triangle_reconciliation", kind="exception"),
    "g_cycle_triangle_reconciliation.8.missing": BranchSpec(check="g_cycle_triangle_reconciliation", kind="missing"),
    "g_cycle_triangle_reconciliation.9.exception": BranchSpec(check="g_cycle_triangle_reconciliation", kind="exception"),
    "g_cycle_triangle_reconciliation.exception": BranchSpec(check="g_cycle_triangle_reconciliation", kind="exception"),
    "h_cycle_triangle_reconciliation.5.missing": BranchSpec(check="h_cycle_triangle_reconciliation", kind="missing"),
    "h_cycle_triangle_reconciliation.6.exception": BranchSpec(check="h_cycle_triangle_reconciliation", kind="exception"),
    "h_cycle_triangle_reconciliation.7.missing": BranchSpec(check="h_cycle_triangle_reconciliation", kind="missing"),
    "h_cycle_triangle_reconciliation.8.exception": BranchSpec(check="h_cycle_triangle_reconciliation", kind="exception"),
    "h_cycle_triangle_reconciliation.exception": BranchSpec(check="h_cycle_triangle_reconciliation", kind="exception"),
    # spec h-cycle-formula-second-tier-closure R3：H1/H2/H5/H8 四科目统一分支（每科目一个 .nodata，
    # 无底稿 / 未编制 / 勾稽空产出共用；异常是方法级 h_cycle_hub_checks.exception，由 @_guarded 产出；
    # 旧三角 1~4 号分支随 VR-H1-01/02 退役删除，5~8 号保留历史编号不改）
    "h_cycle_hub_checks.h1.nodata": BranchSpec(check="h_cycle_hub_checks", kind="missing"),
    "h_cycle_hub_checks.h2.nodata": BranchSpec(check="h_cycle_hub_checks", kind="missing"),
    "h_cycle_hub_checks.h5.nodata": BranchSpec(check="h_cycle_hub_checks", kind="missing"),
    "h_cycle_hub_checks.h8.nodata": BranchSpec(check="h_cycle_hub_checks", kind="missing"),
    "h_cycle_hub_checks.exception": BranchSpec(check="h_cycle_hub_checks", kind="exception"),
    "i_cycle_triangle_reconciliation.1.missing": BranchSpec(check="i_cycle_triangle_reconciliation", kind="missing"),
    "i_cycle_triangle_reconciliation.2.exception": BranchSpec(check="i_cycle_triangle_reconciliation", kind="exception"),
    "i_cycle_triangle_reconciliation.3.missing": BranchSpec(check="i_cycle_triangle_reconciliation", kind="missing"),
    "i_cycle_triangle_reconciliation.4.exception": BranchSpec(check="i_cycle_triangle_reconciliation", kind="exception"),
    # 5.missing/6.exception 随 VR-I6-01 退役删除（公式中心 i6.validate_vri601 承接，spec i-cycle R3；历史编号不改原则同 H 段）
    "i_cycle_triangle_reconciliation.exception": BranchSpec(check="i_cycle_triangle_reconciliation", kind="exception"),
    # spec i-cycle-formula-second-tier-closure R3：I1/I2/I3/I4/I6 五科目统一分支（每科目一个 .nodata，
    # 无底稿 / 未编制 / 勾稽空产出共用；异常是方法级 i_cycle_hub_checks.exception，由 @_guarded 产出；
    # I5 无标准科目无勾稽产出方，不登记）
    "i_cycle_hub_checks.i1.nodata": BranchSpec(check="i_cycle_hub_checks", kind="missing"),
    "i_cycle_hub_checks.i2.nodata": BranchSpec(check="i_cycle_hub_checks", kind="missing"),
    "i_cycle_hub_checks.i3.nodata": BranchSpec(check="i_cycle_hub_checks", kind="missing"),
    "i_cycle_hub_checks.i4.nodata": BranchSpec(check="i_cycle_hub_checks", kind="missing"),
    "i_cycle_hub_checks.i6.nodata": BranchSpec(check="i_cycle_hub_checks", kind="missing"),
    "i_cycle_hub_checks.exception": BranchSpec(check="i_cycle_hub_checks", kind="exception"),

    # spec jk-cycle-formula-second-tier-closure R3：J1/K1 两科目统一分支（每科目一个 .nodata；
    # 异常是方法级 jk_cycle_hub_checks.exception，由 @_guarded 产出）
    "jk_cycle_hub_checks.j1.nodata": BranchSpec(check="jk_cycle_hub_checks", kind="missing"),
    "jk_cycle_hub_checks.k1.nodata": BranchSpec(check="jk_cycle_hub_checks", kind="missing"),
    "jk_cycle_hub_checks.exception": BranchSpec(check="jk_cycle_hub_checks", kind="exception"),

    # spec l-cycle-formula-second-tier-closure 波次 4：L1~L8 八科目统一分支（每科目一个 .nodata；
    # 异常是方法级 l_cycle_hub_checks.exception，由 @_guarded 产出）
    "l_cycle_hub_checks.l1.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l2.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l3.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l4.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l5.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l6.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l7.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.l8.nodata": BranchSpec(check="l_cycle_hub_checks", kind="missing"),
    "l_cycle_hub_checks.exception": BranchSpec(check="l_cycle_hub_checks", kind="exception"),

    # spec m-n-cycle-formula-second-tier-closure R3：M6/N4 分支（各一个 .nodata；
    # 异常是方法级 .exception，由 @_guarded 产出）
    "m_cycle_reconciliation.m6.nodata": BranchSpec(check="m_cycle_reconciliation", kind="missing"),
    "m_cycle_reconciliation.exception": BranchSpec(check="m_cycle_reconciliation", kind="exception"),
    "n_cycle_reconciliation.n4.nodata": BranchSpec(check="n_cycle_reconciliation", kind="missing"),
    "n_cycle_reconciliation.exception": BranchSpec(check="n_cycle_reconciliation", kind="exception"),
    "is_reconciliation.1.missing": BranchSpec(check="is_reconciliation", kind="missing"),
    "is_reconciliation.2.missing": BranchSpec(check="is_reconciliation", kind="missing"),
    "is_reconciliation.3.exception": BranchSpec(check="is_reconciliation", kind="exception"),
    "is_reconciliation.exception": BranchSpec(check="is_reconciliation", kind="exception"),
    "j_cycle_triangle_reconciliation.1.missing": BranchSpec(check="j_cycle_triangle_reconciliation", kind="missing"),
    "j_cycle_triangle_reconciliation.2.exception": BranchSpec(check="j_cycle_triangle_reconciliation", kind="exception"),
    "j_cycle_triangle_reconciliation.3.missing": BranchSpec(check="j_cycle_triangle_reconciliation", kind="missing"),
    "j_cycle_triangle_reconciliation.4.exception": BranchSpec(check="j_cycle_triangle_reconciliation", kind="exception"),
    "j_cycle_triangle_reconciliation.5.missing": BranchSpec(check="j_cycle_triangle_reconciliation", kind="missing"),
    "j_cycle_triangle_reconciliation.6.exception": BranchSpec(check="j_cycle_triangle_reconciliation", kind="exception"),
    "j_cycle_triangle_reconciliation.exception": BranchSpec(check="j_cycle_triangle_reconciliation", kind="exception"),
    "k_cycle_triangle_reconciliation.1.missing": BranchSpec(check="k_cycle_triangle_reconciliation", kind="missing"),
    "k_cycle_triangle_reconciliation.2.exception": BranchSpec(check="k_cycle_triangle_reconciliation", kind="exception"),
    "k_cycle_triangle_reconciliation.3.missing": BranchSpec(check="k_cycle_triangle_reconciliation", kind="missing"),
    "k_cycle_triangle_reconciliation.4.exception": BranchSpec(check="k_cycle_triangle_reconciliation", kind="exception"),
    "k_cycle_triangle_reconciliation.5.missing": BranchSpec(check="k_cycle_triangle_reconciliation", kind="missing"),
    "k_cycle_triangle_reconciliation.6.exception": BranchSpec(check="k_cycle_triangle_reconciliation", kind="exception"),
    "k_cycle_triangle_reconciliation.exception": BranchSpec(check="k_cycle_triangle_reconciliation", kind="exception"),
    "l_cycle_triangle_reconciliation.1.missing": BranchSpec(check="l_cycle_triangle_reconciliation", kind="missing"),
    "l_cycle_triangle_reconciliation.2.exception": BranchSpec(check="l_cycle_triangle_reconciliation", kind="exception"),
    "l_cycle_triangle_reconciliation.3.missing": BranchSpec(check="l_cycle_triangle_reconciliation", kind="missing"),
    "l_cycle_triangle_reconciliation.4.exception": BranchSpec(check="l_cycle_triangle_reconciliation", kind="exception"),
    "l_cycle_triangle_reconciliation.5.missing": BranchSpec(check="l_cycle_triangle_reconciliation", kind="missing"),
    "l_cycle_triangle_reconciliation.6.exception": BranchSpec(check="l_cycle_triangle_reconciliation", kind="exception"),
    "l_cycle_triangle_reconciliation.exception": BranchSpec(check="l_cycle_triangle_reconciliation", kind="exception"),
    "m_cycle_triangle_reconciliation.1.missing": BranchSpec(check="m_cycle_triangle_reconciliation", kind="missing"),
    "m_cycle_triangle_reconciliation.2.exception": BranchSpec(check="m_cycle_triangle_reconciliation", kind="exception"),
    "m_cycle_triangle_reconciliation.3.missing": BranchSpec(check="m_cycle_triangle_reconciliation", kind="missing"),
    "m_cycle_triangle_reconciliation.4.exception": BranchSpec(check="m_cycle_triangle_reconciliation", kind="exception"),
    "m_cycle_triangle_reconciliation.exception": BranchSpec(check="m_cycle_triangle_reconciliation", kind="exception"),
    "n_cycle_triangle_reconciliation.1.missing": BranchSpec(check="n_cycle_triangle_reconciliation", kind="missing"),
    "n_cycle_triangle_reconciliation.2.exception": BranchSpec(check="n_cycle_triangle_reconciliation", kind="exception"),
    "n_cycle_triangle_reconciliation.3.missing": BranchSpec(check="n_cycle_triangle_reconciliation", kind="missing"),
    "n_cycle_triangle_reconciliation.4.exception": BranchSpec(check="n_cycle_triangle_reconciliation", kind="exception"),
    "n_cycle_triangle_reconciliation.exception": BranchSpec(check="n_cycle_triangle_reconciliation", kind="exception"),
    "notes_completeness.1.missing": BranchSpec(check="notes_completeness", kind="missing"),
    "notes_completeness.3.exception": BranchSpec(check="notes_completeness", kind="exception"),
    "notes_completeness.exception": BranchSpec(check="notes_completeness", kind="exception"),
    "tb_balance.1.missing": BranchSpec(check="tb_balance", kind="missing"),
    "tb_balance.unknown_category": BranchSpec(check="tb_balance", kind="missing"),
    "tb_balance.sign_unknown": BranchSpec(check="tb_balance", kind="missing"),
    "tb_balance.exception": BranchSpec(check="tb_balance", kind="exception"),
}
