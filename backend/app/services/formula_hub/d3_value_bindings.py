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

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings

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
)

#: 元数据 id → 勾稽标识（D3 本期不登记勾稽产出：页面按账龄合计、后端按性质合计核对，口径不同，见 design「第二档取舍」）
CHECK_BINDINGS: dict[str, str] = {}

_CALC = "D3 第二档评估：页面计算，值来源库暂无同口径记录"
_CHECK = "D3 第二档评估：页面勾稽 / 判定，后端没有该勾稽结果"
_FETCH = "D3 第二档评估：页面取数带入，值来源库没有同口径记录"

#: Realtime_Registry：只在页面实时计算（或后端暂无同口径值）的元数据 id → 理由（R5.3；D3 守卫的绑定完备性
#: 判据要求全部 id = 值绑定 ∪ 勾稽绑定 ∪ 本表，三者两两不相交）。
REALTIME: dict[str, str] = {
    # D3-1 审定表
    "d3-1.change-amount": _CALC,
    "d3-1.change-rate": _CALC,
    "d3-1.tb-diff": "页面按「按账龄合计」核对试算表；后端推送核对（d3_note_main.tb_gap）按「按性质合计」，口径不同不做勾稽"
                    "（design「第二档取舍」C1）",
    "d3-1.tb-diff-prior": "同上（期初）：口径不同的页面计算，且试算表锚点未写入时页面为 null，不显示假差异",
    # D3-3 调整分录
    "d3-3.debit-credit-balance": _CHECK,
    "d3-3.approved-adjustment-bringin": "后端实现（d3_adjustment_bringin，统一刷新时带入），无前端值可记；"
                                        "带入结果落在 D3-2 明细行，由明细记录追溯",
    # D3-4 分析性复核（分拆行后端未读）
    "d3-4.debit-split-total": "D3 第二档评估：借方分拆行后端未读（无读取函数），宁缺勿造",
    "d3-4.credit-split-total": "D3 第二档评估：贷方分拆行后端未读（无读取函数），宁缺勿造",
    "d3-4.split-diff": "页面「借贷差异」右侧试算表数有记录（D3-ana-tb-*-total），差异本身由页面减出，"
                       "后端不读分拆行 ⇒ 不绑（design「第二档取舍」B3）",
    "d3-4.top5": _FETCH,
    "d3-4.top5-change-amount": _CALC,
    "d3-4.top5-change-rate": _CALC,
    "d3-4.concentration-warning": _CHECK,
    # D3-5 / D3-6 / D3-7 检查表层（按既有决定 D3 检查表层不接 checklist_value_sources）
    "d3-5.long-term-import": _FETCH,
    "d3-6.related-party-import": _FETCH,
    "d3-6.related-party-end-balance": _CALC,
    "d3-7.anomaly-rate": _CALC,
    "d3-7.cross-period": _CHECK,
    "d3-7.post-period-by-customer": _FETCH,
    "d3-7.anomaly-summary": _CALC,
    "d3-7.coverage-feedback": _CALC,
    # 附注
    "note.disclosure-amounts": _FETCH,
}

#: D3 登记（``formula_subjects.SUBJECTS["D3"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)