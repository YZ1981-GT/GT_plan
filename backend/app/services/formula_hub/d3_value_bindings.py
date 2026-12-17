"""D3 预收账款：「公式元数据 id ↔ 值来源键」的唯一登记（spec d3-formula-center-onboarding-pilot C5，R5.1~R5.4）。

经 ``formula_subjects.SUBJECTS["D3"].bindings`` 懒加载，类型与两个视图在 :mod:`formula_value_bindings`。

本期只登记值来源库**已有记录**的同口径绑定（第一档：任务 1 对 Host_WP af38d218 的 wp 域值来源逐条核对，
清单见 ``tmp_d3_formula_onboarding/d3_keys.txt``，守卫 ``test_d3_value_bindings`` 钉了同一份键）；写入方 =
``d3_value_sources``（D3-adj 审定表 / D3-det-rows 明细）。来源标签一律由写入方自拼（``labels_source=False``），
登记不改变任何来源标签。

**不绑（R5.2，为 0 时写入方不写、固定段会时有时无）**：D3-adj 的 ``-aje`` / ``-rje``（``adjudication_records``
非 0 才写）；D3-det-rows 性质行的 F / G / R / S 列（``detail_records`` 非 0 才写）；D3-det-rows ``total:E``
（有记录但没有对应元数据条目）；``D3-ana-tb-*-total``（只是「借贷差异」右侧的试算表数，后端没有差异值）。

第二档（任务 5.2）已随写入方 B1 / B2 落地并从 :data:`REALTIME` 移出：``d3-2.prior-audited`` /
``end-balance`` / ``end-audited``（B1，``D3-det-rows:total:{H,O,T}``）、``d3-2.recalc-row``（上三条 + 既有
``total:Q``）、``d3-1.nature-aging-diff``（B2，``D3-adj:cross-check:current-diff``）。

``row`` 写法同 D1 / D2：``"*"`` 逐行、``"{前缀}*"`` 只认该前缀的逐行、其余为固定行。D3-adj 的分类行
（nature-* / aging-*）与合计行同在一个条目下 ⇒ 分类行审定按固定行多段登记，账龄行随项目账龄段配置变 ⇒ 逐行前缀通配。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from app.services.formula_hub.formula_value_bindings import AGGREGATE_ROW, Binding, SubjectBindings

__all__ = ["BINDINGS", "CHECK_BINDINGS", "REALTIME", "SUBJECT", "SUBJECT_BINDINGS"]

SUBJECT = "D3"

#: 写入方条目（字面量同 ``d3_value_sources`` / ``d3_adjudication``；本模块只依赖标准库，不 import）
ADJ_KEY = "D3-adj"
DETAIL_KEY = "D3-det-rows"
#: D3-adj 按款项性质固定行（``d3_adjudication.NATURE_ROWS`` 的 rowKey；账龄行随项目账龄段配置变，不走固定行）
_NATURE_ROWS = ("fixed-asset-sales", "land-use-right", "contract-invalid", "other")
#: 段名 = 款项性质文案（前端 ``d3NatureCategories.ts`` 权威标签，与 ``d3_adjudication.NATURE_ROWS`` 同源）
_NATURE_LABELS = {"fixed-asset-sales": "预收销售固定资产款", "land-use-right": "预收销售土地使用权款",
                  "contract-invalid": "合同不成立时已收取的对价", "other": "其他"}
_PERIOD_AUD = (("prior-aud", "期初审定"), ("current-aud", "期末审定"))


def _rows(meta_id: str, item: str, fields: tuple[str, ...], row: str = "*") -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, item, row, f, labels_source=False) for f in fields)


BINDINGS: tuple[Binding, ...] = (
    # D3-1 审定表：按性质固定行期初 / 期末审定（8 段；写入方对分类行审定总会写）
    *(Binding("d3-1.audited", ADJ_KEY, f"nature-{row}", f, label=f"{_NATURE_LABELS[row]} · {period}",
              labels_source=False)
      for row in _NATURE_ROWS for f, period in _PERIOD_AUD),
    # D3-1 同一批记录也是「按性质从 D3-2 聚合」的取数结果（写入方同源），登记为第二个多段条目
    *(Binding("d3-1.nature-from-d3-2", ADJ_KEY, f"nature-{row}", f, label=f"{_NATURE_LABELS[row]} · {period}",
              labels_source=False)
      for row in _NATURE_ROWS for f, period in _PERIOD_AUD),
    # D3-1 合计：按性质 / 按账龄两区块的期初 / 期末审定（4 段）
    *(Binding("d3-1.total", ADJ_KEY, f"{section}-total", f, label=f"{section_label} · {period}", labels_source=False)
      for section, section_label in (("nature", "按性质"), ("aging", "按账龄")) for f, period in _PERIOD_AUD),
    # D3-1 按审定账龄从 D3-2 聚合（逐行；行 key 随项目账龄段变 ⇒ 前缀通配，只数 aging- 行，不混合计行）
    *_rows("d3-1.aging-from-d3-2", DETAIL_KEY, ("agingAudited", "agingPrior"), "aging-*"),
    # D3-1 CAS14 合同负债提示的金额依据（「其他」类期末审定；>0 判定在页面）
    Binding("d3-1.contract-liability-hint", ADJ_KEY, "nature-other", "current-aud", labels_source=False),
    # D3-2 明细表合计（期末未审列合计；写入方总会写）
    Binding("d3-2.end-unadjusted", DETAIL_KEY, "total", "Q", labels_source=False),
    # ── 第二档（任务 5.2）：写入方 B1 / B2 产出同口径记录 ─────────────────────────
    # D3-2 合计行期初审定 / 期末余额 / 期末审定（B1，逐行重算后求和，与页面 subtotalRow 同口径）
    Binding("d3-2.prior-audited", DETAIL_KEY, "total", "H", label="期初审定", labels_source=False),
    Binding("d3-2.end-balance", DETAIL_KEY, "total", "O", label="期末余额", labels_source=False),
    Binding("d3-2.end-audited", DETAIL_KEY, "total", "T", label="期末审定", labels_source=False),
    # 行内四列重算（4 段：Q 既有 + B1 的 H / O / T；name 只有一段 ⇒ 全部用 label 覆盖段名）
    *(Binding("d3-2.recalc-row", DETAIL_KEY, "total", f, label=lbl, labels_source=False)
      for f, lbl in (("H", "期初审定"), ("O", "期末余额"), ("Q", "期末未审"), ("T", "期末审定"))),
    # D3-1 性质≠账龄差额（B2，同一审定模型两侧合计之差；判定 >0.005 在页面）
    Binding("d3-1.nature-aging-diff", ADJ_KEY, "cross-check", "current-diff", labels_source=False),
    # ── 任务 2 转正（spec d3-value-coverage-and-crosscheck）─────────────────────
    # 批 A：D3-1 变动额（逐行；写入方 adjudication_records 每行「期末审定 − 期初审定」，0 也写；
    # 页面 toPageRow / buildSubtotalRow 同口径，逐行 = nature-* / aging-* 分类行）
    *_rows("d3-1.change-amount", ADJ_KEY, ("change",)),
    # 变动率（同批 A 之后的小修）：D 循环模板口径 ``calcAdjudicationChangeRate``；写入方
    # adjudication_records 每行「变动额 ÷ 期初审定」（复用 D1 的 template_change_rate），算不出的行不记
    # ⇒ unit=ratio 库内存小数（同 D1-1.change-rate / d3-7.anomaly-rate 先例）
    *(Binding("d3-1.change-rate", ADJ_KEY, "*", "change-rate", labels_source=False, unit="ratio"),),
    # 批 B：D3-3 借贷平衡（d3_checklist_records._aggregate_d3_adjustment_balance；
    # isBalanced = 精确相等，同页面 debitTotal === creditTotal，与 D4-4 的 <0.005 不同）
    *(Binding("d3-3.debit-credit-balance", "D3-aje-rows", AGGREGATE_ROW, f, label=label,
              labels_source=False, unit=unit)
      for f, label, unit in (("debitTotal", "借方合计", None), ("creditTotal", "贷方合计", None),
                             ("balanceDiff", "借贷差额", None), ("isBalanced", "借贷是否平衡", "bool"))),
    # 批 C：D3-4 分拆合计 / 差异（d3_checklist_records._aggregate_d3_analysis_splits；
    # 差异只在试算表总计有值来源记录时产出，段缺失 = None。name「借贷差异」只有 1 段 ⇒ part 不登记、
    # 段名全用 label（同 d3-2.recalc-row 先例；登记 part=0/1 会撞 part_out_of_range 守卫））
    *(Binding("d3-4.debit-split-total", "D3-ana-debit-rows", AGGREGATE_ROW, "splitTotal",
              labels_source=False),
      Binding("d3-4.credit-split-total", "D3-ana-credit-rows", AGGREGATE_ROW, "splitTotal",
              labels_source=False),
      Binding("d3-4.split-diff", "D3-ana-debit-rows", AGGREGATE_ROW, "splitDiff",
              label="借方差异", labels_source=False),
      Binding("d3-4.split-diff", "D3-ana-credit-rows", AGGREGATE_ROW, "splitDiff",
              label="贷方差异", labels_source=False)),
    # 批 D：D3-6 行级期末（写入方 d3_checklist_records 逐行「期初 + 贷方 − 借方」，0 也写）
    *_rows("d3-6.related-party-end-balance", "D3-rp-rows", ("endBalance",)),
    # 批 D：D3-7 凭证检查汇总（d3_checklist_records._aggregate_d3_voucher_summary；
    # 比率字段 unit=ratio——库里存小数（0.15 = 15%），前端显示 ×100（同 D1-pledge / D1-13 先例，
    # 共享库现值 0.0741 / 0.2778 已核实）；计数字段 unit=count）
    Binding("d3-7.anomaly-rate", "D3-vc-current-rows", AGGREGATE_ROW, "anomalyRate",
            labels_source=False, unit="ratio"),
    *(Binding("d3-7.anomaly-summary", "D3-vc-current-rows", AGGREGATE_ROW, f, label=label,
              labels_source=False, unit="count")
      for f, label in (("anomalyTotal", "异常总笔数"), ("crossPeriodCount", "跨期疑点笔数"))),
    *(Binding("d3-7.coverage-feedback", "D3-vc-current-rows", AGGREGATE_ROW, f, label=label,
              labels_source=False, unit=unit)
      for f, label, unit in (("checkedCount", "已检查笔数", "count"),
                             ("completedCount", "已完成核对笔数", "count"),
                             ("completionRate", "核对完成率", "ratio"),
                             ("countCoverageRate", "笔数覆盖率", "ratio"),
                             ("checkedAmount", "已检查金额合计", None))),
)

#: 元数据 id → 勾稽标识（spec d3-value-coverage-and-crosscheck 方向 a：页面按账龄合计、后端按同口径并列新增结构化勾稽；
#: 推送告警仍按性质合计，由 ``d3_note_main.warnings`` 出，文字不变。值是 ``d3_aging_tb_check`` 常量的字面量，守卫断言相等）
CHECK_BINDINGS: dict[str, str] = {
    "d3-1.tb-diff": "d3.aging_tb_diff",
    "d3-1.tb-diff-prior": "d3.aging_tb_diff_prior",
}

_CALC = "由页面现算，后端没有存这个值"
_CHECK = "勾稽与判定由页面现算，后端没有存勾稽结果"
_FETCH = "由页面打开时从其他表取数，后端没有存取数结果"

#: Realtime_Registry：只在页面实时计算（或后端暂无同口径值）的元数据 id → 理由（R5.3；D3 守卫的绑定完备性
#: 判据要求全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表，三者两两不相交）。
#: 🔴 理由会作为公式中心「计算值」列的悬浮说明直接给审计员看（``formula_values.attach_hint``）：
#: 只写平实中文，不写设计稿档位术语 / 内部模块名 / design 编号 / 值来源键名（守卫
#: ``meta_parity_skeleton.realtime_reason_problems`` 卡点，D3 parity 守卫已接线）。
REALTIME: dict[str, str] = {
    # D3-1 审定表（tb-diff / tb-diff-prior 已转结构化勾稽 d3.aging_tb_diff[_prior]，从 REALTIME 移出；
    # change-amount / change-rate 已转值绑定：批 A + 变动率小修，写入方 adjudication_records 同批产出）
    # D3-3 调整分录（debit-credit-balance 已转值绑定，任务 2 批 B）
    "d3-3.approved-adjustment-bringin": "由后端在统一刷新时带入，没有前端值；带入结果落在 D3-2 明细行，由明细记录追溯",
    # D3-4 分析性复核（分拆合计 / 差异已转值绑定，任务 2 批 C；top5 系列是纯展示排序，后端记名次键位脆弱，留）
    "d3-4.top5": _FETCH,
    "d3-4.top5-change-amount": _CALC,
    "d3-4.top5-change-rate": _CALC,
    "d3-4.concentration-warning": _CHECK,
    # D3-5 / D3-6 / D3-7 检查表层（long-term-import / related-party-import / post-period-by-customer 是
    # 页面从 D3-2 现筛的派生行，不落库 ⇒ 留；end-balance / anomaly-rate / anomaly-summary /
    # coverage-feedback 已转值绑定，任务 2 批 D；cross-period 是录入时点判定，结果已写进行内）
    "d3-5.long-term-import": _FETCH,
    "d3-6.related-party-import": _FETCH,
    "d3-7.cross-period": _CHECK,
    "d3-7.post-period-by-customer": _FETCH,
    # 附注
    "note.disclosure-amounts": _FETCH,
}

#: D3 登记（``formula_subjects.SUBJECTS["D3"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)