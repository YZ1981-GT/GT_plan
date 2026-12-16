"""D 循环底稿公式 surfacing 目录（与各 useD{n}* composable 同源，不臆造）。

对齐 E1 标准（wp_formula._E1_SHEET_FORMULAS）：把「专属组件底稿」（数据存
checklist_responses、无 wp_formula 网格记录）的取数/计算/逻辑审核公式以只读条目
surface 到公式管理中心，让每张 sheet 都能体现其取数逻辑。

每条公式均可在对应前端 composable 中找到依据（calc 函数 / 跨 sheet 键 / TB 核对 /
合计聚合）；找不到依据的 sheet 不写（宁缺勿造）。

分类只用三种：
  - 取数     跨 sheet / 四表库 / 从明细带入
  - 计算     表间计算（审定=未审+AJE+RJE、变动额、变动率、合计、净值、期末余额等）
  - logic_check  逻辑审核（TB 核对、审定↔明细勾稽、ECL↔坏账差异、借贷平衡、跨期判定等）

科目方向：D1 应收票据(1121)/D2 应收账款(1122)/D5 应收款项融资(1124)/D6 合同资产(1141)
为资产借方；D3 预收账款(2203)/D7 合同负债(2205)为负债贷方；D4 营业收入(6001+6051)为
损益类取发生额。
"""
from __future__ import annotations

SheetFormula = tuple[str, str, str, str, str]  # (项目名, 公式, 分类, 说明, 来源)

CATALOG: dict[str, dict[str, list[SheetFormula]]] = {
    # D3 不在本目录：公式中心读元数据生成物 formula_meta/d3.json（spec d3-formula-center-onboarding-pilot 任务 6.3，旧静态目录已退役）
    # D4~D7 不在本目录：公式中心读元数据生成物 formula_meta/d4~d7.json（spec formula-center-subject-rollout 批 1，旧静态目录已退役）
}

# D2 不在本目录：公式中心读元数据生成物 formula_meta/d2.json（spec formula-center-generalization-and-coverage
# 任务 15.1）。只保留 D2_SHARED_SHEETS 供实例服务读（formula_subjects.SUBJECTS["D2"]）；「无计算」登记
# D2_NO_COMPUTATION 只给守卫用，已迁入 tests/formula_management/subject_guard_registry.py（任务 15.2）

# 与另一张表共用同一组条目的表（守卫按此认定覆盖）
D2_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# D1 不在本目录：公式中心读元数据生成物 formula_meta/d1.json（spec d1-formula-center-instance-driven 任务 9）

#: 与另一张表共用同一组条目的表（守卫按此认定覆盖）
D3_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# D4~D7：「无计算」登记只给守卫用，已迁入 tests/formula_management/subject_guard_registry.py；
# 共用页签登记留在这里供实例服务读（formula_subjects.SUBJECTS[...].shared_sheets）
# ── D4 ───────────────────────────────────────────────────────────────────────
D4_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D5 ───────────────────────────────────────────────────────────────────────
D5_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D6 ───────────────────────────────────────────────────────────────────────
D6_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D7 ───────────────────────────────────────────────────────────────────────
D7_SHARED_SHEETS: dict[str, str] = {"附注国企": "附注上市"}

# ── D0 函证（豁免声明，观察项 O1 落地，2026-12-12） ─────────────────────────
#: 🔴 D0 家族（函证循环，9 个编码 D0/D0-1~D0-8）**整体不入公式目录**，与 D1~D7 的
#: 「无计算表登记」不同——这不是单表豁免，而是**架构分工声明**：
#:
#: * D0 全部走 ``confirmation-*`` 组件族（wp_code_overrides.json 实查：D0-1=confirmation-summary、
#:   D0-2=confirmation-entity-verify、D0-3=confirmation-followup、D0-4=confirmation-diff-reconcile、
#:   D0-4b=confirmation-diff-checklist、D0-5=confirmation-alternative-d05、
#:   D0-6=confirmation-alternative-d06、D0-7=confirmation-reliability、D0-8=confirmation-fraud-risk）；
#: * 业务数据存 ``working_paper.parsed_data.html_data``（confirmation-v1 格式），**checklist_responses
#:   为空** ⇒ 本模块 :mod:`checklist_value_sources` 与 linkage 链路对 D0 无可用行 JSON；
#: * 函证域的自有计算（F0 矩阵汇总、替代程序双算、回函率、差异调节）在 confirmation 组件族内部
#:   现算，不经公式目录/公式管理链路——补目录需要先为函证域建独立的 catalog 形态，超出本文件
#:   「D 循环审定表/检查表」范畴。
#:
#: 守卫（test_d0_surfaced_catalog_exemption）证伪两条：①声明里列的 componentType 必须与
#: wp_code_overrides.json 实际一致（函证域改组件族时此处必须跟着改）；②声明里列的编码不得
#: 出现在 D1~D7 任何目录键或 CYCLE_SHEET_FORMULAS 里（防将来误挂）。
D0_CONFIRMATION_EXEMPTION: dict[str, str] = {
    "D0-1": "confirmation-summary",
    "D0-2": "confirmation-entity-verify",
    "D0-3": "confirmation-followup",
    "D0-4": "confirmation-diff-reconcile",
    "D0-4b": "confirmation-diff-checklist",
    "D0-5": "confirmation-alternative-d05",
    "D0-6": "confirmation-alternative-d06",
    "D0-7": "confirmation-reliability",
    "D0-8": "confirmation-fraud-risk",
}