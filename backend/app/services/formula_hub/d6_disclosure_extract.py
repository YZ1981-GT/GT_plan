"""D6 披露表「按组合明细」（上市 五、10）期末段推送取数（spec d6-disclosure-groups-push）。

来源 ``D6-8-groups``（每组合每账龄段的审定余额 / 应计提 / 损失率）→ 披露键 ``D6-note-listed-section4-groups``。

一个键里既有**期末段**（推送拥有）又有**上年段**（手录，底稿里没有来源）。三态判定因此比较的是期末段投影，
写入时按 ``(组合名, 账龄段)`` 合并：保留上年列与 ``rowId``，现有而来源没有的行 / 组合不动。

存储口径：``lossRate`` 存**分数**（与 D6-8 同口径；页面载入时 ×100 显示为百分数）。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from app.services.formula_push.js_compat import js_json_number, parse_num

GROUPS_KEY = "D6-8-groups"
DISC_KEY = "D6-note-listed-section4-groups"
_END_FIELDS = ("balance", "provision", "lossRate")


def _loads(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, Mapping):  # {remark: ...} 形态（responses）
        raw = raw.get("remark")
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [g for g in data if isinstance(g, dict)] if isinstance(data, list) else []


def _name(group: Mapping[str, Any], index: int) -> str:
    """组合名：与前端同步载荷同口径（空名按序号兜底）。"""
    return str(group.get("groupName") or "").strip() or f"组合{index + 1}"


def _num(value: Any, digits: int = 2) -> float:
    return round(float(parse_num(value)), digits)


def build_groups_end(entries: Mapping[str, Any]) -> tuple[list[dict[str, Any]] | None, str | None]:
    """D6-8 账龄组合 → 期末段投影行；没有可推的数返回 ``(None, 原因)``。"""
    out: list[dict[str, Any]] = []
    for index, group in enumerate(_loads(entries.get(GROUPS_KEY))):
        rows = []
        for r in group.get("rows") or []:
            if not isinstance(r, dict) or r.get("archived"):
                continue
            label = str(r.get("agingBand") or r.get("aging") or "").strip()
            if not label:
                continue
            rows.append({"label": label, "balance": _num(r.get("auditedBalance")),
                         "provision": _num(r.get("expectedProvision")), "lossRate": _num(r.get("lossRate"), 10)})
        # 整组都是 0 / 空 ⇒ 不出（账龄段齐全是页面「按账龄段生成」的事，来源没数不凭空造行）
        if rows and any(abs(r["balance"]) > 0.005 or abs(r["provision"]) > 0.005 or r["lossRate"] for r in rows):
            out.append({"groupName": _name(group, index), "rows": rows})
    if not out:
        return None, "D6-8 减值准备测算没有账龄组合数据"
    return out, None


def _norm(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _norm(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_norm(v) for v in value]
    if isinstance(value, float):
        return js_json_number(value)
    return value


def canonical(groups: list[dict[str, Any]]) -> str:
    """推送值规范串：数值同 ``JSON.stringify``、键排序。"""
    return json.dumps(_norm(groups), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _keys(groups: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(str(g.get("groupName") or "").strip(), str(r.get("label") or "").strip())
            for g in groups for r in g.get("rows") or []}


def project_current(raw: Any, pushed: list[dict[str, Any]]) -> str | None:
    """当前存储值在推送键集上的期末段投影（规范串）；与推送键没有交集 ⇒ ``None``（按空处理，可直接写）。

    只看推送键集：用户手工新增的组合 / 行、上年列都不参与比较，不会被误判成「改过期末段」。
    """
    wanted = _keys(pushed)
    out: list[dict[str, Any]] = []
    for g in _loads(raw):
        gname = str(g.get("groupName") or "").strip()
        rows = [{"label": str(r.get("label") or "").strip(), "balance": _num(r.get("balance")),
                 "provision": _num(r.get("provision")), "lossRate": _num(r.get("lossRate"), 10)}
                for r in g.get("rows") or [] if isinstance(r, dict)
                and (gname, str(r.get("label") or "").strip()) in wanted]
        if rows:
            out.append({"groupName": gname, "rows": rows})
    # 期末三列全是 0（「按账龄段生成」产生的空行、只录了上年段）= 期末段还没人填，按空处理直接写；
    # 否则首次推送会因「当前非空且不等」卡在待确认
    if not any(abs(r["balance"]) > 0.005 or abs(r["provision"]) > 0.005 or r["lossRate"]
               for g in out for r in g["rows"]):
        return None
    return canonical(out) if out else None


def disclosure_value(entries: Mapping[str, Any]) -> tuple[str | None, str | None]:
    groups, reason = build_groups_end(entries)
    return (canonical(groups), None) if groups is not None else (None, reason)


def _row_id(group: str, label: str) -> str:
    return "d6g-" + hashlib.sha1(f"{group}|{label}".encode()).hexdigest()[:10]


def merge_into(old_raw: Any, pushed: list[dict[str, Any]]) -> str:
    """把期末段按 (组合名, 账龄段) 合并进现有值：保留上年列与 rowId、不动来源里没有的行 / 组合。"""
    groups = _loads(old_raw)
    by_name = {str(g.get("groupName") or "").strip(): g for g in groups}
    for pg in pushed:
        name = str(pg["groupName"]).strip()
        target = by_name.get(name)
        if target is None:
            target = {"groupName": name, "rows": []}
            groups.append(target)
            by_name[name] = target
        rows = target.setdefault("rows", [])
        by_label = {str(r.get("label") or "").strip(): r for r in rows if isinstance(r, dict)}
        for pr in pg["rows"]:
            row = by_label.get(pr["label"])
            if row is None:
                row = {"rowId": _row_id(name, pr["label"]), "label": pr["label"],
                       "priorBalance": 0, "priorProvision": 0, "priorLossRate": 0}
                rows.append(row)
            for f in _END_FIELDS:
                row[f] = pr[f]
    return json.dumps(groups, ensure_ascii=False, separators=(",", ":"))


def same_after_merge(old_raw: Any, merged: str) -> bool:
    """合并结果与现有值语义相同（键序 / 数值写法不算改动）。"""
    try:
        return _norm(_loads(old_raw)) == _norm(json.loads(merged))
    except (TypeError, ValueError):
        return False


def groups_target(rule: Any, entries: Mapping[str, Any], template_type: str | None, addr: str):
    """``tier_a.workpaper_targets`` 的 D6 披露分支：只写上市模板；来源没数据时跳过（宁缺勿造）。"""
    from app.services.formula_push.bindings import TargetSkip, WorkpaperTarget

    if template_type != "listed":
        why = "项目未设置附注模板类型" if template_type not in ("soe", "listed") else "国企模板没有按组合明细表"
        return [], [TargetSkip(rule.rule_id, addr, f"{why}，不写上市版组合明细")]
    value, reason = disclosure_value(entries)
    if value is None:
        return [], [TargetSkip(rule.rule_id, addr, f"{reason}，披露表保持手工填写")]
    pushed = json.loads(value)
    _emit_sources(pushed)
    return [WorkpaperTarget(
        rule_id=rule.rule_id, policy=rule.policy, addr_id=addr, item_id=rule.target.item_id,
        formula_value=value, current_value=project_current(entries.get(rule.target.item_id), pushed),
    )], []


def _emit_sources(pushed: list[dict[str, Any]]) -> None:
    from app.services.formula_inputs import emit

    emit("WP_TABLE", f"{GROUPS_KEY} · D6-8 账龄组合", len(pushed), f"wp_table:{GROUPS_KEY}")
