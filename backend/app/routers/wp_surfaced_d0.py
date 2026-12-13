"""D0 函证域公式管理中心可见化条目 —— wp_formula 的伴生模块（行数门禁拆分，2026-12-12）。"""
from __future__ import annotations


def d0_confirmation_surfaced_rows(wp_code: str) -> list[dict]:
    """D0 函证域公式管理中心可见化：按豁免声明的 componentType 挂只读条目（P2b，2026-12-12）。

    函证域自有计算的真实实现（条目文案与之一一对应，不臆造）：
    * ``useConfirmationData.computeConfirmedAmount`` —— 可确认金额四规则（用户覆盖 > 相符 > 不符 >
      未回函消极式/积极式）；
    * ``useConfirmationData.coverageMetrics`` —— 回函率（笔数口径）/ 函证覆盖率 / 确认覆盖率 /
      预警等级（population 缺失时覆盖率为 null，不误导）；
    * ``f0SummaryAggregation.checkAltConsistency`` / ``detectAltOverlapRows`` —— 替代确认勾稽与
      R37 双算风险（D0-5/D0-6 替代程序表）；
    * ``useDiffReconcileData.computeDifference`` —— 差异调节差额（D0-4）。

    条目挂在该 sheet 自身编码上（sheet_codes=[wp_code]），formula 用中文算式描述而非
    ``TB('')`` 可执行语法——函证计算不在公式引擎求值域内，描述性公式只作说明（与
    NO_COMPUTATION 登记同性质，只读投影不参与健康度分母）。
    """
    rows: list[dict] = []

    def add(row_code: str, name: str, formula: str, cat: str, desc: str, src: str) -> None:
        rows.append({
            "id": f"D0-surfaced-{row_code}-{len(rows)}", "readonly": True,
            "sheet_codes": [row_code], "row_code": row_code, "row_name": name,
            "formula": formula, "formula_category": cat,
            "formula_description": desc, "formula_source": src,
        })

    if wp_code == "D0-1":
        add(wp_code, "可确认金额 · 四规则派生",
            "用户覆盖值 > 相符→账面金额 > 不符→回函金额 > 未回函（消极式→账面金额 / 积极式→替代确认金额）",
            "计算", "computeConfirmedAmount：行级可确认金额派生，保存时同步写 confirmed_amount",
            "函证组件 useConfirmationData")
        add(wp_code, "回函率（笔数口径）", "已回函笔数 ÷ 已发函笔数 × 100%",
            "计算", "coverageMetrics.reply_coverage：防除零（未发函按 0）；<80% 预警 danger",
            "函证组件 useConfirmationData")
        add(wp_code, "函证覆盖率 / 确认覆盖率", "发函总额 ÷ 科目审定总额 × 100%（确认口径：已确认金额 ÷ 科目审定总额）",
            "计算", "population 缺失或 ≤0 时返回 null 不误导（Skip-on-missing）；<50% 且回函达标才 warn",
            "函证组件 useConfirmationData")
    elif wp_code == "D0-4":
        add(wp_code, "差异金额", "函证金额 − 回函金额（相符时强制 0）",
            "计算", "computeDifference：精确小数（分位取整）；金额字段变更即时重算",
            "函证组件 useDiffReconcileData")
        add(wp_code, "重大性判定", "|差异金额| ≥ 实际执行重要性 ⇒ 标记重大差异",
            "逻辑审核", "isOverMateriality：重要性未配置或不 >0 时不误报",
            "函证组件 useDiffReconcileData")
    elif wp_code in ("D0-5", "D0-6"):
        add(wp_code, "替代确认勾稽", "上区「替代后可确认金额」合计 ?= 本表四区块凭证金额合计（容差 0.01）",
            "逻辑审核", "checkAltConsistency：两侧不符/单侧有数 ⇒ mismatch 点名；两侧都无数 ⇒ no-data 不误报",
            "函证组件 f0SummaryAggregation")
        add(wp_code, "双算风险行检测", "可确认金额 = 替代确认金额 且非零 ⇒ 该笔可能被算两次（R37 口径）",
            "逻辑审核", "detectAltOverlapRows：如实暴露不改公式（积极式未回函派生所致）",
            "函证组件 f0SummaryAggregation")
    # 其余 D0 编码（D0-2/D0-3/D0-4b/D0-7/D0-8）以录入与判定清单为主，无独立数值计算：
    # 挂一条说明条目，避免公式管理中心恒空让用户误判「没查到」。
    else:
        add(wp_code, "本页无独立数值计算", "录入 / 判定清单类底稿（confirmation-v1），无行级公式引擎计算",
            "无计算", "自有交互与状态机在函证组件内部；数值汇总类计算见 D0-1 汇总表条目",
            "函证组件域（架构分工，见 D0_CONFIRMATION_EXEMPTION）")
    return rows
