"""D-cycle Tier A 提取公式预设库 + 读时收敛（预设 ∪ 用户 wp_formula）.

spec: .kiro/specs/d-cycle-four-table-extraction-formulas/
      (Requirements 3.3, 5.4, 5.5 / Property 5, 8)

- `load_presets(wp_code)`：读 `d_cycle_extraction_presets.json`（mtime 缓存），
  返回该 wp_code 的 Tier A 默认公式绑定列表；文件缺失/解析失败 → `[]`。
- `resolve_effective(db, wp_id, wp_code, project_id)`：**读时收敛** =
  预设 ∪ 用户 `wp_formula`。每锚点唯一，优先级 **禁用 > 用户 custom > 预设**
  （Property 5 / R5.4 R5.5）；预设未落库不丢失（同锚点无用户覆盖时仍出现，source=preset）。
  每个绑定的 anchor 经 `anchor_registry.is_known_anchor(wp_code, anchor)` 校验，
  未知锚点丢弃 + 告警（Property 8 复用 / R6.2 —— 防提取种子写到不存在字段）。

**禁用标记**（R5.5）：用户 `wp_formula` 满足以下任一即视为「禁用」（该锚点不再自动填充，
区别于「恢复默认」的删除）：
  * `category == '__disabled__'`，或
  * `expression` 为空/纯空白。

Binding（内存 dict，不新建表）：
  { wp_code, sheet_name, anchor, expression, formula_type, description, source, tier }
  source ∈ {preset, custom, disabled}；tier == "A"。
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.d_cycle_extraction.anchor_registry import is_known_anchor

logger = logging.getLogger(__name__)

# __file__ = backend/app/services/d_cycle_extraction/presets.py
# parents[3] = backend
_PRESETS_PATH: Path = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "d_cycle_extraction"
    / "d_cycle_extraction_presets.json"
)

_DISABLED_CATEGORY = "__disabled__"

# source 枚举
SOURCE_PRESET = "preset"
SOURCE_CUSTOM = "custom"
SOURCE_DISABLED = "disabled"

# ─── Tier A 取数语义标注（P1-4：审定/未审口径消歧）────────────────────────────
#
# 🔴 关键口径澄清：Tier A 可编辑公式 `TB('code','列')` 经 `wp_formula_eval_service`
# 读 **trial_balance**（审定汇总，`_COLUMN_MAP`：期末余额/审定数→audited_amount），
# 是「TB↔审定核对标量」；而 Tier B（D6）seed 读 **tb_balance**（原始余额，
# opening/closing = 未审）。二者虽同经 get_active_filter，但**不同物理表、不同列、
# 不同语义（审定 vs 未审）**。面板须标注，避免审计师把核对标量当未审 seed。
_TB_COLUMN_RE = re.compile(r"""["']([^"']+)["']\s*\)""")

# 列名 → 语义（对齐 wp_formula_eval_service._COLUMN_MAP）
_COLUMN_SEMANTIC = {
    "期末余额": "审定数",
    "审定数": "审定数",
    "年初余额": "期初余额",
    "期初余额": "期初余额",
    "未审数": "未审数",
    "RJE调整": "重分类调整",
    "AJE调整": "账项调整",
}


def tier_a_semantic(expression: str | None) -> str:
    """从 Tier A 公式表达式派生取数语义标注（P1-4）.

    Tier A 走 `trial_balance`（审定/核对口径），与 Tier B `tb_balance`（未审 seed）
    口径不同。返回带数据源标注的短语义标签，供公式管理面板展示消歧。
    表达式为空/无法解析列名 → 返回通用标注（仍标 trial_balance 审定口径）。
    """
    if not expression:
        return ""
    m = _TB_COLUMN_RE.search(expression)
    col = (m.group(1).strip() if m else "")
    sem = _COLUMN_SEMANTIC.get(col, "")
    if sem:
        return f"试算表{sem}（trial_balance 核对标量，≠ tb_balance 未审 seed）"
    return "试算表取数（trial_balance 核对标量，≠ tb_balance 未审 seed）"

# ─── mtime 缓存 ────────────────────────────────────────────────────────────────

_lock = threading.Lock()
_cached_mtime: float | None = None
# wp_code -> list[preset binding dict]
_cache: dict[str, list[dict]] = {}


def _normalize_preset_entry(wp_code: str, entry: Any) -> dict | None:
    """把 JSON 预设条目规范化为 Binding dict（缺 anchor/expression 视为无效跳过）。"""
    if not isinstance(entry, dict):
        return None
    anchor = str(entry.get("anchor") or "").strip()
    expression = str(entry.get("expression") or "").strip()
    if not anchor or not expression:
        return None
    return {
        "wp_code": wp_code,
        "sheet_name": str(entry.get("sheet_name") or "").strip(),
        "anchor": anchor,
        "expression": expression,
        "formula_type": str(entry.get("formula_type") or "auto_calc").strip(),
        "description": str(entry.get("description") or "").strip(),
        "label": str(entry.get("label") or "").strip(),
        "source": SOURCE_PRESET,
        "tier": "A",
    }


def _load_all() -> dict[str, list[dict]]:
    """按 mtime 缓存加载预设库。缺失/解析失败 → 空 dict（该 wp 无 Tier A）。"""
    global _cached_mtime, _cache
    with _lock:
        try:
            mtime = _PRESETS_PATH.stat().st_mtime
        except OSError:
            _cached_mtime = None
            _cache = {}
            return _cache

        if _cached_mtime == mtime:
            # 命中缓存（注意：空 dict 也是有效缓存，靠 mtime 相等判定）
            return _cache

        try:
            raw = json.loads(_PRESETS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("d_cycle_extraction_presets 解析失败: %s", exc)
            _cached_mtime = mtime
            _cache = {}
            return _cache

        parsed: dict[str, list[dict]] = {}
        if isinstance(raw, dict):
            for wp_code, entries in raw.items():
                if wp_code.startswith("_"):  # 跳过 _meta 等元数据键
                    continue
                if not isinstance(entries, list):
                    continue
                bindings: list[dict] = []
                for entry in entries:
                    norm = _normalize_preset_entry(wp_code, entry)
                    if norm is not None:
                        bindings.append(norm)
                parsed[wp_code] = bindings

        _cached_mtime = mtime
        _cache = parsed
        return _cache


# ─── 公开 API ──────────────────────────────────────────────────────────────────


def load_presets(wp_code: str) -> list[dict]:
    """返回某 wp_code 的 Tier A 预设公式绑定列表（预设不落库）.

    文件缺失/解析失败/该 wp_code 无预设 → `[]`。
    """
    if not wp_code:
        return []
    presets = _load_all().get(wp_code, [])
    # 返回副本，防调用方污染缓存
    return [dict(b) for b in presets]


def _is_disabled(formula: Any) -> bool:
    """判定用户公式是否为「禁用」标记（R5.5）：分类 ``__disabled__`` 或表达式为空。"""
    if getattr(formula, "disabled", False):
        return True
    category = (getattr(formula, "category", None) or "").strip()
    expression = (getattr(formula, "expression", None) or "").strip()
    return category == _DISABLED_CATEGORY or not expression


def _formula_to_binding(wp_code: str, formula: Any) -> dict:
    """把有效定义（``wp_effective.CellFormula``）或 ORM 行转 Binding dict（custom 或 disabled）。"""
    disabled = _is_disabled(formula)
    sheet = getattr(formula, "sheet", None) or getattr(formula, "sheet_name", None) or ""
    anchor = getattr(formula, "cell", None) or getattr(formula, "target_cell", None) or ""
    return {
        "wp_code": wp_code,
        "sheet_name": str(sheet).strip(),
        "anchor": str(anchor).strip(),
        "expression": (getattr(formula, "expression", None) or "").strip(),
        "formula_type": (getattr(formula, "formula_type", None) or "auto_calc").strip(),
        "description": (getattr(formula, "description", None) or "").strip(),
        "source": SOURCE_DISABLED if disabled else SOURCE_CUSTOM,
        "tier": "A",
    }


async def resolve_effective(
    db: AsyncSession,
    wp_id: UUID | str,
    wp_code: str,
    project_id: UUID | str,
) -> list[dict]:
    """读时收敛：预设 ∪ 用户 wp_formula，每锚点唯一（禁用 > 用户 custom > 预设）.

    Property 5：预设未落库不丢失（同锚点无用户覆盖时仍以 source=preset 出现）；
                用户覆盖同锚点时以 custom/disabled 取代预设。
    Property 8：每个绑定 anchor 必 ∈ `is_known_anchor(wp_code, anchor)`，
                未知锚点丢弃 + 告警（不静默写空）。

    Returns:
        `list[Binding dict]`，按 (sheet_name, anchor) 排序。
    """
    # 1. 预设（校验锚点合法性）
    effective: dict[str, dict] = {}
    for b in load_presets(wp_code):
        anchor = b["anchor"]
        if not is_known_anchor(wp_code, anchor):
            logger.warning(
                "d_cycle 预设锚点未知，丢弃: wp_code=%s anchor=%s", wp_code, anchor
            )
            continue
        effective[anchor] = b

    # 2. 有效定义覆盖（ADR-FGR-08：本项目 > 全局，与 coordinator / 预填同一来源，不直查 wp_formula）。
    #    本项目停用行一并取回（include_disabled），同锚点禁用 > custom > 预设。
    #    「preset」层是预填映射（prefill_formula_mapping）而非本模块的 Tier A 预设库 ⇒ 不参与覆盖。
    from app.services.workpaper_effective_definitions import effective_cell_definitions

    try:
        _, cells = await effective_cell_definitions(
            db, _as_uuid(project_id), _as_uuid(wp_id), include_disabled=True,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("resolve_effective 读取底稿有效公式失败: %s", e)
        cells = []

    for cell in cells:
        if cell.layer == "preset":
            continue
        anchor = (cell.cell or "").strip()
        if not anchor:
            continue
        if not is_known_anchor(wp_code, anchor):
            logger.warning(
                "d_cycle 用户公式锚点未知，丢弃: wp_code=%s anchor=%s", wp_code, anchor
            )
            continue
        effective[anchor] = _formula_to_binding(wp_code, cell)

    return sorted(
        effective.values(),
        key=lambda b: (b.get("sheet_name", ""), b.get("anchor", "")),
    )


# ─── 推送独占锚点（spec d1-formula-management-and-save-integrity-closure R2）──────────
#
# 全部 Tier A 锚点（试算平衡表数核对标量）都是公式推送 system 规则的独占键：推送值落库后
# render 种子「手工优先」跳过、推送用自己的表达式 ⇒ 在底稿节点改 Tier A 公式不生效。
# 这里把这类锚点的表达式换成本项目**有效**推送公式（含全局 / 本项目改写）并标只读，
# GET 显示与 render 种子同口径；改写入口只有「公式推送」页。

SOURCE_PUSH = "push"


def push_owned_rule_id(wp_code: str | None, anchor: str) -> str | None:
    """该锚点由哪条推送规则（来源为公式）写入；不是推送独占锚点 → None。``wp_code=None`` = 任一底稿。"""
    from app.services.formula_push.engine import load_push_rules

    for rule in load_push_rules():
        t = rule.target
        if (wp_code is None or rule.wp_code == wp_code) and t.domain == "workpaper" and t.item_id == anchor \
                and rule.source.kind == "formula":
            return rule.rule_id
    return None


async def apply_push_ownership(db: AsyncSession, project_id: UUID | str, wp_code: str,
                               bindings: list[dict]) -> list[dict]:
    """对 :func:`resolve_effective` 的结果套推送独占：独占锚点换成本项目有效推送公式并标只读。

    GET 公式列表与 render 种子都在 ``resolve_effective`` 之后调用本函数（同一口径）；
    非独占锚点原样返回。规则停用 / 失效 ⇒ ``source=disabled``（种子跳过、GET 不求值）。
    """
    effective = {b.get("anchor"): b for b in bindings}
    owned = {a: rid for a in effective if a and (rid := push_owned_rule_id(wp_code, a))}
    if not owned:
        return list(bindings)
    by_id: dict[str, Any] = {}
    try:
        from app.services.formula_settings.push_settings import effective_push_rules

        rules, _ = await effective_push_rules(db, _as_uuid(project_id))
        by_id = {r.rule_id: r for r in rules}
    except Exception as e:  # noqa: BLE001 — 读有效定义失败：按规则清单（系统预设）显示，仍只读
        logger.warning("d_cycle 推送有效公式读取失败（按系统预设显示）: %s", e)
        from app.services.formula_push.engine import load_push_rules

        by_id = {r.rule_id: r for r in load_push_rules()}
    for anchor, rid in owned.items():
        b = dict(effective[anchor])
        rule = by_id.get(rid)
        active = rule is not None and rule.status == "active"
        b.update(
            expression=(rule.source.expression or "").strip() if rule is not None else b.get("expression", ""),
            source=SOURCE_PUSH if active else SOURCE_DISABLED,
            readonly=True, push_rule_id=rid, push_status=rule.status if rule is not None else "missing",
            # 推送状态表的目标地址：公式管理点这一行即可在「数据链路」页签查来源（formula-hub §8.6）
            push_addr_id=_push_addr_id(rule),
        )
        effective[anchor] = b
    return [effective[b.get("anchor")] for b in bindings]


def _push_addr_id(rule: Any) -> str | None:
    target = getattr(rule, "target", None)
    if target is None or getattr(target, "domain", None) != "workpaper":
        return None
    from app.services.formula_push.rules import workpaper_addr_id

    return workpaper_addr_id(target.wp_code, target.sheet_code, target.item_id)


def _as_uuid(value: UUID | str) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


# ─── Tier B 只读溯源描述（描述四表库 prefill 填什么，非可编辑公式）──────────────
#
# 只登记**确实由 Tier B 四表库预填/归集**填充的锚点（对齐各 render 策略实际接入 +
# `README.md` 差异矩阵），未接入 Tier B 的循环留空（诚实，不臆造 / R7.4）。
# D6 原值区原先接入 render `adjudication_prefill`，现改由公式管理把 1141 种入 D6-2 明细；D2 因 D2-1 审定表
# 按信用风险组合分类、TB 1122 无该维度而**不做审定表 seed**（宁缺勿造 R3.4），仅登记其
# D2-2 明细四表库归集来源作只读溯源。D1/D3/D4/D5/D7 待各自 Wave 接入后再补条目。
#
# 每条描述性、不可编辑（editable=False，source="prefill"，tier="B"）：审计师在
# 公式管理面板据此知道「这块数从四表库哪来」，但不能把复杂归集当单条公式编辑
# （分类/账龄/客户/叶子按名归集无法压成单条 TB/SUM_TB 公式）。

_TIER_B_PROVENANCE: dict[str, list[dict]] = {
    "D6": [
        {
            "sheet_name": "D6-1",
            "anchor": "D6-1-tb-amount",
            "description": (
                "审定表 TB↔审定核对行 ← 公式推送规则写入的 TB('1141','期末余额')（1141 合同"
                "资产总额）。🔴 2026-08-01 科目码纠正：原登记 TB('1402','期末余额') —— 1402 是"
                "**在途物资**（存货类，属 F2 循环），活体实证该码有 12 行/136,268.13 数据"
                "→ 错误预设会把存货的钱当合同资产带进审定表（不是恒空，是显示错数）。"
                "合同资产科目为 1141（标准科目表实证 direction=debit），report_config 报表行"
                "BS-011 四准则一律 TB('1141','期末余额')。"
            ),
        },
        {
            "sheet_name": "D6-1",
            "anchor": "D6-1-adj-block1-*-priorUnadjusted / currentUnadjusted",
            "description": (
                "审定表 一、原值(block1) 期初/期末未审 ← D6-2 明细按合同类型 SUMIF（审定表模型 "
                "formula_hub/d6_adjudication.py）；D6-2 由公式管理「刷新」从 tb_aux_balance 1141 "
                "辅助维度种入（get_active_filter 数据集版本，已有行只跟随金额）。原「打开页面时把 "
                "1141 叶子子科目写进原值区手工格」已删（spec d5-d6-d7-formula-hub-linkage §5）"
            ),
        },
        {
            "sheet_name": "D6-1",
            "anchor": "d6_impairment_tb resolver",
            "description": (
                "合同资产减值准备期初/期末未审 ← trial_balance **1142「合同资产减值准备」**"
                "或 **1231-05「坏账准备-合同资产」**（标准科目表实证，客户二选一取并集）。"
                "🔴 2026-08-01 科目码纠正：原两版 `_IMPAIRMENT_ACCOUNT_CODES` 都错——先是"
                "`['140201','1402.01']`（1402=在途物资，连科目族都错），纠正 1402 后机械平移"
                "成 `['114101','1141.01']`（把借方资产科目 1141 的子科目当备抵，仍取不到"
                "减值数据）。"
            ),
        },
        {
            "sheet_name": "D6-2",
            "anchor": "D6-2-rows",
            "description": (
                "明细表 期初未审/借贷方发生额/期后结算 ← tb_aux_balance 1141 按客户/合同"
                "维度归集 + 次年序时账 1141 贷方（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
    ],
    # D2：诚实登记——只描述**确实由四表库归集**填充的锚点（D2-2 明细），且明确
    # 声明 D2-1 分类行**不做四表库 seed**（宁缺勿造 R3.4）。审定表分类未审是 SUMIF
    # 派生自 D2-2，不是四表库直接填。
    "D2": [
        {
            "sheet_name": "D2-2",
            "anchor": "D2-detail-rows",
            "description": (
                "明细表 期初未审/借贷方发生额/期后回款 ← tb_aux_balance 1122 按**客户维度**"
                "归集（importFromAuxBalance）+ 序时账期后回款（importPostPaymentFromLedger）"
                "（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
        {
            "sheet_name": "D2-1",
            "anchor": "D2-adj-(individual|aging|customer-type)-*",
            "description": (
                "审定表分类行（单项计提/账龄组合/客户类型组合）未审数**不从四表库填**："
                "TB 1122 只有科目总额、无信用风险组合维度（宁缺勿造 R3.4）→ 分类未审由"
                "D2-2 明细按信用风险组合方式 SUMIF 聚合派生。可从四表库干净取的仅"
                "D2-adj-tb-amount，由公式推送规则写入，**净额口径**"
                "TB('1122','期末余额') - TB('1231-02','期末余额')（原值 1122 − 坏账准备"
                "1231-02；🔴 2026-08-01 由原值口径修正：源模板 审定表D2-1 被比较项是"
                "「三、应收账款净值」合计 A27，report_config BS-006 soe_standalone 同口径，"
                "取原值会产生恰好等于坏账准备的假差异，与 D1 同款缺陷同期修正）。"
            ),
        },
    ],
    # D1：实证纠正（d1-four-table-extraction-formula-wiring）——客户科目表叶子层已干净编码
    # 原值（1121.01/.02/.03）与坏账（1231.01）维度，故 D1-2/D1-4 现由 tb_balance 叶子 seed；
    # D1-1 审定表分类行经既有 cross-sheet 由 D1-2/D1-4 派生（TB → D1-2/D1-4 → D1-1 链）。
    # 另登记 D1 各底稿间连接取数关系（R4.3，只读溯源，复杂归集不压成单条公式）。
    "D1": [
        {
            "sheet_name": "D1-科目定位",
            "anchor": "tb_source_codes",
            "description": (
                "🔴 D1 全部四表取数的**科目定位**均由报表规则映射驱动（不再硬编码前缀）："
                "报表行 BS-005「应收票据」→ report_config.formula（按项目 applicable_standard "
                "精确匹配；实证 soe_standalone 是 TB('1121','期末余额')-TB('1231-01','期末余额')，"
                "listed_* 只有 TB('1121',…)）→ 标准码 → account_mapping(project_id) 反解 → "
                "该项目**原始科目码**（tb_balance/tb_aux_balance 存原始码，如 1121.01 / 1231.01）。"
                "备抵科目按 account_chart(direction='credit') 或名称含「坏账准备/减值准备」拆分。"
                "任一环失败一律 fail-open 回退 1121 / 1231 前缀（等价改动前行为），"
                "解析来源见 render 输出的 tb_source_codes.resolved_from。"
            ),
        },
        {
            "sheet_name": "D1-2",
            "anchor": "D1-cat-rows",
            "description": (
                "原值明细表(按类别) 期初未审/本期增减 ← **tb_balance 原值科目叶子子科目**"
                "（科目由 BS-005 报表映射解析，实证 1121.01 银行承兑→fixed-bank / 1121.02 "
                "商业承兑→fixed-commercial / 1121.03 信用证等→动态行；priorUnadjusted=期初余额, "
                "currentIncrease=借方发生额, currentDecrease=贷方发生额 → 期末未审=期初+增−减"
                "=期末余额，roll-forward 守恒，源模板 H11=B11+F11-G11）"
                "（get_active_filter 数据集版本，只取叶子防双算，手工优先，seed_d1_detail_rows）"
            ),
        },
        {
            "sheet_name": "D1-4",
            "anchor": "D1-bd-portfolio-rows",
            "description": (
                "坏账准备明细表 按组合计提期初/本期净变动 ← **tb_balance 坏账科目叶子**"
                "（标准码 1231-01 经 account_mapping 反解到客户原始码，实证 1231.01 "
                "坏账准备_应收票据；credit 备抵，abs 归一为计提口径正值；净减少记入本期转回、"
                "净增加记入本期计提，roll-forward 守恒）。**仅当反解退化为宽前缀时才叠名称过滤**"
                "（防把 1231.02 应收账款 / 1231.03 其他应收款的坏账一并算进来）。"
                "单项/组合细分与五列拆分由 D1-15 ECL 测算细化（宁缺勿造，手工优先）"
            ),
        },
        {
            "sheet_name": "D1-4",
            "anchor": "D1-bd-notetype-rows",
            "description": (
                "坏账准备**按票据种类小计**块（源模板 D1-4 R23「银行承兑汇票小计」/ R24「商业承兑"
                "汇票小计」）—— 专门喂 D1-1 审定表「二、应收票据坏账准备」区块"
                "（源模板 D1-1!B12='坏账准备明细表D1-4'!B23、F12=!K23）。"
                "**不从四表库填**：tb_balance 的坏账科目只有总额、无票据种类拆分，按原值比例"
                "分摊坏账没有审计依据（坏账按单项/组合计量）→ 由 D1-4 明细行按票据种类求和"
                "（明细行显式选择 / 行名写明 / D1-2 只有一种票据），找不到种类的行单独报出（宁缺勿造）"
            ),
        },
        {
            "sheet_name": "D1-3",
            "anchor": "D1-cust-rows",
            "description": (
                "客户明细表 期初/借贷发生额/期末 ← **tb_aux_balance 原值科目 aux_type='客户'** "
                "维度归集（实测 1121.01/.02/.03 均有客户维度；多票据种类同客户按客户名合并、"
                "票据种类以「/」连接）；期后兑付/回款 ← **序时账 1121 贷方**（资产负债表日后"
                "贷方发生额 = 票据承兑收款，按客户名归集）"
                "（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
        # ─── 各底稿间连接取数溯源（R4.3，cross-sheet，非四表库直取）──────────────
        {
            "sheet_name": "D1-1",
            "anchor": "D1-adj-rows（原值区 gross-{票据种类}）",
            "description": (
                "审定表 一、原值 每个票据种类一行（按 D1-2 实际出现的种类出行，模板预置但无数的种类不出行），"
                "未审 ← **D1-2 同票据种类明细**（readD1CategoryAmounts：期初未审 + 本期增加 − 本期减少），"
                "逐格可人工覆盖；后端「底稿表间关联」同步（formula_hub.linkage_d1）。期末审计调整 / 重分类 ← "
                "已审批调整分录（d1_adjustment_bringin 自动带入或「带入调整」手工分配）。"
                "完整链：四表叶子科目 → D1-2 → D1-1 原值，每格来源在「🔗 数据链路」页签可逐级追溯。"
            ),
        },
        {
            "sheet_name": "D1-1",
            "anchor": "D1-adj-rows（坏账区 bd-{票据种类}）",
            "description": (
                "审定表 二、坏账准备 每个票据种类一行，未审 ← **D1-4 明细行按票据种类求和**"
                "（deriveD1NoteTypeRows：明细行显式选择 > 行名写明 > D1-2 只有一种票据有余额；判不出种类的行不计入并点名）。"
                "D1-4 按组合计提行由四表坏账科目叶子种子。净值 = 原值 − 坏账（computed 不落库）。"
            ),
        },
        {
            "sheet_name": "D1-1",
            "anchor": "D1-adj-tb-amount",
            "description": (
                "审定表 TB↔审定净值核对行 ← 公式推送规则 D1.adj_tb_amount（期初 D1.adj_tb_amount_prior）写入，"
                "净额口径 TB('1121','期末余额') − TB('1231-01','期末余额')；在「公式推送」页改写。"
            ),
        },
        {
            "sheet_name": "D1-4",
            "anchor": "D1-bd-*-rows ↔ D1-15",
            "description": (
                "坏账准备期末合计 ↔ **D1-15 ECL 测算应计提减值合计**（useD1CrossSheet "
                "eclVsBadDebtDiff：二者理论应一致，差异>阈值提示复核）。ECL 模型是坏账准备"
                "计提充分性的独立验算源，非四表库直取。"
            ),
        },
        {
            "sheet_name": "D1-1",
            "anchor": "D1-endorse-discount-rows（表外披露）",
            "description": (
                "已贴现尚未到期「未终止确认」汇票合计 + 已背书转让尚未到期合计 ← **D1-8 背书"
                "贴现明细表**（useD1CrossSheet discountNotDerecognizedTotal/endorsedTransferTotal，"
                "表外披露口径，与 D5 应收款项融资勾稽），非四表库直取。"
            ),
        },
    ],
    # D3：诚实登记——只描述**确实由四表库归集**填充的锚点（D3-2 明细 ← tb_aux_balance 2203
    # 客户维度归集），且明确声明 D3-1 审定表双区块分类行（按性质/按账龄）**不做四表库 seed**
    # （宁缺勿造 R3.4）。审定表未审由 D3-2 明细 SUMIF 聚合派生。
    "D3": [
        {
            "sheet_name": "D3-2",
            "anchor": "D3-det-rows",
            "description": (
                "明细表 期初/期末未审等 ← tb_aux_balance 2203 按**客户维度**归集"
                "（importFromAuxBalance → /d3/import-aux-balance）"
                "（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
        {
            "sheet_name": "D3-1",
            "anchor": "D3-adj-(nature|aging)-*",
            "description": (
                "审定表双区块分类行（一、按性质：固定资产/土地使用权/合同不成立对价/其他；"
                "二、按账龄段）未审数**不从四表库填**：TB 2203 只有科目总额、无「性质/账龄」"
                "组合维度（宁缺勿造 R3.4）→ 分类未审由 D3-2 明细（D3-det-rows）SUMIF 聚合派生。"
                "可从四表库干净取的仅 D3-adj-trial-balance-amount（2203 总额，TB↔账龄合计核对"
                "标量），由公式推送规则写入 TB('2203','期末余额')（「公式推送」页改写）。"
            ),
        },
    ],
    # D4：营业收入（收入类 occurrence）。诚实登记 D4-2 主营明细/D4-3 其他明细 ←
    # 序时账 6001/6051 归集（Tier B），并声明 D4-1 审定表明细行（按产品/项目）**不做
    # 四表库 seed**（宁缺勿造 R3.4）。审定表由 D4-2/D4-3 SUMIF 派生。
    "D4": [
        {
            "sheet_name": "D4-2",
            "anchor": "D4-2-rows",
            "description": (
                "主营业务收入明细表 各产品各月收入 ← **序时账 6001 贷方按产品×月归集**"
                "（d4_ledger_monthly_by_product resolver，「从序时账取数」）"
                "（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
        {
            "sheet_name": "D4-1",
            "anchor": "D4-1-rows",
            "description": (
                "审定表主营/其他收入明细行（按产品/项目）未审数**不从四表库填**：TB 6001/6051"
                "只有科目总额、无产品/项目维度（宁缺勿造 R3.4）→ 明细行由 D4-2/D4-3 明细"
                "SUMIF 聚合派生。可从四表库干净取的仅 D4-1-adj-tb-6001/D4-1-adj-tb-6051"
                "（6001 主营/6051 其他审定发生额，TB↔审定小计核对标量），由公式推送规则写入"
                "TB('6001','审定数')/TB('6051','审定数')。"
                "锚点键 = 前端新模型 rowsItemId(D4_ADJ_ROWS_SPEC)=`D4-1-rows`（initRows 首读，"
                "per-field `D4-1-{rowId}-{field}`）；旧整行 JSON 键 `D4-1-adj-rows` 仅前端 "
                "migrateLegacyD4Rows 迁移读兼容，不再作后端主键（Task 8 对齐）。"
            ),
        },
    ],
    # D5：应收款项融资（余额类）。诚实登记 D5-2 明细 ← tb_aux_balance 1124 归集 + 序时账
    # 期后兑现，并声明 D5-1 审定表两分类行（应收票据/应收账款）**不做四表库 seed**
    # （宁缺勿造 R3.4）。审定表由 D5-2 按类别 SUMIF 派生。
    "D5": [
        {
            "sheet_name": "D5-2",
            "anchor": "D5-2-rows",
            "description": (
                "明细表 期初/期末未审/期后兑现 ← tb_aux_balance 1124 按**类别维度**归集"
                "（应收票据/应收账款）+ 序时账期后兑现"
                "（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
        {
            "sheet_name": "D5-1",
            "anchor": "D5-1-adj-(notes-receivable|accounts-receivable)-*",
            "description": (
                "审定表两分类行（应收票据/应收账款）未审数**不从四表库填**：TB 1124 只有科目"
                "总额、无「应收票据/应收账款」类别拆分（宁缺勿造 R3.4）→ 分类未审由 D5-2 明细"
                "（D5-2-rows）按类别 SUMIF 聚合派生（useD5Adjudication categoryAggregation）。"
                "OCI 公允价值变动减项来自 D5-4 公允价值测算，非四表库。"
            ),
        },
        {
            "sheet_name": "D5-1",
            "anchor": "D5-1-tb-amount（🔴 已移除，不再有 Tier A 预设）",
            "description": (
                "🔴 2026-08-01 诚实化（Requirement 4）：原预设 TB('1124','期末余额') 已移除。"
                "「应收款项融资」是报表项目（以公允价值计量且其变动计入其他综合收益的应收票据/"
                "应收账款），准则无对应一级科目；标准科目表实证 1124 不存在；活体 trial_balance/"
                "tb_balance 的 1124% 均 0 行 → 该预设求值恒为 0，保留比没有更糟（审计师以为"
                "取过数）。D5-1「试算平衡表数」核对行改手工录入 + D5-2 明细聚合核对。"
                "注：report_config 报表行 BS-007 应收款项融资四准则也都写 TB('1124')，"
                "同为平台级报表配置缺陷（该报表行同样恒为 0），只报告不改。"
            ),
        },
    ],
    # D7：合同负债（余额类，双区块同 D3）。诚实登记 D7-2 明细 ← tb_aux_balance 2205 归集，
    # 并声明 D7-1 审定表双区块分类行（性质/账龄）**不做四表库 seed**（宁缺勿造 R3.4）。
    "D7": [
        {
            "sheet_name": "D7-2",
            "anchor": "D7-2-rows",
            "description": (
                "明细表 期初/期末未审等 ← tb_aux_balance 2205 按**客户/合同维度**归集"
                "（一键取数，Tier B 复杂归集，非单条公式）"
            ),
        },
        {
            "sheet_name": "D7-1",
            "anchor": "D7-1-adj-(nature|aging)-*",
            "description": (
                "审定表双区块分类行（一、按性质：预收货款/开发项目预收款/预收工程款/其他；"
                "二、按账龄段）未审数**不从四表库填**：TB 2205 只有科目总额、无「性质/账龄」"
                "组合维度（宁缺勿造 R3.4）→ 分类未审由 D7-2 明细（D7-2-rows）SUMIF 聚合派生"
                "（useD7Adjudication natAgg/agingByKey）。可从四表库干净取的仅"
                " D7-1-adj-aging-trial-balance-currentAudited（2205 总额，试算平衡表数核对标量），"
                "由公式推送规则写入 TB('2205','期末余额')（「公式推送」页改写）。"
            ),
        },
    ],
    "H5": [{"sheet_name": "H5-1", "anchor": "H5-1-cost-rows/depletion-rows", "description": "审定表原值/折耗 ← tb_balance 1631/1632 子科目余额（_fetch_tb_data 黑盒取数）"}],
    "H6": [{"sheet_name": "H6-1", "anchor": "H6-1-rows", "description": "审定表期初/期末 ← tb_balance 1606 子科目余额（过渡科目期末应为0）"}],
    "H7": [{"sheet_name": "H7-1", "anchor": "H7-1-cost-rows", "description": "审定表原值/折旧 ← trial_balance 1621（_fetch_tb_data，行业守卫agriculture/forestry/livestock/fishery）"}],
    "H8": [{"sheet_name": "H8-2", "anchor": "H8-2-rows", "description": "明细表合同级原值 ← tb_balance 1901 叶子子科目（_build_h8_detail_prefill）"}],
    "H9": [{"sheet_name": "H9-1", "anchor": "H9-1-rows", "description": "审定表租赁负债/未确认融资费用 ← tb_balance 2205+子科目（负债贷方/备抵借方）"}],
    "H10": [{"sheet_name": "H10-1", "anchor": "H10-1-adjudicated-amount", "description": "审定表资产处置损益 ← tb_balance 6115 借贷发生额（损益类）"}],
    "I1": [{"sheet_name": "I1-1", "anchor": "I1-adj-cost/amort/impair-rows", "description": "审定表原值/累计摊销/减值三区块 ← tb_balance 本项目报表取数口径的科目（标准码 1701/1702/1703，经科目映射反解到客户科目）子科目余额"}],
    "I2": [{"sheet_name": "I2-1", "anchor": "I2-1-rows", "description": "审定表开发支出 ← tb_balance 本项目报表取数口径的开发支出科目（标准码 1704）子科目余额（资产类）"}],
    "I3": [{"sheet_name": "I3-1", "anchor": "I3-adj-rows", "description": "审定表商誉 ← tb_balance 本项目报表取数口径的商誉科目（标准码 1711；不摊销仅减值）"}],
    "I4": [{"sheet_name": "I4-1", "anchor": "I4-adj-rows", "description": "审定表长期待摊费用 ← tb_balance 本项目报表取数口径的科目（标准码 1801）子科目余额"}],
    "I5": [{"sheet_name": "I5-1", "anchor": "I5-adj-rows", "description": "审定表其他非流动资产 ← tb_balance 本项目报表取数口径的科目子科目余额（无标准科目；取不到时不预填）"}],
    "I6": [{"sheet_name": "I6-1", "anchor": "I6-1-rows", "description": "审定表研发费用 ← tb_balance 本项目报表取数口径的研发费用科目（标准码 6604）发生额（损益类借方）"}],
}


def tier_b_provenance(wp_code: str) -> list[dict]:
    """返回某 wp_code 的 Tier B 只读溯源描述条目（描述四表库 prefill 填什么）.

    只登记确实由 Tier B 四表库预填/归集填充的锚点；未接入的循环返回 `[]`（诚实，
    不臆造 / R7.4）。每条 `editable=False`、`source="prefill"`、`tier="B"`，`value=None`
    （面板不在此重算，seed 值由 render-config 的 `adjudication_prefill` 提供 / R5.6）。
    """
    if not wp_code:
        return []
    entries = _TIER_B_PROVENANCE.get(wp_code, [])
    return [
        {
            "wp_code": wp_code,
            "sheet_name": e.get("sheet_name", ""),
            "anchor": e.get("anchor", ""),
            "description": e.get("description", ""),
            "source": "prefill",
            "editable": False,
            "tier": "B",
            # P1-4：Tier B 是四表库**未审/明细维度**预填来源（tb_balance 期初/期末余额
            # 或 tb_aux_balance/序时账归集），与 Tier A 的 trial_balance 审定核对标量口径不同。
            "semantic": "四表库未审/明细来源（tb_balance/tb_aux_balance/序时账，非审定数）",
            "value": None,
        }
        for e in entries
    ]
