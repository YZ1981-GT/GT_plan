"""I 类取数段认领（纯函数）：报表公式码 / 项目报表行映射码 → I1～I6 的取数段。

段声明（:class:`~.i_cycle_accounts.ISegmentSpec`）与解析主流程在 :mod:`.i_cycle_accounts`；
本模块只放两种来源共用的认领规则，以及项目映射相关的信封与诊断。

- :func:`claim_segments`：按科目名称把标准码分到段（名称取不到的码不认领，绝不按码序猜段）。
- :func:`claim_codes`：报表公式码与映射码共用的认领入口——没有标准科目的段（I5）不看名称。
- :func:`claim_project_mapping_codes`：报表公式为空的行（I5）才用项目报表行映射取数。映射码
  先按名称认领，再校验加减方向——原值 / 费用段只收 ``add``，备抵段（累计摊销 / 减值准备）只收
  ``subtract``；名称或方向与段不符的码不入账、给诊断。段没有标准科目（I5 ``fallback=()``）时
  不看名称：命中本循环报表行的码都归该段（项目可映射 1922 等任意码）。
- :func:`mapping_formula_divergence`：报表公式在用时，本项目已确认映射与公式科目不一致 ⇒
  只诊断不改取数（底稿与报表同一口径；映射正确时应改本项目报表公式）。
- :func:`mapping_report_lines`：已采用的映射码所在报表行（溯源面板显示）。

spec: .kiro/specs/i-cycle-runtime-wiring-and-disclosure-closure/ 任务 3 / 4 / 5 / 6
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 类型注解专用；运行期不反向依赖 i_cycle_accounts（它导入本模块）
    from .i_cycle_accounts import ISegmentSpec
    from .i_cycle_project_mapping import ProjectReportAccount


def _norm(s) -> str:
    return str(s or "").strip()


def claim_segments(
    codes,
    name_lookup: dict[str, str],
    segments: tuple[ISegmentSpec, ...],
) -> tuple[dict[str, list[str]], list[str]]:
    """把报表公式解析出的标准码分配到各段。纯函数。

    按 :attr:`ISegmentSpec.claim_priority` 升序，每个码归入首个「命中 ``name_keywords``
    且不命中 ``exclude_keywords``」的段。名称取不到的码**不认领**（进 ``unclaimed``），
    绝不按码序猜段。

    Returns:
        ``(claimed, unclaimed)``：``claimed`` 是 ``{段键: [标准码, ...]}``（保持入参顺序），
        ``unclaimed`` 是没被任何段认领的码。两者并集 == 去重后的 ``codes``。
    """
    ordered = sorted(segments or (), key=lambda s: s.claim_priority)
    claimed: dict[str, list[str]] = {s.segment: [] for s in (segments or ())}
    unclaimed: list[str] = []
    seen: set[str] = set()
    for raw in codes or []:
        code = _norm(raw)
        if not code or code in seen:
            continue
        seen.add(code)
        name = name_lookup.get(code)
        if not name:
            unclaimed.append(code)
            continue
        hit = None
        for spec in ordered:
            if spec.exclude_keywords and any(k in name for k in spec.exclude_keywords):
                continue
            if spec.name_keywords and any(k in name for k in spec.name_keywords):
                hit = spec.segment
                break
        if hit is None:
            unclaimed.append(code)
        else:
            claimed[hit].append(code)
    return claimed, unclaimed


def claim_codes(
    codes,
    name_lookup: dict[str, str],
    segments: tuple[ISegmentSpec, ...],
    *,
    accept_unnamed: bool = False,
) -> tuple[dict[str, list[str]], list[str]]:
    """按段认领。段没有标准科目（I5 ``fallback=()``）时不看名称是否叫「其他非流动资产」，命中本行的码都归该段
    （医疗器械本项目公式 ``TB('1922')`` = 特准储备物资，报表照此取数）；其余按 :func:`claim_segments` 认名称。

    ``accept_unnamed``：无标准科目的段是否连名称取不到的码也收。项目已确认的映射收；报表公式不收 ——
    公式引用了科目表里根本没有的码（旧全局 ``TB('1911')``）就是「本项目无此科目」，不能当成有科目、余额为 0。
    """
    if len(segments or ()) == 1 and not segments[0].fallback:
        segment = segments[0].segment
        claimed: dict[str, list[str]] = {segment: []}
        unclaimed: list[str] = []
        for code in dict.fromkeys(_norm(c) for c in codes or ()):
            if code:
                (claimed[segment] if accept_unnamed or name_lookup.get(code) else unclaimed).append(code)
        return claimed, unclaimed
    return claim_segments(codes, name_lookup, segments)


def _sign_text(sign: int) -> str:
    return "subtract" if sign < 0 else "add"


def claim_project_mapping_codes(
    wp_code: str,
    rows: list[ProjectReportAccount],
    name_lookup: dict[str, str],
    specs: tuple[ISegmentSpec, ...],
) -> tuple[dict[str, list[str]], list[dict], dict[str, int]]:
    """把项目报表行映射的标准码分配到 I 类段，并校验名称与加减方向。

    Returns:
        ``(claimed, diagnostics, accepted_signs)``：``accepted_signs`` 只含真正入账的码。
    """
    codes = list(dict.fromkeys(row.standard_code for row in rows))
    signs = {row.standard_code: row.sign for row in rows}
    # 段没有标准科目（I5）：项目已确认的映射就是唯一定义，命中本循环报表行的码都归这一段
    claimed, unclaimed = claim_codes(codes, name_lookup, specs, accept_unnamed=True)

    diagnostics: list[dict] = []
    accepted_signs: dict[str, int] = {}
    for spec in specs:
        expected_sign = -1 if spec.absolute else 1
        kept: list[str] = []
        for code in claimed.get(spec.segment, []):
            actual_sign = signs.get(code, 1)
            if actual_sign != expected_sign:
                diagnostics.append({
                    "kind": "project_mapping_sign_mismatch",
                    "wp_code": wp_code,
                    "code": code,
                    "chart_name": name_lookup.get(code, ""),
                    "mapping_sign": _sign_text(actual_sign),
                    "expected_segment": spec.segment,
                })
                continue
            kept.append(code)
            accepted_signs[code] = actual_sign
        claimed[spec.segment] = kept

    for code in unclaimed:
        diagnostics.append({
            "kind": "project_mapping_unclaimed",
            "wp_code": wp_code,
            "code": code,
            "chart_name": name_lookup.get(code, ""),
            "mapping_sign": _sign_text(signs.get(code, 1)),
        })
    return claimed, diagnostics, accepted_signs


def mapping_formula_divergence(
    wp_code: str,
    row_code: str,
    rows: list[ProjectReportAccount],
    formula_signed,
    name_lookup: dict[str, str],
) -> list[dict]:
    """报表公式在用时，本项目已确认报表行映射与公式科目（含方向）不一致 ⇒ 一条诊断；一致或无映射返回 ``[]``。"""
    if not rows:
        return []
    mapped = {(row.standard_code, row.sign) for row in rows}
    formula = {(_norm(code), int(sign)) for code, sign in formula_signed or () if _norm(code)}
    if mapped == formula:
        return []

    def _items(pairs) -> list[dict]:
        return [
            {"code": code, "chart_name": name_lookup.get(code, ""), "mapping_sign": _sign_text(sign)}
            for code, sign in sorted(pairs)
        ]

    return [{
        "kind": "project_mapping_differs_from_formula",
        "wp_code": wp_code,
        "row_code": row_code,
        "mapping_only": _items(mapped - formula),
        "formula_only": _items(formula - mapped),
        "lines": [dict(line) for line in mapping_report_lines(rows)],
    }]


def mapping_report_lines(
    rows: list[ProjectReportAccount],
    accepted_codes: set[str] | None = None,
) -> tuple[dict, ...]:
    """已采用映射码所在的报表行（按 ``(行码, 行名)`` 去重，保持入参顺序）。"""
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for row in rows:
        if accepted_codes is not None and row.standard_code not in accepted_codes:
            continue
        key = (row.report_line_code, row.report_line_name)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "report_line_code": row.report_line_code,
            "report_line_name": row.report_line_name,
            "report_type": row.report_type,
        })
    return tuple(out)


__all__ = [
    "claim_codes",
    "claim_project_mapping_codes",
    "claim_segments",
    "mapping_formula_divergence",
    "mapping_report_lines",
]
