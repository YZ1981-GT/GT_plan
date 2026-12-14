"""底稿公式管理只读 surfaced 条目：ACNR sheet 归属 + I1～I6 当前页预设投影。

公式管理左树的底稿页节点取 ACNR ``sheet_code``，前端按 ``sheet_codes`` 与它逐项精确比对
（``sheetIdentityMatch.sheetCodeEquals``）。两件事因此必须经 ACNR 判定 sheet 身份：

- 静态公式目录（``wp_surfaced_formulas``）里的编码可能只是 ACNR 别名：I1 审定表在 ACNR 的
  编码是 ``I1``、``I1-1`` 只是别名（D5 同型）。只发别名时选中该页永远看不到这些条目 ⇒
  :func:`with_acnr_sheet_code` 补上 ACNR 编码（只追加、不替换）。
- I1～I6 专属组件的业务数据在 ``checklist_responses``，公式预设只能作只读说明呈现：
  :func:`i_cycle_preset_rows` 把 ``prefill_formula_mapping`` 当前页预设投影成 surfaced 行，
  sheet 名只经 ``exact_identity.sheet_of`` 判定，判不出（目录缺页 / 多义）就跳过并告警，
  不按名称猜编码（fail-closed）。

I 类自定义公式保存：页面不读 ``parsed_data``，没有 checklist 锚点前只保存定义和预览
（:func:`is_i_cycle_wp` / :func:`i_cycle_save_receipt`），不报「已写入当前页」。

spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/ 任务 12 / 13 / 15
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Mapping

from app.services.acnr import exact_identity

logger = logging.getLogger(__name__)

I_CYCLE_BASES: frozenset[str] = frozenset({"I1", "I2", "I3", "I4", "I5", "I6"})

#: I 类底稿编码（整册 ``I1`` 或 sheet 级 ``I1-2``）；``I1A`` 程序表不算。
_I_CYCLE_WP_RE = re.compile(r"^I[1-6](?:-|$)")

PRESET_SOURCE = "公式预设(prefill_formula_mapping)"
DEFINITION_ONLY_STATE = "definition_only"
DEFINITION_ONLY_MESSAGE = (
    "公式定义和预览已保存；当前 I 类页面由四表带入/披露刷新写入，本公式未直接写入当前页。"
)

UnsupportedDetail = Callable[[str | None], tuple[list[str], list[dict]]]


def resolve_acnr_sheet_code(base: str, sheet_text: str | None, *, index=None) -> str | None:
    """sheet 名 / 编码 / 别名 → ACNR ``sheet_code``（只经 ``exact_identity``）；判不出返回 ``None``。"""
    text = str(sheet_text or "").strip()
    if not text:
        return None
    try:
        match = exact_identity.sheet_of(base, text, index=index)
    except Exception as exc:  # noqa: BLE001 — 目录不可用时按「判不出」处理，不阻断公式列表
        logger.warning("ACNR 目录不可用，surfaced sheet 归属按原样: wp=%s sheet=%r: %s", base, text, exc)
        return None
    if not match.ok or match.entry is None:
        return None
    return str(match.entry.get("sheet_code") or "") or None


def with_acnr_sheet_code(base: str, sheet_code: str, *, index=None) -> list[str]:
    """静态目录行的 ``sheet_codes``：原编码，若它在 ACNR 是别名则追加 ACNR 编码。"""
    codes = [sheet_code]
    acnr_code = resolve_acnr_sheet_code(base, sheet_code, index=index)
    if acnr_code and acnr_code != sheet_code:
        codes.append(acnr_code)
    return codes


def i_cycle_preset_rows(base: str, unsupported_detail: UnsupportedDetail, *, index=None) -> list[dict]:
    """I1～I6 当前页公式预设 → 只读 surfaced 行（``unsupported_detail`` 是保存门同一个函数门）。"""
    from app.services.formula_management.preset_library import find_presets_for_page

    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for preset in find_presets_for_page(f"workpaper:{base}"):
        sheet_code = resolve_acnr_sheet_code(base, preset.sheet_name, index=index)
        key = (sheet_code or "", preset.target_cell)
        if sheet_code is None or key in seen:
            logger.warning(
                "I 类预设无法唯一定位 ACNR sheet，跳过 surfaced: wp=%s sheet=%r cell=%s",
                base, preset.sheet_name, preset.target_cell,
            )
            continue
        seen.add(key)
        unsupported, issues = unsupported_detail(preset.expression)
        rows.append({
            "id": f"{base}-preset-{sheet_code}-{preset.target_cell}",
            "readonly": True,
            "kind": "surfaced",
            "sheet_codes": [sheet_code],
            "sheet_name": preset.sheet_name or "",
            "target_cell": preset.target_cell,
            "row_code": preset.target_cell,
            "row_name": preset.description or preset.target_cell,
            "formula": preset.expression,
            "formula_category": preset.formula_type,
            "formula_description": preset.description,
            "formula_source": PRESET_SOURCE,
            "execution_state": "unsupported" if unsupported else "supported",
            "unsupported_functions": unsupported,
            "execution_issues": issues,
        })
    return rows


def own_nodes_block(wp_code: str | None, sheet_name: object, surfaced: Iterable[Mapping] | None) -> dict:
    """``GET /formulas`` 的独立节点声明（``SubjectSpec.own_node_sheets``，如 D2「截止测试」）。

    这些表不在 ACNR 目录里，左树本来没有它们的节点；前端只按这里的声明在宿主底稿下加节点。
    只声明本次 surfaced 里确有条目的表，顺序按登记顺序。``sheet_name`` 是调用页页签名，经科目
    页签解析（``sheet_resolver``）落到某个独立节点时回 ``own_node_current``，供打开时定位。
    科目未登记独立节点 / 没有对应条目 ⇒ ``{}``（响应不加键，其余科目原样）。
    """
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    spec = SUBJECTS.get(re.sub(r"-\d+[A-Z]?$", "", wp_code or ""))
    if spec is None or not spec.own_node_sheets:
        return {}
    present = {c for e in surfaced or () for c in (e.get("sheet_codes") or ())}
    nodes = [{"sheet_code": s, "label": s} for s in spec.own_node_sheets if s in present]
    if not nodes:
        return {}
    out: dict = {"own_nodes": nodes}
    # 路由函数被直接调用（测试）时默认值是 Query 对象，不是 str
    name = sheet_name.strip() if isinstance(sheet_name, str) else ""
    if name:
        try:
            code = resolve(spec.sheet_resolver)(name)
        except Exception as exc:  # noqa: BLE001 — 解析失败只是不定位，不阻断公式列表
            logger.warning("%s 页签解析失败，不定位独立节点 sheet=%r: %s", spec.code, name, exc)
            code = None
        if any(n["sheet_code"] == code for n in nodes):
            out["own_node_current"] = code
    return out


def is_i_cycle_wp(wp_code: str | None) -> bool:
    """I1～I6 底稿（含 sheet 级编码）；页面读 ``checklist_responses``，公式保存只存定义。"""
    return bool(wp_code and _I_CYCLE_WP_RE.match(wp_code))


def i_cycle_save_receipt(wp_code: str | None) -> dict[str, str]:
    """I 类自定义公式保存回执的补充字段；非 I 类返回空 dict。"""
    if not is_i_cycle_wp(wp_code):
        return {}
    return {"writeback_state": DEFINITION_ONLY_STATE, "writeback_message": DEFINITION_ONLY_MESSAGE}


__all__ = [
    "DEFINITION_ONLY_MESSAGE",
    "DEFINITION_ONLY_STATE",
    "I_CYCLE_BASES",
    "PRESET_SOURCE",
    "i_cycle_preset_rows",
    "i_cycle_save_receipt",
    "is_i_cycle_wp",
    "own_nodes_block",
    "resolve_acnr_sheet_code",
    "with_acnr_sheet_code",
]
