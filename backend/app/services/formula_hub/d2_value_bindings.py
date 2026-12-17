"""D2 应收账款：「公式元数据 id ↔ 值来源键」的唯一登记（spec formula-center-generalization-and-coverage C8 第 5 步，R7.4）。

经 ``formula_subjects.SUBJECTS["D2"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

本期只登记值来源库**已有记录**的同口径绑定（任务 15.1 对【测试】安徽 D2 底稿 992e4d27 的 wp 域值来源逐条核对，
清单见 ``tmp_formula_center_generalization/d2_keys.txt``，守卫 ``test_d2_value_bindings`` 钉了同一份键）；写入方 =
``d2_value_sources``（D2-adj / D2-bd 审定 / D2-detail-rows）、``d2_note_sync_sources``（D2-bd 本期计提 / 转回 / 核销）与
``checklist_value_sources`` / ``checklist_aggregates``（D2-9 / D2-10 / D2-12 / D2-7）。来源标签
一律由写入方自拼（``labels_source=False``），登记不改变任何来源标签。``note-sync``（附注同步值）不对应元数据条目，不绑。

有记录但不登记（宁缺勿造）：D2-12 ``pledgeEndBalanceTotal`` 只是质押客户期末余额合计，无对应元数据条目；
D2-7 ``checkedAmount`` / ``abnormalAmount`` 只是覆盖比例的分子（比例已有 coverageRatio 绑定）；
D2-adj ``net`` 行没有对应元数据条目。

``row`` 写法同 D1：``"*"`` 逐行、``"{前缀}*"`` 只认该前缀的逐行、其余为固定行。D2-adj 的分类行
（individual / aging / customer-type）与合计 / 净值行同在一个条目下 ⇒ 分类行审定按固定行多段登记。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, EACH_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "D2"

#: 写入方条目（字面量同 ``d2_value_sources`` / ``d2_adjudication`` / ``checklist_*``；本模块只依赖标准库，不 import）
ADJ_KEY = "D2-adj"
BD_KEY = "D2-bd"
DETAIL_KEY = "D2-detail-rows"
#: D2-1 审定表三张分类行（``d2_adjudication.CLASS_ROWS`` 的 rowKey 与信用风险组合方式）
_CLASS_ROWS = (("individual", "单项计提"), ("aging", "账龄组合"), ("customer-type", "客户类型组合"))
_PERIOD_AUD = (("prior-aud", "期初审定"), ("current-aud", "期末审定"))


def _rows(meta_id: str, item: str, fields: tuple[str, ...], row: str = EACH_ROW) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, item, row, f, labels_source=False) for f in fields)


BINDINGS: tuple[Binding, ...] = (
    # D2-1 审定表：三张分类行期初 / 期末审定（固定行多段；同条目下还有合计 / 净值行，不用逐行通配）
    *(Binding("d2-1.audited", ADJ_KEY, row, f, label=f"{name} · {period}", labels_source=False)
      for row, name in _CLASS_ROWS for f, period in _PERIOD_AUD),
    # D2-1 合计：原值合计期初 / 期末审定
    *(Binding("d2-1.total", ADJ_KEY, "total", f, label=label, labels_source=False) for f, label in _PERIOD_AUD),
    # D2-1 从 D2-2 按信用风险组合方式 SUMIF 的期末未审 / AJE（d2_value_sources.detail_records 的 class-* 行；
    # RJE 只在非 0 时记、992e4d27 没有记录，未登记 —— 逐行形状只数行，期末未审每行都有，不影响行数）
    *_rows("d2-1.sumif-from-d2-2", DETAIL_KEY, ("currentUnadjusted", "currentAje"), "class-*"),
    # D2-2 明细表合计（期初审定 / 期末未审两列的列合计）
    Binding("d2-2.prior-audited", DETAIL_KEY, "total", "priorAudited", labels_source=False),
    Binding("d2-2.current-unadjusted", DETAIL_KEY, "total", "currentUnadjusted", labels_source=False),
    # D2-3 坏账准备三区固定小计行（期初 / 期末审定与本期计提 / 转回 / 核销）
    *_rows("d2-3.section-subtotal", BD_KEY,
           ("prior-aud", "current-aud", "current-provision", "current-reversal", "current-writeoff")),
    # D2-7 抽凭双区统计：异常笔数 / 已检查笔数（按笔数显示）/ 异常率（写入方记百分比值，按金额两位小数显示）
    *(Binding("d2-7.abnormal-rate", "D2-vc-current-rows", AGGREGATE_ROW, f, label=label, labels_source=False, unit=unit)
      for f, label, unit in (("abnormalCount", "异常笔数", "count"), ("checkedCount", "已检查笔数", "count"),
                             ("abnormalRate", "异常率（%）", None))),
    # D2-7 覆盖率（写入方记百分比值，分母 = 试算表 1122 本期借方发生额；2026-12-17 分母落地转后端）
    Binding("d2-7.coverage-ratio", "D2-vc-current-rows", AGGREGATE_ROW, "coverageRatio",
            label="覆盖率（%）", labels_source=False),
    # D2-9 ECL 单项（逐行）
    *_rows("d2-9.provision", "D2-ecl-single-rows", ("shouldProvision",)),
    *_rows("d2-9.difference", "D2-ecl-single-rows", ("difference",)),
    # D2-10 迁徙率矩阵（逐行）
    *_rows("d2-10.avg-migration", "D2-ecl-migration-matrix", ("avgRate",)),
    *_rows("d2-10.expected-loss-rate", "D2-ecl-migration-matrix", ("expectedLossRate",)),
    # D2-12 质押比例（分母两级回退后的值来源键：主键 D2-adj-total-audited 或值来源库 D2-1 原值合计期末审定；
    # 2026-12-17 分母落地后转正，见 checklist_aggregates._aggregate_d2_pledge 与任务 5.1）
    Binding("d2-12.pledge-ratio", "D2-pledge-rows", AGGREGATE_ROW, "pledgeRatio",
            unit="ratio", labels_source=False),
    # D2-12 保理 CAS 23 终止确认判定（逐行 1 / 0）
    *_rows("d2-12.derecognition", "D2-factoring-rows", ("derecognition_str",)),
    # 附注账龄段分布（D2-2 各行按账龄段之和；有未分段差额时含「账龄未分段」行 aging-gap）
    *_rows("note.aging-distribution", DETAIL_KEY, ("agingAudited", "agingPrior"), "aging-*"),
)

#: 元数据 id → 勾稽标识（``d2.tb_gap`` 字面量同 ``d2_note_main.CHECK_TB_GAP``、另两条同
#: ``d2_extra_checks`` 常量；守卫断言两边相等）
CHECK_BINDINGS: dict[str, str] = {
    "d2-1.tb-check": "d2.tb_gap",
    # spec formula-center-subject-rollout 批 8（R8）：两条金额勾稽转后端（d2_extra_checks）
    "d2-1.vs-d2-2": "d2.vs_d2_2",
    "d2-1.bad-debt-vs-d2-9": "d2.bad_debt_vs_d2_9",
    # D2-4 借贷平衡转后端（2026-12-17：原剔除理由「D2-4 行不在 responses」真库核实不成立）
    "d2-4.balance-check": "d2.adjustment_balance",
}

_CALC = "由页面现算，后端没有存这个值"
_CHECK = "勾稽与判定由页面现算，后端没有存勾稽结果"
_FETCH = "由页面打开时从其他表取数，后端没有存取数结果"

#: Realtime_Registry：只在页面实时计算（或后端暂无同口径值）的元数据 id → 理由（任务 15.2；D2 守卫
#: ``test_d2_surfaced_catalog_parity`` 的绑定完备性判据要求 61 条 = 值绑定 15 + 勾稽绑定 4 + 本表 42，三者不相交）。
#: 理由经 value_hint 悬浮显示给审计员：平实中文，不写档位术语 / 模块名 / 键名（骨架判据点名）。
REALTIME: dict[str, str] = {
    # D2-1 审定表（vs-d2-2 / bad-debt-vs-d2-9 已转后端勾稽 d2_extra_checks，从 REALTIME 移出）
    "d2-1.change-rate": _CALC,
    # D2-2 明细表（逐行公式；值来源只记合计与按分类 / 账龄段汇总）
    "d2-2.closing-balance": _CALC,
    "d2-2.current-audited": _CALC,
    "d2-2.related-party-match": _CHECK,
    "d2-2.import-aux-balance": _FETCH,
    "d2-2.post-payment-from-ledger": _FETCH,
    # D2-3 坏账准备（逐行公式；值来源只记三区固定小计行）
    "d2-3.prior-audited": _CALC,
    "d2-3.current-unadjusted": _CALC,
    "d2-3.current-audited": _CALC,
    "d2-3.ecl-difference": _CHECK,
    # D2-4 调整分录汇总（balance-check 已转后端勾稽 d2.adjustment_balance，从 REALTIME 移出）
    "d2-4.debit-total": _CALC,
    "d2-4.credit-total": _CALC,
    # D2-5 分析程序
    "d2-5.turnover-rate": _CALC,
    "d2-5.turnover-days": _CALC,
    "d2-5.bad-debt-rate": _CALC,
    "d2-5.top5-concentration": _CALC,
    "d2-5.turnover-days-warning": _CHECK,
    # D2-6 关联方
    "d2-6.import-related-parties": _FETCH,
    "d2-6.total": _CALC,
    # D2-7 抽凭
    "d2-7.voucher-zone": _CHECK,
    "d2-7.mus-sample-size": _CALC,
    "d2-7.random-sample-size": _CALC,
    "d2-7.sample-size-deviation": _CHECK,
    # D2-8 政策检查
    "d2-8.historical-loss-rate": _CALC,
    "d2-8.migration-expected-loss": _CALC,
    "d2-8.non-compliant": _CHECK,
    # D2-9 / D2-10 ECL
    "d2-9.actual-from-d2-3": _FETCH,
    "d2-9.import-single-items": _FETCH,
    "d2-10.discounted-loss-rate": _CALC,
    "d2-10.migration-change-warning": _CHECK,
    # D2-11 转回核销
    "d2-11.reversal-total": _CALC,
    "d2-11.reversal-provision-total": _CALC,
    "d2-11.writeoff-total": _CALC,
    "d2-11.reversal-vs-d2-3": _CHECK,
    # D2-12 质押保理 / D2-13 业务模式（pledge-ratio 已转后端值绑定，2026-12-17 任务 5.1 分母落地）
    "d2-12.pledge-ratio-warning": _CHECK,
    "d2-13.business-model": _CHECK,
    # 附注
    "note.disclosure-amounts": _FETCH,
    # 截止测试（页面没有写入值来源的环节）
    "d2-cutoff.judgment": _CHECK,
    "d2-cutoff.auto-extract": _FETCH,
    "d2-cutoff.count": _CALC,
    "d2-cutoff.total-amount": _CALC,
    "d2-cutoff.issue-alert": _CHECK,
}

#: D2 登记（``formula_subjects.SUBJECTS["D2"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)
