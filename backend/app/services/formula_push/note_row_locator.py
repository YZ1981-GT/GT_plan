"""附注表行定位（自 note_writer 拆出，行数门 800）：别名表加载、按标签找行、找合计行。

宿主 ``note_writer`` 末尾 re-export 这些名字，旧 ``from …note_writer import …`` 引用路径不变。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

# ─── 附注行标签别名映射（spec: formula-management-deep-optimization · R1） ────
_ALIAS_PATH = Path(__file__).resolve().parents[3] / "data" / "formula_push_note_row_aliases.json"
_ALIAS_CACHE: dict[str, list[str]] | None = None
_ALIAS_MTIME: float = 0.0
_REVERSE_CACHE: dict[str, str] | None = None
_REVERSE_MTIME: float = 0.0


def _load_aliases() -> dict[str, list[str]]:
    """加载别名表（mtime 变化热重载，进程内缓存）。"""
    global _ALIAS_CACHE, _ALIAS_MTIME
    try:
        mtime = _ALIAS_PATH.stat().st_mtime
    except OSError:
        return {}
    if _ALIAS_CACHE is not None and mtime == _ALIAS_MTIME:
        return _ALIAS_CACHE
    try:
        raw = json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))
        _ALIAS_CACHE = raw.get("aliases") or {}
        _ALIAS_MTIME = mtime
    except (OSError, json.JSONDecodeError, TypeError):
        _ALIAS_CACHE = {}
    return _ALIAS_CACHE


def _build_reverse_aliases() -> dict[str, str]:
    """反向映射：别名 → 标准名。带模块级缓存，与 _ALIAS_MTIME 联动。"""
    global _REVERSE_CACHE, _REVERSE_MTIME
    aliases = _load_aliases()
    # mtime 未变则复用缓存
    if _REVERSE_CACHE is not None and _REVERSE_MTIME == _ALIAS_MTIME:
        return _REVERSE_CACHE
    reverse: dict[str, str] = {}
    for canonical, names in aliases.items():
        for name in names:
            reverse[name] = canonical
        reverse[canonical] = canonical
    _REVERSE_CACHE = reverse
    _REVERSE_MTIME = _ALIAS_MTIME
    return reverse


def row_label(row: Any) -> str:
    return str(row.get("label") or "").strip() if isinstance(row, dict) else ""


#: ③ 包含匹配里的调整 / 构成行：「减：长期股权投资减值准备」「其中：…」是另一个项目，去掉前缀后与取数标签相同才算它
_ADJUSTMENT_PREFIXES = ("减：", "减:", "加：", "加:", "其中：", "其中:")
#: 一边 = 另一边 + 这些后缀之一，算同一项目（其他应收款 → 其他应收款项、租赁负债 → 租赁负债净额）
_SAME_ITEM_SUFFIXES = ("项", "项目", "净额")
#: 一边 = 另一边 + 以这些字符开头的限定说明，算同一项目（应收账款——按账龄、固定资产_1601、交易性金融资产（注1））
_QUALIFIER_STARTS = "_（(-—－：:"


def _is_qualified(base: str, longer: str) -> bool:
    if longer == base or not longer.startswith(base):
        return False
    rest = longer[len(base):]
    return rest in _SAME_ITEM_SUFFIXES or rest[0] in _QUALIFIER_STARTS


def _contains_match(label: str, rl: str) -> bool:
    """③ 包含匹配是否认这一行：只认「同一项目的另一种写法」。

    原规则只要两边互相包含：2026-10-17 真库 dry-run 实测 长期股权投资 → 「减：长期股权投资减值准备」、长期借款 →
    「减：一年内到期的长期借款」、其他非流动金融资产 → 「其他」唯一命中照写；资本公积能落到兜底合计行，只因
    「其他资本公积」「其中：国有独享资本公积」同时命中、碰巧放弃（spec disclosure-note-template-word-realignment Task 26）。
    """
    for prefix in _ADJUSTMENT_PREFIXES:
        if rl.startswith(prefix):
            return rl[len(prefix):].strip() == label
    return _is_qualified(label, rl) or _is_qualified(rl, label)


def find_row(rows: Sequence[Any], labels: Sequence[str]) -> int | None:
    """按标签找行：①精确匹配 → ②去常见后缀 → ③包含匹配（唯一命中，见 ``_contains_match``）。

    spec: formula-push-note-skip-reduction · 需求 2.2
    spec: formula-push-note-row-matching · 需求 2.1–2.4
    """
    wanted = [str(label).strip() for label in labels if str(label or "").strip()]
    # ① 精确匹配
    for label in wanted:
        for index, row in enumerate(rows):
            if row_label(row) == label and not (isinstance(row, dict) and row.get("is_total")):
                return index
    # ② 去"小计"后缀再匹配（D1 noteType 带"小计"而附注行不带）
    _STRIP_SUFFIXES = ("小计",)
    for label in wanted:
        for suffix in _STRIP_SUFFIXES:
            if label.endswith(suffix):
                stripped = label[:-len(suffix)]
                if stripped:
                    for index, row in enumerate(rows):
                        if row_label(row) == stripped and not (isinstance(row, dict) and row.get("is_total")):
                            return index
    # ③ 包含匹配：label-in-row 或 row-in-label（spec: formula-push-note-row-matching · 需求 2.1）
    for label in wanted:
        if not label:
            continue
        candidates: list[int] = []
        for index, row in enumerate(rows):
            if isinstance(row, dict) and row.get("is_total"):
                continue  # AC 2.4: 合计行不参与模糊匹配
            rl = row_label(row)
            if not rl:
                continue
            if _contains_match(label, rl):
                candidates.append(index)
        if len(candidates) == 1:
            return candidates[0]  # AC 2.3: 唯一命中
        # len==0 or len>1: fall through

    # ④ 别名表映射（spec: formula-management-deep-optimization · R1.2）
    # 别名表加载函数留在宿主 note_writer（测试 monkeypatch 其模块属性），此处运行时延迟导入避免 import 环。
    from app.services.formula_push.note_writer import _build_reverse_aliases, _load_aliases

    reverse = _build_reverse_aliases()
    aliases = _load_aliases()
    for label in wanted:
        if not label:
            continue
        canonical = reverse.get(label)
        if canonical is None:
            continue
        name_set = {canonical} | set(aliases.get(canonical, []))
        name_set.discard(label)
        for alias in sorted(name_set):
            for index, row in enumerate(rows):
                if isinstance(row, dict) and row.get("is_total"):
                    continue
                if row_label(row) == alias:
                    return index

    # ⑤ 去科目码后缀：「固定资产_1601」→「固定资产」再走精确+包含匹配
    #    底稿多科目 binding 的 note_label 格式为 「科目名_科目码」，附注行标签是纯中文名。
    for label in wanted:
        if "_" not in label:
            continue
        stem = label.rsplit("_", 1)[0].strip()
        if not stem:
            continue
        # 精确匹配去码后的中文名
        for index, row in enumerate(rows):
            if row_label(row) == stem and not (isinstance(row, dict) and row.get("is_total")):
                return index
        # 包含匹配去码后的中文名（唯一命中）
        candidates_stem: list[int] = []
        for index, row in enumerate(rows):
            if isinstance(row, dict) and row.get("is_total"):
                continue
            rl = row_label(row)
            if rl and _contains_match(stem, rl):
                candidates_stem.append(index)
        if len(candidates_stem) == 1:
            return candidates_stem[0]

    return None


def total_row_candidates(rows: Sequence[Any]) -> list[int]:
    """表里全部汇总行（``is_total`` 或 ``row_type=total``）的下标，按出现顺序。"""
    return [
        index for index, row in enumerate(rows)
        if isinstance(row, dict) and (row.get("is_total") or row.get("row_type") == "total")
    ]


def find_total_row(rows: Sequence[Any]) -> int | None:
    """找整表最终合计，优先级：明确 ``row_type=total`` / 标签「合计、总计」> 其他 is_total。

    一张表可同时有分段「小计」和末尾「合计」。合计按上方各行重算时要的是最终合计；倒序优先最终合计，只有小计时
    仍返回最后一个可用汇总行。🔴 「取数行对不上任何明细行、把科目余额兜底写进合计」不能用它挑行：有多个汇总行时
    科目余额是哪一段（原值合计还是账面价值合计、小计还是减去减值后的合计）由科目决定，引擎不知道，见
    ``engine._push_note`` 的兜底分支（只在恰好一个汇总行时兜底）。
    """
    candidates = total_row_candidates(rows)
    for index in reversed(candidates):
        row = rows[index]
        label = row_label(row).replace(" ", "")
        if row.get("row_type") == "total" or label in {"合计", "总计"}:
            return index
    return candidates[-1] if candidates else None

# ─── 别名表加载留在宿主 note_writer（测试 monkeypatch 宿主模块属性） ────
