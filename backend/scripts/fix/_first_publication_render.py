"""`fix_projection_first_publication.py` 的文本报告渲染（伴生模块）。

从宿主原样搬出（宿主行数门：whitelist 968 +5%）；词表与解除方仍由宿主传入，本模块不留第二份。
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence


def render_settlements(
    results: Sequence[Any],
    *,
    mode: str,
    vocabulary: Sequence[str],
    unblock_owner: Mapping[str, str],
) -> str:
    lines: list[str] = [f"=== fix_projection_first_publication --{mode} ==="]
    buckets: dict[str, int] = {}
    for item in results:
        buckets[item.state] = buckets.get(item.state, 0) + 1
        lines.append("")
        lines.append(f"  {item.entry_id}")
        lines.append(
            f"    state={item.state}"
            + (f" error_code={item.error_code}" if item.error_code else "")
        )
        lines.append(
            f"    裁决码族={item.adjudicated_wp_codes} 选中={item.wp_code or '—'} "
            f"wp_id={item.wp_id[:8] if item.wp_id else '—'} store={item.store_bytes}B"
        )
        if item.stages:
            done = [k for k, v in item.stages.items() if v]
            stalled = [k for k, v in item.stages.items() if not v]
            lines.append(f"    stages 已执行 {len(done)}/{len(item.stages)}")
            if stalled:
                lines.append(f"      止步于 {stalled[0]}（未执行 {stalled}）")
        if item.projection_facts:
            lines.append(f"    projection {item.projection_facts}")
        if item.published:
            for k, v in item.published.items():
                shown = v if len(v) <= 40 else v[:12] + "…"
                lines.append(f"      {k} = {shown}")
        if item.diagnosis:
            lines.append(f"    {item.diagnosis}")
    lines.append("")
    lines.append(f"  结算分布: {dict(sorted(buckets.items()))}")
    unknown = sorted(set(buckets) - set(vocabulary))
    if unknown:
        lines.append(f"  🔴 出现封闭词表外的结算: {unknown}")
    if "blocked_unregistered_failure_shape" in buckets:
        lines.append(
            "  🔴 有 entry 的失败形态未登记进 `_ERROR_CODE_TO_STATE` —— "
            "词表必须扩，不得让它继续落在兜底格里"
        )
    owners = {
        state: unblock_owner[state]
        for state in sorted(buckets)
        if state in unblock_owner
    }
    if owners:
        lines.append("  解除方：")
        for state, owner in owners.items():
            lines.append(f"    {state} → {owner}")
    return "\n".join(lines)
