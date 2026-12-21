"""C 类底稿 → disclosure_notes 模块单向同步服务

按 design §12.1 推荐选项 A：底稿是编辑入口，disclosure_notes 模块仅作展示+独立编辑（向后兼容）。
当用户在 C 类附注底稿 sheet 保存数据时，自动 push 到 disclosure_notes 表对应 section。

Validates: Requirements 3.11.5 §4.2（附注双源问题）+ design §12.1
Validates: Requirements US-3（C 类底稿 → 附注自动同步）
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Mapping
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project, User
from app.models.report_models import (
    ContentType,
    DisclosureNote,
    NoteStatus,
    SourceTemplate,
)
from app.services.conflict_resolution_service import (
    _check_manual_override_before_propagate,
)
from app.services.note_shared_table_segments import (
    SEG_KEY,
    find_segment,
    find_stamped_window,
    has_discontiguous_stamp,
    resolve_template_variant,
    stamp_baseline_rows,
    template_rows,
)
from app.services.note_dynamic_rows import prune_note_table_data as _prune_synced
from app.services.note_dynamic_segments import dynamic_baseline, insert_index, is_dynamic_segment_table
from app.services.note_sub_table_projector import (
    SUB_TABLE_ORDER_KEY,
    merge_sub_table_order,
    normalize_sub_table_data,
    sub_table_order,
)
from app.services.note_write_ownership import WriteGate, takeover_skip_result
from app.services.disclosure.note_section_lock_order import acquire_section_locks
from app.services.wp_disclosure_derived_tables import (
    rebuild_other_payables_summary,
)
from app.services.wp_disclosure_owner_ledger import (
    apply_table_owner_ledger as _apply_table_owner_ledger,
)
from app.services.wp_disclosure_sync_batch import run_sync_batch_from_workpaper
from app.services.standard_unification_service import (
    StandardUnificationService,
    derive_applicable_standards,
    detect_standard_conflict,
)

logger = logging.getLogger(__name__)


# ─── Conflict Error ──────────────────────────────────────────────────────────


class StandardMismatchError(ValueError):
    """``current_standard`` 与项目 ``entity_type`` 冲突（跨主体类型同步）。

    继承 ``ValueError``：即便某个调用方未显式捕获本类型，既有的
    ``except ValueError -> 422`` 兜底仍会拦住写入，不会退化成 500 或静默写错章节。

    Spec: applicable-standards-runtime-and-sync-guard R4.1
    """

    code = "STANDARD_MISMATCH"

    def __init__(self, conflict: dict[str, Any]):
        self.conflict = conflict
        self.project_standard = str(conflict.get("project_standard") or "")
        self.requested_standard = str(conflict.get("requested_standard") or "")
        self.allowed = list(conflict.get("allowed") or [])
        super().__init__(
            f"项目适用准则为 {self.project_standard}，"
            f"不能以 {self.requested_standard} 同步披露数据"
        )


class ConflictError(Exception):
    """附注侧有更新的手动编辑，与底稿同步冲突。"""

    def __init__(self, note_id: UUID, note_updated: datetime, last_sync_at: datetime | None = None):
        self.note_id = note_id
        self.note_updated = note_updated
        self.last_sync_at = last_sync_at
        super().__init__(
            f"Conflict: note {note_id} updated at {note_updated}, "
            f"last sync at {last_sync_at}"
        )

def _detect_manual_override(table_data: dict[str, Any] | None) -> bool:
    """读取 disclosure_note.table_data 中的 ``_manual_override`` 标记。

    约定字段位置（任一为 True 即视为 manual_override）：
      1. ``table_data['_manual_override']``           顶层标记
      2. ``table_data['sub_table_data']['_manual_override']``  子表标记

    无字段或不为 True 时返回 False（默认 allow，不影响既有写入路径）。
    """
    if not isinstance(table_data, dict):
        return False
    if table_data.get("_manual_override") is True:
        return True
    sub = table_data.get("sub_table_data")
    if isinstance(sub, dict) and sub.get("_manual_override") is True:
        return True
    return False


def _count_rows_synced(sub_table_data: dict[str, list[dict]] | None) -> int:
    """统计 sub_table_data 中所有子表行数总和（跳过 _ 元数据键）。"""
    if not sub_table_data:
        return 0
    total = 0
    for key, rows in sub_table_data.items():
        if str(key).startswith("_"):
            continue
        if isinstance(rows, list):
            total += len(rows)
    return total


def _extract_note_texts(
    sub_table_data: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """分离表格数据与叙述正文 ``_note_texts``。"""
    data = dict(sub_table_data or {})
    raw = data.pop("_note_texts", None)
    texts: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                texts.append(item)
    return data, texts


def _extract_removed_table_keys(
    sub_table_data: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    """分离表格数据与「待删除表名」元数据键 ``_removed_table_keys``。

    底稿改版重命名子表后，附注侧浅合并不会删除旧键 → 附注永久残留空表。
    底稿据此显式上报旧表名，由 ``sync_from_workpaper`` 删除（Requirement 8）。
    """
    data = dict(sub_table_data or {})
    raw = data.pop("_removed_table_keys", None)
    keys: list[str] = []
    if isinstance(raw, (list, tuple, set)):
        for item in raw:
            name = str(item).strip()
            # 元数据键不可删除（`_note_texts` 等由各自路径管理）
            if name and not name.startswith("_") and name not in keys:
                keys.append(name)
    return data, keys


def _drop_removed_tables(
    merged_sub: dict[str, Any],
    merged_cols: dict[str, Any],
    removed_keys: list[str],
    pushed_keys: set[str],
) -> list[str]:
    """从合并结果中删除 ``removed_keys``，跳过本次推送的表名（Property 7）。

    返回实际删除的表名（供审计日志/返回值）。原地修改传入的 dict（均为调用方新建的副本）。
    """
    dropped: list[str] = []
    for key in removed_keys:
        if key in pushed_keys:
            continue  # 本次刚推送 → 推送优先，绝不删
        removed_any = merged_sub.pop(key, None) is not None
        merged_cols.pop(key, None)
        if removed_any:
            dropped.append(key)
    return dropped


#: 行级合并的元数据键（随 ``sub_table_data`` 走，不改 request schema）
ROW_SCOPE_KEY = "_row_scope"


@dataclass(frozen=True)
class RowScope:
    """载荷声明的「本次只负责这张表的这一段」。

    ``owner_row_code`` 是模板段首行的 ``report_row_code``（如货币资金段 = ``BS-002``）。
    """

    table_name: str
    owner_row_code: str


def _extract_row_scope(
    sub_table_data: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, RowScope]]:
    """分离表格数据与行级合并声明 ``_row_scope``（对称 :func:`_extract_removed_table_keys`）。

    形态::

        {"_row_scope": {"外币货币性项目": {"owner_row_code": "BS-002"}}}

    非法形态（整体非 dict / 单条非 dict / 缺 ``owner_row_code`` / 表名以 ``_`` 开头）
    一律**丢弃该条声明 + warning** → 该表退回既有的表级覆盖语义（声明无效 ≠ 共享表，
    退回原语义是既有行为，不引入新风险）。

    spec: disclosure-note-row-level-merge Requirements 1.1 / 1.4
    """
    data = dict(sub_table_data or {})
    raw = data.pop(ROW_SCOPE_KEY, None)
    scopes: dict[str, RowScope] = {}
    if raw is None:
        return data, scopes
    if not isinstance(raw, dict):
        logger.warning(
            "wp_disclosure_sync: %s 形态非法（期望对象，实为 %s）→ 忽略",
            ROW_SCOPE_KEY, type(raw).__name__,
        )
        return data, scopes
    for table_name, spec in raw.items():
        name = str(table_name or "").strip()
        if not name or name.startswith("_"):
            logger.warning("wp_disclosure_sync: %s 表名非法 %r → 忽略", ROW_SCOPE_KEY, table_name)
            continue
        owner = ""
        if isinstance(spec, Mapping):
            owner = str(spec.get("owner_row_code") or "").strip()
        if not owner:
            logger.warning(
                "wp_disclosure_sync: %s['%s'] 缺 owner_row_code → 忽略（退回表级覆盖）",
                ROW_SCOPE_KEY, name,
            )
            continue
        scopes[name] = RowScope(table_name=name, owner_row_code=owner)
    return data, scopes


def _merge_rows_by_scope(
    existing_rows: list[Any] | None,
    incoming_rows: list[Any],
    *,
    scope: RowScope,
    variant: str | None,
    section_number: str,
) -> tuple[list[Any], str | None]:
    """段内整段替换、**段外原样保留**。

    Returns:
        ``(merged_rows, error)``。``error`` 非空表示段边界解析失败 → 调用方
        **跳过该表写入**（fail closed，Requirement 2.2），绝不回退整表覆盖
        —— 回退会静默清掉他循环已录的段。

    基线选择（Requirement 4）：
      - ``existing_rows`` 非空 → 用它（不回退模板，否则抹掉他人已录数据）
      - 为空 → 用模板骨架（``stamp_baseline_rows``），使他段在附注里仍有标签可见

    段窗口定位：
      - 基线里有 ``_seg == owner_row_code`` 的连续段 → 用它（Requirement 3.4）
      - 否则（首次 / 历史数据无戳）→ 用模板下标并按基线长度裁剪（Requirement 4.3）

    ``incoming_rows`` 为空 → 段恢复模板骨架（Requirement 3.6），**不是删段**。
    """
    owner = scope.owner_row_code
    baseline: list[Any] = [
        dict(r) if isinstance(r, Mapping) else r for r in (existing_rows or [])
    ]

    if not variant:
        return baseline, "variant_unresolved"
    tpl = template_rows(variant, section_number, scope.table_name)
    if tpl is None:
        return baseline, "template_table_not_found"
    tpl_seg = find_segment(tpl, owner)
    if tpl_seg is None:
        return baseline, "owner_row_code_not_in_template"

    dynamic = is_dynamic_segment_table(scope.table_name)  # 受限资产类：按实际内容出段（note_dynamic_segments）
    baseline_source = "existing"
    if not baseline:
        baseline = dynamic_baseline(tpl) if dynamic else stamp_baseline_rows(tpl)
        baseline_source = "template"

    stamped = find_stamped_window(baseline, owner)
    if stamped is not None:
        start, end = stamped
        window_source = "stamp"
        if has_discontiguous_stamp(baseline, owner):
            logger.warning(
                "wp_disclosure_sync: 段 %s 在 section=%s table=%s 的落库行里不连续 → "
                "只替换首个连续区间 [%d,%d)（脏数据，另需 data-hygiene）",
                owner, section_number, scope.table_name, start, end,
            )
    elif dynamic and (dyn_at := insert_index(baseline, tpl, owner)) is not None:
        start = end = dyn_at  # 本段当前不在附注里：按模板顺序插到已有各段之间
        window_source = "dynamic_insert"
    else:
        # 🔴 用 `data_end` 而非 `end`：段尾的表级汇总行（合计/小计）**不属于本段**，
        # 否则 owner 一推数据就把合计行删掉（实测 13 个段的尾部挂着这类行）。
        start = min(tpl_seg.start, len(baseline))
        end = max(start, min(tpl_seg.data_end, len(baseline)))
        window_source = "template_index"

    if incoming_rows:
        seg_rows: list[Any] = [
            {**dict(r), SEG_KEY: owner} for r in incoming_rows if isinstance(r, Mapping)
        ]
    elif dynamic:
        seg_rows = []  # 空推送 → 该段从附注里去掉（按实际内容出段）
    else:
        # 空推送 → 段恢复模板骨架（标签留、数值空），段不消失；同样只到 data_end
        seg_rows = stamp_baseline_rows(tpl)[tpl_seg.start:tpl_seg.data_end]

    merged = list(baseline[:start]) + seg_rows + list(baseline[end:])
    logger.info(
        "wp_disclosure_sync: row-level merge section=%s table=%s owner=%s "
        "window=[%d,%d) window_source=%s baseline=%s rows_in=%d rows_out=%d total=%d",
        section_number, scope.table_name, owner, start, end, window_source,
        baseline_source, len(incoming_rows or []), len(seg_rows), len(merged),
    )
    return merged, None


#: 段边界解析失败的三种成因 → **可操作**的诊断话术（Requirement 11.3 / Property 40）。
#:
#: 🔴 为什么不能只把错误码原样丢给前端：三种成因的**修法完全不同** ——
#:   * `variant_unresolved` → 去项目设置里把适用准则填对（不是附注模板的问题）
#:   * `template_table_not_found` → 底稿声明的表名与附注模板不一致（改底稿或改模板）
#:   * `owner_row_code_not_in_template` → 附注模板缺段首码（跑
#:     `fix_note_k_report_row_codes.py --apply` 那一类脚本）
#: 只报「段边界解析失败」等于把三条岔路合成一条死胡同 —— 审计师只能看到
#: 「这张表没同步成功」，无从判断该找谁修。
_ROW_SCOPE_ERROR_HINTS: dict[str, str] = {
    "variant_unresolved": (
        "未能确定附注模板变体（上市/国企）—— 请先在项目设置里填好适用准则，"
        "再重新推送"
    ),
    "template_table_not_found": (
        "附注模板里找不到该表 —— 底稿声明的表名与模板不一致（核对两侧表名逐字相同）"
    ),
    "owner_row_code_not_in_template": (
        "附注模板该表缺少本循环的段首行标记（report_row_code）—— "
        "需先补段首码，否则无法只替换本循环负责的那几行"
    ),
}

#: 兜底话术：新增错误码时**不许**静默落到空串（那又变成「不得静默」的反例）
_ROW_SCOPE_ERROR_FALLBACK = "段边界解析失败（未登记的原因码，请查后端日志）"


def describe_row_scope_error(
    err: str,
    *,
    section_number: str,
    table_name: str,
    scope: RowScope,
) -> str:
    """把段边界解析失败的错误码翻成审计师看得懂、且能照着做的一句话。"""
    hint = _ROW_SCOPE_ERROR_HINTS.get(err, _ROW_SCOPE_ERROR_FALLBACK)
    return f"{table_name}（章节 {section_number}，段 {scope.owner_row_code}）：{hint}"


def _apply_row_scoped_merge(
    merged_sub: dict[str, Any],
    clean_sub_table_data: dict[str, Any],
    row_scopes: dict[str, RowScope],
    *,
    variant: str | None,
    section_number: str,
    baselines: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """把行级合并套进表级合并结果（原地修改 ``merged_sub``）。

    未声明 ``_row_scope`` 的表**一行都不改**（Property 1 零回归的支点）。

    Args:
        merged_sub: 表级合并结果（scoped 表的值会被本函数改写）。
        clean_sub_table_data: 本次推送（提供 incoming 行）。
        baselines: **落库既有**子表（提供 baseline 行）。🔴 不能用 ``merged_sub``
            当基线 —— 调用方已把 incoming 写进去了，那样基线就是 incoming 本身。

    Returns:
        ``(row_scoped_tables, row_scope_unresolved, row_scope_unresolved_reasons)``
        —— 第三项是 ``{表名: 可诊断原因}``（Requirement 11.3）。
    """
    scoped: list[str] = []
    unresolved: list[str] = []
    reasons: dict[str, str] = {}
    for key, scope in row_scopes.items():
        if key not in clean_sub_table_data:
            continue  # 孤立声明已在调用方剔除；双保险
        incoming = clean_sub_table_data.get(key)
        prev = baselines.get(key)
        merged_rows, err = _merge_rows_by_scope(
            prev if isinstance(prev, list) else None,
            incoming if isinstance(incoming, list) else [],
            scope=scope,
            variant=variant,
            section_number=section_number,
        )
        if err:
            unresolved.append(key)
            reasons[key] = describe_row_scope_error(
                err,
                section_number=section_number,
                table_name=key,
                scope=scope,
            )
            logger.warning(
                "wp_disclosure_sync: 行级合并失败 section=%s table=%s owner=%s reason=%s "
                "→ 跳过该表写入（fail closed）：%s",
                section_number, key, scope.owner_row_code, err, reasons[key],
            )
            # fail closed：既有数据原样保留；本来没有该表就不要凭空创建
            if isinstance(prev, list):
                merged_sub[key] = prev
            else:
                merged_sub.pop(key, None)
            continue
        merged_sub[key] = merged_rows
        scoped.append(key)
    return scoped, unresolved, reasons


#: 显式删除叙述段的元数据键（对称 ``_removed_table_keys``）
REMOVED_TEXT_SECTIONS_KEY = "_removed_text_sections"


def _extract_removed_text_sections(
    sub_table_data: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    """分离表格数据与「待删除叙述段」``_removed_text_sections``。

    `_note_texts` 改为按 ``section`` 浅合并后，底稿删掉某段说明不再自动消失
    → 需要与 ``_removed_table_keys`` 同款的显式删除语义。
    """
    data = dict(sub_table_data or {})
    raw = data.pop(REMOVED_TEXT_SECTIONS_KEY, None)
    keys: list[str] = []
    if isinstance(raw, (list, tuple, set)):
        for item in raw:
            # 只认字符串：`str(None)` == "None" 会造出一个假 section 名
            if not isinstance(item, str):
                continue
            name = item.strip()
            if name and name not in keys:
                keys.append(name)
    return data, keys


def _note_text_key(item: Any) -> str:
    """叙述段的合并键：``section`` 优先，退 ``title``。两者皆空 → ``""``。"""
    if not isinstance(item, Mapping):
        return ""
    return str(item.get("section") or item.get("title") or "").strip()


#: 无 `section`/`title` 段的位置化占位键前缀（不可能与真实 section 名冲突）
_ANON_TEXT_KEY = "\x00anon"


def _note_text_merge_keys(items: list[Any]) -> list[str]:
    """逐条算合并键；无键段退化为「第 n 条无键段」的**位置化**占位键。

    位置化是必须的：存量有循环推 ``[{"text": "…"}]``（无 section 也无 title，F4 范式）。
    若把无键段一律「原样保留 + 追加」，每次同步都会多攒一条 → 附注正文无限膨胀。
    """
    out: list[str] = []
    anon = 0
    for item in items:
        key = _note_text_key(item)
        if not key:
            key = f"{_ANON_TEXT_KEY}{anon}"
            anon += 1
        out.append(key)
    return out


def _merge_note_texts(
    existing: list[Any] | None,
    incoming: list[Any] | None,
    removed_sections: Any = (),
) -> list[dict[str, Any]]:
    """按 ``section`` 键浅合并叙述段（Requirement 5.1 / 5.3 / 5.5）。

    - 同 ``section`` → incoming 覆盖
    - 未推送的 ``section`` → **保留**（多循环共章节时不再被他人整体覆盖）
    - ``removed_sections`` 里的 ``section`` → 删除；**推送优先**（本次推了就不删）
    - 段序稳定：既有顺序在前、新 section 追加在后（``text_content`` 重排不跳动）

    🔴 零回归论证：单 owner 场景下既有键集 ⊆ 推送键集 → 合并结果 ≡ 整替换。
    """
    inc = [i for i in (incoming or []) if isinstance(i, Mapping)]
    exist = [e for e in (existing or []) if isinstance(e, Mapping)]
    inc_keys = _note_text_merge_keys(inc)
    exist_keys = _note_text_merge_keys(exist)
    pushed_keys = set(inc_keys)
    removed = {
        str(s).strip()
        for s in (removed_sections or ())
        if str(s).strip() and str(s).strip() not in pushed_keys
    }
    inc_by_key: dict[str, Any] = {}
    for key, item in zip(inc_keys, inc):
        inc_by_key[key] = item  # 同键重复 → 取最后一条

    out: list[dict[str, Any]] = []
    used: set[str] = set()
    # ① 既有顺序在前（被推送的**原位**替换、被删的丢弃、其余原样保留）
    for key, item in zip(exist_keys, exist):
        if not key.startswith(_ANON_TEXT_KEY) and key in removed:
            continue
        if key in inc_by_key:
            if key in used:
                continue  # 既有重复键只保留首个位置
            out.append(dict(inc_by_key[key]))
            used.add(key)
            continue
        out.append(dict(item))
    # ② 新 section 追加在后（保持载荷内顺序）
    for key, item in zip(inc_keys, inc):
        if key not in used:
            out.append(dict(item))
            used.add(key)
    return out


def _format_note_texts(note_texts: list[dict[str, Any]]) -> str:
    """将 _note_texts 列表格式化为附注 text_content。"""
    parts: list[str] = []
    for item in note_texts:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        title = str(item.get("title") or item.get("section") or "").strip()
        parts.append(f"【{title}】\n{text}" if title else text)
    return "\n\n".join(parts)


def _derive_section_title(section_id: str) -> str:
    """从 section_id 派生默认标题（**纯字符串兜底**，模板查不到时才用）。

    Examples:
        "五-1-1 应收账款" → "应收账款"
        "五-1-1" → "五-1-1"
    """
    if not section_id:
        return ""
    parts = section_id.strip().split(maxsplit=1)
    if len(parts) == 2:
        return parts[1]
    return section_id


_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@lru_cache(maxsize=4)
def _template_section_meta(variant: str) -> dict[str, tuple[str, str]]:
    """``section_number`` → ``(section_title, account_name)``（附注模板权威源）。

    variant ∈ {"listed", "soe"}；文件缺失/损坏 → 返回空 dict（fail-open）。
    """
    path = _DATA_DIR / f"note_template_{variant}.json"
    out: dict[str, tuple[str, str]] = {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:  # pragma: no cover - 环境异常
        logger.warning("wp_disclosure_sync: load note_template_%s failed: %s", variant, err)
        return out
    for sec in doc.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        num = sec.get("section_number")
        if not isinstance(num, str) or not num.strip():
            continue
        title = str(sec.get("section_title") or "").strip()
        account = str(sec.get("account_name") or "").strip() or title
        if title:
            out[num.strip()] = (title, account)
    return out


def _resolve_section_meta(
    section_id: str, source_template: SourceTemplate | None
) -> tuple[str, str | None]:
    """新建附注时的标题/科目名：**优先查附注模板**（按变体），否则字符串兜底。

    旧实现直接用 ``section_id`` 当 ``section_title``（如 "五、36"），附注树/
    Word 导出显示的是章节号而非中文标题。这里按 ``source_template`` 先查对应
    变体模板，未命中再查另一变体（同一章节号两变体标题通常一致），最后兜底。
    """
    if not section_id:
        return "", None
    key = section_id.strip()
    order = ("listed", "soe")
    if source_template == SourceTemplate.soe:
        order = ("soe", "listed")
    for variant in order:
        hit = _template_section_meta(variant).get(key)
        if hit:
            return hit[0], (hit[1] or None)
    return _derive_section_title(section_id), None


def _derive_year(payload_year: int | None) -> int | None:
    """纯兜底：优先使用 payload 中的 year；否则返回 None（不猜自然年）。

    注意：**不要**在同步路径直接用它推导目标年度——服务器当前自然年
    与项目审计年度通常不同（如 2026 年做 2025 年报审计），会把底稿推送
    写到错误年度的附注记录上，审计师在附注模块（按审计年度渲染）永远看不到。
    同步路径统一走 :func:`_resolve_target_year`（以 ``projects.audit_year`` 为权威）。
    """
    if payload_year and isinstance(payload_year, int):
        return payload_year
    return None


async def _resolve_project_audit_year(
    db: AsyncSession, project_id: UUID
) -> int | None:
    """读项目审计年度（权威源 ``projects.audit_year``）；取不到返回 None（fail-open）。"""
    try:
        result = await db.execute(
            sa.select(Project.audit_year).where(
                Project.id == project_id,
                Project.is_deleted == sa.false(),
            )
        )
        year = result.scalar_one_or_none()
        if isinstance(year, int) and year > 0:
            return year
    except Exception as err:  # pragma: no cover - 查询异常时安全降级
        logger.warning(
            "resolve audit_year failed for project %s: %s; falling back",
            project_id, err,
        )
    return None


def _section_blocked_for_project(
    section_id: str,
    template_type: str | None,
    report_scope: str | None,
) -> bool:
    """该章节是否**不该出现在这个项目**（例：单体项目的合并专属章节）。

    🔴 2026-09-30：底稿披露同步原先从不看口径 —— 单体项目的底稿一保存，就在附注里
    **新建**「合并范围的变化」「母公司财务报表主要项目注释」等合并专属章节
    （真库实测单体项目 19 行这类残留，全部来自本同步入口，而附注生成链一直是过滤的）。

    * 变体取 ``projects.template_type`` / ``report_scope`` 两列 —— 与附注生成
      （wizard basic_info，真库逐项目与两列一致）、目录树、存量清理脚本**同源**。
      🔴 不用 ``applicable_standard_v2.entity_type``：真库有项目两者不一致
      （``template_type=listed`` 而 v2 为 soe），按 v2 会拿国企编号去裁上市项目。
    * 变体未知 ⇒ 不拦截（``section_allowed_for_project`` 的 fail-open，不误杀）。
    * 调用方只在**没有活动行**时调用：拦新建，也拦软删行复活（否则存量清理软删后，
      下一次底稿保存会原样复活）；已有活动行的更新不在此处裁决。
    """
    from app.services.note_section_catalog import section_allowed_for_project

    return not section_allowed_for_project(section_id, template_type, report_scope)


def _scope_skip_result(section_id: str, now: datetime) -> dict[str, Any]:
    """口径不适用时的跳过结果：形状与正常返回兼容（批量汇总按键求和不会 KeyError）。"""
    return {
        "success": True,
        "section_id": section_id,
        "synced_at": now.isoformat(),
        "rows_synced": 0,
        "created": False,
        "revived": False,
        "texts_synced": 0,
        "blocked_by_manual_override": False,
        "skipped": True,
        "reason": "section_not_applicable_to_report_scope",
    }


async def _resolve_project_sync_facts(
    db: AsyncSession, project_id: UUID
) -> tuple[int | None, dict | None, str | None, str | None]:
    """一次查询取回 ``(审计年度, 结构化准则, template_type, report_scope)``。

    任何异常 / 形态不对 → 全 ``None``（fail-open）。后两项是**原始列值**
    （口径守卫用，见 :func:`_section_blocked_for_project`），非字符串一律视为未知。
    """
    try:
        row = (
            await db.execute(
                sa.select(
                    Project.audit_year,
                    Project.applicable_standard_v2,
                    Project.template_type,
                    Project.report_scope,
                ).where(
                    Project.id == project_id,
                    Project.is_deleted == sa.false(),
                )
            )
        ).first()
        if row is None:
            return None, None, None, None
        audit_year, v2, template_type, report_scope = row
        year = audit_year if isinstance(audit_year, int) and audit_year > 0 else None
        # 🔴 2026-11-23 取源修正（列优先，v2 兜底）：本函数的标准值唯一消费方是
        # `_guard_standard_matches_project` 的跨主体拒绝，而**同一事务里**章节筛选
        # （`_section_blocked_for_project`）按列值（template_type/report_scope）决策
        # —— 两源不一致时若守卫读 v2、筛选读列，就会出现「列放行 listed 章节、
        # 守卫按 v2 拒绝」的自相矛盾（真库 0ec33ac9 重药安徽：列 listed / v2 soe，
        # 测试 test_variant_comes_from_columns_not_v2_standard 的裁决：按 v2 会拿
        # 国企编号裁上市项目）。列是 variant 决策的既定真源，守卫与之同源。
        col_standard: dict | None = None
        if template_type or report_scope:
            col_standard = StandardUnificationService._normalize_standard(
                {"entity_type": template_type, "scope": report_scope}
            )
        if col_standard:
            standard = col_standard
        elif isinstance(v2, dict) and v2:
            standard = StandardUnificationService._normalize_standard(v2)
        else:
            standard = None
        return (
            year,
            standard,
            template_type if isinstance(template_type, str) else None,
            report_scope if isinstance(report_scope, str) else None,
        )
    except Exception as err:  # pragma: no cover - 查询异常时安全降级
        logger.warning(
            "resolve project sync context failed for project %s: %s; falling back",
            project_id, err,
        )
        return None, None, None, None


async def _resolve_project_sync_context(
    db: AsyncSession, project_id: UUID
) -> tuple[int | None, dict | None]:
    """一次查询取回 ``(审计年度, 结构化准则)``；任何异常 → ``(None, None)`` fail-open。

    合并了原先只为 ``audit_year`` 而做的那次查询（R4.7：守卫不引入额外 DB 往返）。
    准则优先读 v2 权威源，缺失时用旧列 ``template_type`` / ``report_scope`` 兜底；
    两者皆空返回 ``None``（表示"不可判"，守卫据此放行，而不是被
    ``_normalize_standard`` 补成默认的 soe 从而误杀上市项目）。

    与 :func:`_resolve_project_sync_facts` 是同一次查询（本函数只取前两项，保留原契约）。
    """
    year, standard, _template_type, _report_scope = await _resolve_project_sync_facts(
        db, project_id
    )
    return year, standard


def _guard_standard_matches_project(
    project_id: UUID,
    project_standard: dict | None,
    requested_standard: str,
    section_id: str,
) -> None:
    """跨主体类型（listed vs soe）的披露同步守卫。冲突则抛 :class:`StandardMismatchError`。

    必须在**任何写入语句之前**调用（Property 6：拒绝时零写入）。
    """
    conflict = detect_standard_conflict(project_standard, requested_standard)
    if conflict is not None:
        logger.warning(
            "wp_disclosure_sync: REJECTED cross-entity sync project=%s section=%s "
            "project_standard=%s requested=%s",
            project_id, section_id,
            conflict.get("project_standard"), conflict.get("requested_standard"),
        )
        raise StandardMismatchError(conflict)
    requested = str(requested_standard or "").strip().lower()
    if requested and isinstance(project_standard, dict) and project_standard:
        allowed = derive_applicable_standards(project_standard)
        if requested not in allowed:
            # R4.3：entity 一致、仅 scope 维度不同（合并 vs 个别报表口径）→ 放行留痕
            logger.warning(
                "wp_disclosure_sync: scope mismatch (allowed) project=%s section=%s "
                "requested=%s allowed=%s",
                project_id, section_id, requested, allowed,
            )


async def _resolve_target_year(
    db: AsyncSession, project_id: UUID, payload_year: int | None
) -> int | None:
    """派生同步目标年度：payload 显式年度 > 项目审计年度 > None。

    前端各披露组件历史上普遍不传 ``year``，此前会 fallback 到服务器当前自然年，
    导致同步落到错误年度的附注（附注模块看不到）。此处以 ``projects.audit_year``
    为权威，一处修复覆盖全部披露组件；前端显式传 year 仍优先。
    全部来源缺失时返回 None，由调用方决定跳过还是报错。
    """
    if payload_year and isinstance(payload_year, int):
        return payload_year
    audit_year = await _resolve_project_audit_year(db, project_id)
    if audit_year is not None:
        return audit_year
    return _derive_year(None)


async def sync_from_workpaper(
    db: AsyncSession,
    project_id: UUID,
    *,
    wp_id: UUID,
    sheet_name: str,
    section_id: str,
    sub_table_data: dict[str, list[dict]],
    current_standard: str,
    user: User,
    year: int | None = None,
    sub_table_columns: dict[str, list[dict]] | None = None,
    propagation_origin: Literal["user_edit", "system_recompute"] = "user_edit",
    owner_key: str | None = None,
    replace_owned_tables: bool = False,
    commit: bool = True,
) -> dict[str, Any]:
    """C 类底稿 sheet 保存时，将 sub_table_data 同步到 disclosure_notes 模块对应 section。

    行为：
    - 查 disclosure_notes WHERE (project_id, year, note_section=section_id, is_deleted=false)
    - 已存在：更新 table_data（merge sub_table_data）+ 同步标记
    - 不存在：新建一条记录（status=draft，content_type=table|mixed）+ 同步标记
    - ``sub_table_data['_note_texts']`` 写入 ``text_content``，并从子表字典中剥离

    manual_override 守卫（Req 7 AC 1/2/6/7）：
    - 如果目标 disclosure_note 当前 table_data 带有 ``_manual_override=True`` 标记，
      调用 ``_check_manual_override_before_propagate`` hook：
        * propagation_origin='user_edit'   → 入队 cross_module_conflict 并跳过 table_data 更新
        * propagation_origin='system_recompute' → auto_resolve 留痕并继续写入
    - 如果目标无 manual_override，正常写入（保持既有行为，不影响兼容性）

    Args:
        commit: 是否立即 commit。批量同步时应传 False，由调用方统一提交。

    Returns: 键与 ``routers.wp_disclosure_sync.SyncFromWorkpaperResponse`` 逐一对应（``test_wp_disclosure_sync`` 钉住）；
    写入归属被拒的格见 ``blocked_writes``（spec formula-writer-ownership-and-stale design §13）。
    """
    if not section_id or not section_id.strip():
        raise ValueError("section_id 不能为空")
    section_id = section_id.strip()
    normalized_owner_key = str(owner_key or "").strip()
    if owner_key is not None and not normalized_owner_key:
        raise ValueError("owner_key 不能为空")
    if replace_owned_tables and not normalized_owner_key:
        raise ValueError("replace_owned_tables=true 时必须提供 owner_key")

    # 一次查询同时拿到审计年度、项目准则与口径两列（R4.7）
    (
        audit_year,
        project_standard,
        project_template_type,
        project_report_scope,
    ) = await _resolve_project_sync_facts(db, project_id)
    # 🔴 守卫必须在任何写入之前：定位键不含 current_standard，跨主体类型的推送
    # 会静默写进错误章节（国企项目的「五、xx」是另一套压缩编号）。
    _guard_standard_matches_project(
        project_id, project_standard, current_standard, section_id
    )

    if year and isinstance(year, int):
        target_year = year
    elif audit_year is not None:
        target_year = audit_year
    else:
        target_year = _derive_year(None)
    if target_year is None:
        logger.warning("sync_from_workpaper: 项目 %s 未设置审计年度，跳过同步", project_id)
        return {"synced": 0, "skipped_reason": "未设置审计年度"}
    now = datetime.now(timezone.utc)
    clean_sub_table_data, note_texts = _extract_note_texts(sub_table_data)
    clean_sub_table_data, removed_table_keys = _extract_removed_table_keys(clean_sub_table_data)
    clean_sub_table_data, removed_text_sections = _extract_removed_text_sections(
        clean_sub_table_data
    )
    # 行级合并声明（多段共享表）：不声明就一行不改，走原表级覆盖路径
    clean_sub_table_data, row_scopes = _extract_row_scope(clean_sub_table_data)
    for _orphan in [k for k in row_scopes if k not in clean_sub_table_data]:
        logger.warning(
            "wp_disclosure_sync: %s['%s'] 声明的表不在本次推送里 → 忽略该条声明",
            ROW_SCOPE_KEY, _orphan,
        )
        row_scopes.pop(_orphan, None)
    # 入库前归一为 {key: list[dict]} 规范形态：拒绝表对象包装 / 位置化 values 行
    # 落库（否则投影器读时取不出业务键 → 附注整表丢失）。
    clean_sub_table_data = normalize_sub_table_data(clean_sub_table_data, sub_table_columns)
    rows_synced = _count_rows_synced(clean_sub_table_data)

    # ─── 章节级 advisory 锁（spec note-stale-concurrency-deadlock-closure R2.3）───
    # 🔴 必须在**任何行锁之前**取：本事务随后会 ``with_for_update()`` 锁本章行并写 table_data，
    # 而 stale 批量写（``stale_state``）走 id 序行锁。两边都取行锁时，若 sync 按调用方给定
    # 顺序、批量按 id 序，持有集相交即成 ShareLock 环（design §1.3 环型 2，2026-12-21 实测
    # 单轮 3 次）。先按全平台统一 key 取 advisory 锁 ⇒ 与批量写、与另一个 sync 事务串行。
    await acquire_section_locks(db, project_id, target_year, [section_id])

    # ─── 查现有记录 ───────────────────────────────────────────────────
    # 🔴 with_for_update()：串行前端同步与引擎写同一行，消除丢失更新（需求 5, ADR-P3-003）
    stmt = sa.select(DisclosureNote).where(
        DisclosureNote.project_id == project_id,
        DisclosureNote.year == target_year,
        DisclosureNote.note_section == section_id,
        DisclosureNote.is_deleted == sa.false(),
    ).with_for_update()
    result = await db.execute(stmt)
    note = result.scalar_one_or_none()
    # 写入归属（design §13）：治理域内从未由底稿同步、模板表格已有人工填写 ⇒ 整节不接管（与离屏同步同一判据）
    gate = WriteGate("workpaper_sync", current_standard, section_id, note.table_data if note is not None else None)
    if note is not None and not (takeover := gate.check_takeover(note.table_data)).allowed:
        return takeover_skip_result(gate, takeover, section_id, now.isoformat(), clean_sub_table_data)

    # 🔴 口径守卫必须在「软删行复活」之前：没有活动行时，新建与复活都会让这一章
    # 出现在本项目附注里。守卫放在复活之后 ⇒ 存量清理软删的合并专属章节，
    # 下一次底稿保存就被原样复活（唯一键不含 is_deleted，复活是必经分支）。
    # 此处之前没有任何写入 ⇒ 跳过即零写入。
    if note is None and _section_blocked_for_project(
        section_id, project_template_type, project_report_scope
    ):
        logger.info(
            "wp_disclosure_sync: skip %s for project=%s (not applicable to project "
            "report scope %s/%s)",
            section_id, project_id, project_template_type, project_report_scope,
        )
        return _scope_skip_result(section_id, now)

    # 软删行复活：唯一索引 uq_disclosure_notes_project_year_section 建在
    # (project_id, year, note_section) 上且**不含 is_deleted** → 被软删的章节
    # 仍占用唯一键。若此处只查 active 行就走 INSERT，会撞唯一键 500
    # （实测：审计师删除某章节后底稿再同步 → 附注同步失败 UniqueViolationError）。
    # 故命中软删行时改为复活复用该行（视同"更新"，保留其 id 与既有 table_data）。
    revived = False
    if note is None:
        deleted_stmt = sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == target_year,
            DisclosureNote.note_section == section_id,
            DisclosureNote.is_deleted == sa.true(),
        )
        deleted_result = await db.execute(deleted_stmt)
        note = deleted_result.scalar_one_or_none()
        if note is not None:
            note.is_deleted = False
            revived = True
            logger.info(
                "wp_disclosure_sync: revived soft-deleted disclosure_note "
                "project=%s year=%s section=%s",
                project_id, target_year, section_id,
            )

    # 构建合并后的 table_data
    # 约定：按子表 key 浅合并 sub_table_data（同名 key 覆盖，未推送的 key 保留），
    #     便于 H4 仅推送「工程物资」子表而不清空 H2 已同步的在建工程明细。
    #     并保留 _source / _current_standard / _last_sync_wp / _last_sync_sheet 元数据
    new_table_data: dict[str, Any] = dict(note.table_data) if note and note.table_data else {}
    existing_sub = new_table_data.get("sub_table_data")
    existing_sub = existing_sub if isinstance(existing_sub, dict) else {}
    # 段边界必须按变体查模板：🔴 禁止按章节号推导（20 个章节号两份模板都有、13 个标题不同）
    row_scope_variant = (
        resolve_template_variant(
            current_standard, note.source_template if note is not None else None
        )
        if row_scopes
        else None
    )
    row_scoped_tables: list[str] = []
    row_scope_unresolved: list[str] = []
    row_scope_reasons: dict[str, str] = {}
    if clean_sub_table_data:
        # 浅合并：保留未推送的既有子表，同名 key 覆盖。
        # 显式推送 ``{table_key: []}`` 表示该表"空行"有效状态（区别于删除），照常覆盖。
        merged_sub = dict(existing_sub)
        for key, rows in clean_sub_table_data.items():
            merged_sub[key] = rows
        # ★ 行级合并（多段共享表）：只对声明了 `_row_scope` 的表生效
        if row_scopes:
            (
                row_scoped_tables,
                row_scope_unresolved,
                row_scope_reasons,
            ) = _apply_row_scoped_merge(
                merged_sub,
                clean_sub_table_data,
                row_scopes,
                variant=row_scope_variant,
                section_number=section_id,
                baselines=existing_sub,
            )
        new_table_data["sub_table_data"] = merged_sub
    else:
        # 空载荷 no-op：绝不清空既有子表（表格丢失主因修复）。
        # 改版底稿仅同步叙述、item_id/字段漂移读不出表格、或传入空 {} 时，
        # 保留附注已有全部表格，仅更新叙述/元数据。若需删除表格须显式经删除语义
        # （当前契约不支持删除，避免误删）。
        new_table_data["sub_table_data"] = existing_sub

    # ── 列头元数据 _sub_table_columns：与 sub_table_data 同款浅合并 + 空 no-op ──
    #   （spec disclosure-table-sync-convergence Req2/D3/Property13）
    #   投影器据此把 sub_table_data 渲染成源模板表样；空载荷不清空既有列头。
    clean_columns = sub_table_columns if isinstance(sub_table_columns, dict) else {}
    existing_cols = new_table_data.get("_sub_table_columns")
    existing_cols = existing_cols if isinstance(existing_cols, dict) else {}
    if clean_columns:
        merged_cols = dict(existing_cols)
        for key, defs in clean_columns.items():
            merged_cols[key] = defs
        new_table_data["_sub_table_columns"] = merged_cols
    elif existing_cols:
        new_table_data["_sub_table_columns"] = existing_cols

    # ── 旧表名清理（Requirement 8）：改版重命名后删除附注残留空表 ──
    if removed_table_keys:
        sub_after = dict(new_table_data.get("sub_table_data") or {})
        cols_after = dict(new_table_data.get("_sub_table_columns") or {})
        dropped = _drop_removed_tables(
            sub_after, cols_after, removed_table_keys, set(clean_sub_table_data or {}),
        )
        new_table_data["sub_table_data"] = sub_after
        if cols_after or "_sub_table_columns" in new_table_data:
            new_table_data["_sub_table_columns"] = cols_after
        if dropped:
            logger.info(
                "wp_disclosure_sync: dropped obsolete sub-tables %s section=%s",
                dropped, section_id,
            )

    # ── 服务端 owner 差集：与表数据同一行锁、同一事务 ──────────────────
    # 行级边界未解析时实际写入不完整，不能删除旧表或推进 owner。严格批量调用方
    # 随后会把整批回滚；非严格调用方也保留旧 owner，避免把失败当成功基线。
    owner_dropped: list[str] = []
    if normalized_owner_key and not row_scope_unresolved:
        owner_dropped = _apply_table_owner_ledger(
            new_table_data,
            owner_key=normalized_owner_key,
            wp_id=wp_id,
            sheet_name=sheet_name,
            pushed_tables=clean_sub_table_data,
            columns=clean_columns,
            note_texts=note_texts,
            removed_text_sections=removed_text_sections,
            row_scopes=row_scopes,
            replace_owned_tables=replace_owned_tables,
            synced_at=now,
        )
        if owner_dropped:
            logger.info(
                "wp_disclosure_sync: owner=%s dropped obsolete sub-tables %s section=%s",
                normalized_owner_key, owner_dropped, section_id,
            )

    derived_tables = rebuild_other_payables_summary(
        new_table_data,
        current_standard=current_standard,
        section_id=section_id,
    )

    # jsonb 不保存对象键序 ⇒ 子表顺序另存名单，投影按名单出表
    new_table_data[SUB_TABLE_ORDER_KEY] = merge_sub_table_order(
        sub_table_order(new_table_data), list(clean_sub_table_data or {}),
        list((new_table_data.get("sub_table_data") or {}).keys()),
    )
    new_table_data["_source"] = "workpaper"
    new_table_data["_current_standard"] = current_standard
    new_table_data["_last_sync_wp_id"] = str(wp_id)
    new_table_data["_last_sync_sheet"] = sheet_name
    new_table_data["_last_sync_at"] = now.isoformat()

    # ── 公式推送写过的主表格保持推送值、逐格回报（ADR-3；spec note-pull-followup-closure R3） ──
    push_kept: list[dict[str, Any]] = []
    # spec note-formula-disclosure-chain-closure R4：本次同步覆盖过 formula_push 章节的回报列表
    overridden_formula_sections: list[str] = []
    # owner 以空集合放弃旧来源表时，派生主表仍会变化；此时也必须重放公式拥有格。
    if note is not None and (clean_sub_table_data or derived_tables):
        from app.services.note_push_ownership import reapply_pushed_cells

        push_kept = await reapply_pushed_cells(
            db, project_id=project_id, year=target_year, section=section_id,
            table_data=new_table_data, touched=set(clean_sub_table_data) | derived_tables, gate=gate,
        )

    # ── 按实际内容出行：分类表里金额全空 / 全零的预置行不进附注（推送格已回填；行级合并表不动） ──
    pruned_rows = _prune_synced(new_table_data, set(clean_sub_table_data or {}) - derived_tables,
                                {k for k in row_scopes if not is_dynamic_segment_table(k)})

    # ── 叙述段按 `section` 浅合并（原实现是整列表替换）──────────────────────
    #   多循环共用同一附注章节时（G2/G3/K1 共用 五、8/八、9），整替换会让
    #   K1 录的 10 段说明被 G2 的一段整体覆盖。删除走显式 `_removed_text_sections`。
    existing_note_texts = new_table_data.get("_note_texts")
    merged_note_texts = _merge_note_texts(
        existing_note_texts if isinstance(existing_note_texts, list) else [],
        note_texts,
        removed_text_sections,
    )
    if merged_note_texts:
        new_table_data["_note_texts"] = merged_note_texts
    else:
        new_table_data.pop("_note_texts", None)
    formatted_texts = _format_note_texts(merged_note_texts)

    content_type = ContentType.table
    if formatted_texts or (note and note.content_type == ContentType.mixed):
        content_type = ContentType.mixed
    if note and note.content_type == ContentType.text and formatted_texts:
        content_type = ContentType.mixed

    created = False
    blocked_by_manual_override = False

    if note is None:
        # ─── 新建 ─────────────────────────────────────────────────────
        # 从 current_standard（如 "soe_standalone" / "listed_standalone"）派生 source_template
        source_template_value: SourceTemplate | None = None
        if current_standard:
            cs = current_standard.lower()
            if cs.startswith("listed"):
                source_template_value = SourceTemplate.listed
            elif cs.startswith("soe"):
                source_template_value = SourceTemplate.soe
        derived_title, derived_account = _resolve_section_meta(
            section_id, source_template_value
        )
        note = DisclosureNote(
            project_id=project_id,
            year=target_year,
            note_section=section_id,
            section_title=derived_title,
            account_name=derived_account,
            content_type=content_type,
            table_data=new_table_data,
            text_content=formatted_texts or None,
            source_template=source_template_value,
            status=NoteStatus.draft,
            is_stale=False,
            last_sync_source="workpaper",
            last_sync_wp_id=wp_id,
            last_sync_at=now,
            last_sync_user_id=user.id,
            updated_by=user.id,
        )
        db.add(note)
        created = True
        logger.info(
            "wp_disclosure_sync: created new disclosure_note "
            "project=%s section=%s wp_id=%s rows=%d texts=%d",
            project_id, section_id, wp_id, rows_synced, len(note_texts),
        )
    else:
        # ─── 更新 ─────────────────────────────────────────────────────
        # manual_override 守卫：写入前先看目标是否有 _manual_override 标记
        is_manual_override = _detect_manual_override(note.table_data)
        if is_manual_override:
            decision = await _check_manual_override_before_propagate(
                db=db,
                project_id=project_id,
                source_module="workpaper",
                source_id=wp_id,
                target_module="disclosure",
                target_id=note.id,
                target_field=f"sub_table_data.{section_id}",
                new_value=sheet_name,  # 上游标识（具体值由 sub_table_data 表达，过长不入审计 details）
                current_value=None,
                is_manual_override=True,
                user_id=user.id,
                propagation_origin=propagation_origin,
            )
            if decision == "block_enqueued":
                # 拦截：跳过 table_data 更新，仅记录 last_sync_at（说明同步已被尝试但被守卫拦下）
                blocked_by_manual_override = True
                note.last_sync_source = "workpaper"
                note.last_sync_wp_id = wp_id
                note.last_sync_at = now
                note.last_sync_user_id = user.id
                logger.info(
                    "wp_disclosure_sync: BLOCKED by manual_override "
                    "id=%s section=%s wp_id=%s",
                    note.id, section_id, wp_id,
                )
                if commit:
                    await db.commit()
                return {
                    "success": True,
                    "section_id": section_id,
                    "synced_at": now.isoformat(),
                    "rows_synced": 0,
                    "created": False,
                    "blocked_by_manual_override": True,
                    "texts_synced": 0,
                    # 被守卫拦下 → 一行都没写，行级合并同样未发生
                    "row_scoped_tables": [],
                    "row_scope_unresolved": [],
                    "row_scope_unresolved_reasons": {},
                    "push_kept": [],
                    # spec note-formula-disclosure-chain-closure R4：拦截分支未覆写任何来源，回报空列表保持键一致
                    "overridden_formula_sections": [],
                }
            # decision in ('auto_resolved', 'allow') → 继续走更新分支
        note.table_data = new_table_data
        # AC-4.6（disclosure-note-doc-upload-and-batch-fill）：is_local_override=True
        # 表示正文已由内容模板/批量编制写入，底稿同步不得覆盖。
        # 表格数据（table_data/sub_table_data）照常由底稿驱动——数字须随试算表刷新；
        # 只保护叙述正文 text_content。与 disclosure_engine.generate_notes 同口径。
        if note.is_local_override:
            # 正文受保护 → content_type 不得从 mixed 降级为 table，否则已有正文在 UI 上不可见。
            # 只允许 table→mixed 升级（底稿新推了叙述的场景，但此时正文不覆盖所以实际不会发生）。
            if note.text_content and content_type == ContentType.table:
                pass  # 保持原有 content_type（mixed）
            else:
                note.content_type = content_type
            logger.info(
                "wp_disclosure_sync: skip text_content overwrite for "
                "id=%s section=%s (is_local_override=True)",
                note.id, section_id,
            )
        else:
            note.content_type = content_type
            if formatted_texts:
                note.text_content = formatted_texts
            elif note_texts or removed_text_sections:
                # 本次**确实**推了叙述（或显式删段）而合并后为空（全被删 / 文本全空）
                # → 如实清空，保持 text_content 由底稿联动驱动
                note.text_content = None
            else:
                # 🔴 本次未推送叙述 → **保留既有**（Requirement 5.2）。
                #   原实现无条件置 None：多循环共章节时会清掉他循环刚推的说明，
                #   也会清掉审计师在附注模块 AI 填充/手工编辑的正文。
                pass
        # spec note-formula-disclosure-chain-closure R4：通道竞争可发现性（反向）。
        # 本次底稿同步在覆写一个「最近由公式推送（formula_push）」的章节 ⇒ 回报给调用方，
        # 让前端/离屏链知道「这章原本是推送驱动的，被底稿同步接管了」。只回报不仲裁。
        _overridden_formula = (
            note.last_sync_source == "formula_push"
        )
        if _overridden_formula:
            overridden_formula_sections.append(section_id)
        note.last_sync_source = "workpaper"
        note.last_sync_wp_id = wp_id
        note.last_sync_at = now
        note.last_sync_user_id = user.id
        from app.services.stale_state import StaleSource, clear_note_stale

        await clear_note_stale(
            db,
            project_id,
            sections=[section_id],
            year=note.year,
            preserve_sources=[StaleSource.NOTE_GENERATE_PENDING],
        )
        note.updated_by = user.id
        note.updated_at = now
        logger.info(
            "wp_disclosure_sync: updated disclosure_note "
            "id=%s section=%s wp_id=%s rows=%d texts=%d",
            note.id, section_id, wp_id, rows_synced, len(note_texts),
        )

    if commit:
        await db.commit()

    return {
        "success": True,
        "section_id": section_id,
        "synced_at": now.isoformat(),
        "rows_synced": rows_synced,
        "created": created,
        # additive：本次是否复活了被软删的同键章节（唯一键含软删行，见上方复活逻辑）
        "revived": revived,
        "blocked_by_manual_override": blocked_by_manual_override,
        "texts_synced": len(note_texts),
        # additive（行级合并）：本次走行级合并的表 / 段边界解析失败被跳过的表。
        # `row_scope_unresolved` 必须进返回值而非只进日志 —— fail closed 是静默跳过，
        # 前端据此提示审计师「这张表没同步成功」，否则又是一个 dead path。
        "row_scoped_tables": row_scoped_tables,
        "row_scope_unresolved": row_scope_unresolved,
        # 🔴 原因必须**随返回值**下发而不是只进日志：三种成因修法完全不同
        #    （准则未设 / 表名不一致 / 模板缺段首码），只报「解析失败」等于把三条
        #    岔路合成一条死胡同。审计师看不到后端日志。
        "row_scope_unresolved_reasons": row_scope_reasons,
        # additive：公式推送写过、本次同步来的值与之不同而保持推送值的格（以试算表审定数为准；R3）
        "push_kept": push_kept,
        # additive（spec note-formula-disclosure-chain-closure R4）：本次底稿同步覆盖过的
        # 「原由公式推送驱动」的章节号列表——让前端/离屏链知道这些章节被底稿同步接管了
        "overridden_formula_sections": overridden_formula_sections,
        "blocked_writes": gate.blocked_writes,  # 写入归属被拒的格（design §13）
        "pruned_rows": pruned_rows,  # additive：按实际内容出行去掉的空行数 {表名: 行数}
    }


async def sync_batch_from_workpaper(
    db: AsyncSession,
    project_id: UUID,
    *,
    wp_id: UUID,
    current_standard: str,
    items: list[dict[str, Any]],
    user: User,
    year: int | None = None,
    propagation_origin: Literal["user_edit", "system_recompute"] = "user_edit",
    require_all_applied: bool = False,
) -> dict[str, Any]:
    """多章节一次事务同步；严格模式下任何语义性 no-op 也整批回滚。"""
    return await run_sync_batch_from_workpaper(
        db,
        project_id,
        wp_id=wp_id,
        current_standard=current_standard,
        items=items,
        user=user,
        year=year,
        propagation_origin=propagation_origin,
        require_all_applied=require_all_applied,
        sync_one=sync_from_workpaper,
    )


# ─── US-3: HTML 路径同步服务类 ────────────────────────────────────────────────


class WpDisclosureSyncService:
    """C 类底稿 → disclosure_notes 同步服务（HTML 渲染器路径）。

    Validates: Requirements US-3（C 类底稿 → 附注自动同步）
    """

    async def sync_from_html(
        self,
        db: AsyncSession,
        wp_id: UUID,
        sheet_name: str,
        sub_table_data: dict,
        *,
        project_id: UUID,
        user: User,
        sub_table_columns: dict | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """从 HTML 渲染器的 C 类底稿同步到 disclosure_notes。

        Steps:
        1. 查 wp_code → 映射到 disclosure_notes.section_id
        2. 读 disclosure_notes 当前值
        3. 冲突检测（除非 force=True）
        4. 写入 table_data + is_stale=False
        5. 审计日志
        6. SSE 通知

        ``force``：跳过冲突检测强制覆盖。返回键与 ``routers.wp_disclosure_sync.SyncFromHtmlResponse`` 逐一对应；
        写入归属被拒的格见 ``blocked_writes``（spec formula-writer-ownership-and-stale design §13）。

        Raises:
            ConflictError: 附注侧有更新的手动编辑
        """
        now = datetime.now(timezone.utc)
        # 先剥离元数据键（`_removed_table_keys` / `_row_scope`），保证新建/更新两条分支入库形态一致
        incoming_raw, html_removed_keys = _extract_removed_table_keys(sub_table_data)
        incoming_raw, html_row_scopes = _extract_row_scope(incoming_raw)
        for _orphan in [k for k in html_row_scopes if k not in incoming_raw]:
            logger.warning(
                "sync_from_html: %s['%s'] 声明的表不在本次推送里 → 忽略该条声明",
                ROW_SCOPE_KEY, _orphan,
            )
            html_row_scopes.pop(_orphan, None)

        # 1. 查映射：通过 sheet_name 推导 section_id
        mapping = await self._get_section_mapping(db, wp_id, sheet_name)
        if not mapping:
            logger.debug(
                "sync_from_html: no mapping for wp_id=%s sheet=%s, skip",
                wp_id, sheet_name,
            )
            return {
                "success": True,
                "synced": False,
                "reason": "no_mapping",
            }

        section_id = mapping["section_id"]
        last_sync_at = mapping.get("last_sync_at")

        # 2. 读 disclosure_notes 当前值（按项目审计年度定位，避免跨年度串记录）
        target_year = await _resolve_target_year(db, project_id, None)
        # 章节级 advisory 锁（R2.3，同 sync_from_workpaper）：HTML 路径也会写 table_data +
        # clear_note_stale，与批量 stale 写交错时同样需要在全平台锁序下排队。
        await acquire_section_locks(db, project_id, target_year, [section_id])
        note = await self._get_note(db, project_id, section_id, year=target_year)

        if note is None:
            # 🔴 口径守卫在复活之前（理由同 `sync_from_workpaper`）：无活动行时新建与
            # 复活都会让这一章出现在本项目附注里。只在无活动行时才多查一次项目。
            (
                _year, _std, project_template_type, project_report_scope,
            ) = await _resolve_project_sync_facts(db, project_id)
            if _section_blocked_for_project(
                section_id, project_template_type, project_report_scope
            ):
                logger.info(
                    "sync_from_html: skip %s for project=%s (not applicable to project "
                    "report scope %s/%s)",
                    section_id, project_id, project_template_type, project_report_scope,
                )
                return {
                    "success": True,
                    "synced": False,
                    "section_id": section_id,
                    "reason": "section_not_applicable_to_report_scope",
                }
            # 软删行复活（唯一键 (project_id, year, note_section) 不含 is_deleted，
            # 直接 INSERT 会撞键 500）；命中则复用该行走更新分支
            revived_stmt = sa.select(DisclosureNote).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == target_year,
                DisclosureNote.note_section == section_id,
                DisclosureNote.is_deleted == sa.true(),
            )
            revived_result = await db.execute(revived_stmt)
            note = revived_result.scalar_one_or_none()
            if note is not None:
                note.is_deleted = False

        if note is None:
            # 无现有记录 → 新建（标题/科目名优先查附注模板，避免用章节号当标题）
            if html_row_scopes:
                # 新建分支拿不到变体（无 `_current_standard` / 无 `source_template`）→
                # 无法定位段窗口。此时附注里**没有任何他人数据**，表级写入不会污染谁，
                # 故按现状整表写入，仅记 warning：他段骨架本次不会预置
                # （下一次同步走更新分支即会补齐）。行级合并的实际消费者
                # （E1 等）走 `sync_from_workpaper`，不经本分支。
                logger.warning(
                    "sync_from_html: 新建章节 %s 声明了 %s 但无变体可解析 → "
                    "本次按整表写入，他段骨架不预置：%s",
                    section_id, ROW_SCOPE_KEY, sorted(html_row_scopes),
                )
            html_title, html_account = _resolve_section_meta(section_id, None)
            note = DisclosureNote(
                project_id=project_id,
                year=target_year,
                note_section=section_id,
                section_title=html_title,
                account_name=html_account,
                content_type=ContentType.table,
                table_data=(
                    {
                        "sub_table_data": normalize_sub_table_data(
                            incoming_raw, sub_table_columns,
                        ),
                        "_sub_table_columns": sub_table_columns,
                    }
                    if isinstance(sub_table_columns, dict) and sub_table_columns
                    else {
                        "sub_table_data": normalize_sub_table_data(incoming_raw),
                    }
                ),
                status=NoteStatus.draft,
                is_stale=False,
                last_sync_source="workpaper_html",
                last_sync_wp_id=wp_id,
                last_sync_at=now,
                last_sync_user_id=user.id,
                updated_by=user.id,
            )
            db.add(note)
            await db.flush()
            try:
                await self._write_audit_log(db, "disclosure_sync_create", wp_id, section_id, user)
            except Exception as exc:
                logger.warning("Audit log write failed (non-blocking): %s", exc)
            self._broadcast_synced(project_id, section_id)
            await db.commit()
            return {
                "success": True,
                "synced": True,
                "section_id": section_id,
                "synced_at": now.isoformat(),
                "created": True,
            }

        # 3. 冲突检测
        if not force and last_sync_at and note.updated_at:
            if note.updated_at > last_sync_at:
                raise ConflictError(
                    note_id=note.id,
                    note_updated=note.updated_at,
                    last_sync_at=last_sync_at,
                )
        # 写入归属（design §13）：与 sync_from_workpaper 同一写方、同一 manual 策略；章节没记准则时按项目准则
        variant = resolve_template_variant((note.table_data or {}).get("_current_standard"), note.source_template) \
            or (await _resolve_project_sync_facts(db, project_id))[2]
        gate = WriteGate("workpaper_html_sync", variant, section_id, note.table_data)
        if not (takeover := gate.check_takeover(note.table_data)).allowed:
            return {**takeover_skip_result(gate, takeover, section_id, now.isoformat(), incoming_raw), "synced": False}

        # 4. 写入（原子操作）
        existing_table_data = dict(note.table_data) if note.table_data else {}
        # 该入口的 sub_table_data 未做逐值类型约束（dict），归一后再落库
        incoming_sub = normalize_sub_table_data(incoming_raw, sub_table_columns)
        html_row_scoped: list[str] = []
        html_row_scope_unresolved: list[str] = []
        html_row_scope_reasons: dict[str, str] = {}
        if incoming_sub:
            # 按表名浅合并（与 sync_from_workpaper 同口径）：原先整体替换 sub_table_data，本次没推的子表（别的底稿同步
            # 来的、公式推送建的）全部丢失（spec note-pull-followup-closure R3.3）
            prev_html_sub = existing_table_data.get("sub_table_data")
            merged_html_sub = dict(prev_html_sub) if isinstance(prev_html_sub, dict) else {}
            merged_html_sub.update(incoming_sub)
            if html_row_scopes:
                prev_sub_for_scope = existing_table_data.get("sub_table_data")
                prev_sub_for_scope = (
                    prev_sub_for_scope if isinstance(prev_sub_for_scope, dict) else {}
                )
                # 该入口无 `current_standard` 形参 → 变体取落库元数据，再退 source_template
                html_variant = resolve_template_variant(
                    existing_table_data.get("_current_standard"), note.source_template
                )
                (
                    html_row_scoped,
                    html_row_scope_unresolved,
                    html_row_scope_reasons,
                ) = _apply_row_scoped_merge(
                    merged_html_sub,
                    incoming_sub,
                    html_row_scopes,
                    variant=html_variant,
                    section_number=section_id,
                    baselines=prev_sub_for_scope,
                )
            existing_table_data["sub_table_data"] = merged_html_sub
        else:
            # 空载荷 no-op：绝不清空既有子表（与 sync_from_workpaper 同款防护）。
            prev_sub = existing_table_data.get("sub_table_data")
            existing_table_data["sub_table_data"] = prev_sub if isinstance(prev_sub, dict) else {}
        # 列头元数据同款浅合并 + 空 no-op
        incoming_cols = sub_table_columns if isinstance(sub_table_columns, dict) else {}
        prev_cols = existing_table_data.get("_sub_table_columns")
        prev_cols = prev_cols if isinstance(prev_cols, dict) else {}
        if incoming_cols:
            merged_cols = dict(prev_cols)
            merged_cols.update(incoming_cols)
            existing_table_data["_sub_table_columns"] = merged_cols
        elif prev_cols:
            existing_table_data["_sub_table_columns"] = prev_cols
        if html_removed_keys:
            sub_after = dict(existing_table_data.get("sub_table_data") or {})
            cols_after = dict(existing_table_data.get("_sub_table_columns") or {})
            _drop_removed_tables(sub_after, cols_after, html_removed_keys, set(incoming_sub or {}))
            existing_table_data["sub_table_data"] = sub_after
            if cols_after or "_sub_table_columns" in existing_table_data:
                existing_table_data["_sub_table_columns"] = cols_after
        existing_table_data[SUB_TABLE_ORDER_KEY] = merge_sub_table_order(
            sub_table_order(existing_table_data), list(incoming_sub or {}),
            list((existing_table_data.get("sub_table_data") or {}).keys()),
        )
        existing_table_data["_source"] = "workpaper_html"
        existing_table_data["_last_sync_wp_id"] = str(wp_id)
        existing_table_data["_last_sync_sheet"] = sheet_name
        existing_table_data["_last_sync_at"] = now.isoformat()
        html_push_kept: list[dict[str, Any]] = []
        if incoming_sub:  # 公式推送写过的主表格保持推送值（与 sync_from_workpaper 同口径，R3）
            from app.services.note_push_ownership import reapply_pushed_cells

            html_push_kept = await reapply_pushed_cells(
                db, project_id=project_id, year=target_year, section=section_id,
                table_data=existing_table_data, touched=incoming_sub.keys(), gate=gate,
            )
        _prune_synced(existing_table_data, set(incoming_sub or {}),
                      {k for k in (html_row_scopes or {}) if not is_dynamic_segment_table(k)})  # 按实际内容出行（同上）

        note.table_data = existing_table_data
        from app.services.stale_state import StaleSource, clear_note_stale

        await clear_note_stale(
            db,
            project_id,
            sections=[section_id],
            year=note.year,
            preserve_sources=[StaleSource.NOTE_GENERATE_PENDING],
        )
        note.last_sync_source = "workpaper_html"
        note.last_sync_wp_id = wp_id
        note.last_sync_at = now
        note.last_sync_user_id = user.id
        note.updated_by = user.id
        note.updated_at = now

        # 5. 审计日志（失败不阻断主流程）
        try:
            await self._write_audit_log(db, "disclosure_sync_update", wp_id, section_id, user)
        except Exception as exc:
            logger.warning("Audit log write failed (non-blocking): %s", exc)

        # 6. SSE 通知
        self._broadcast_synced(project_id, section_id)

        await db.commit()

        return {
            "success": True,
            "synced": True,
            "section_id": section_id,
            "synced_at": now.isoformat(),
            "created": False,
            # additive（行级合并）：与 `sync_from_workpaper` 同名同义
            "row_scoped_tables": html_row_scoped,
            "row_scope_unresolved": html_row_scope_unresolved,
            "row_scope_unresolved_reasons": html_row_scope_reasons,
            "push_kept": html_push_kept,
            "blocked_writes": gate.blocked_writes,
        }

    async def _get_section_mapping(
        self, db: AsyncSession, wp_id: UUID, sheet_name: str
    ) -> dict[str, Any] | None:
        """查 wp_id + sheet_name → section_id 映射。

        策略：查 disclosure_notes 中 last_sync_wp_id = wp_id 且
        table_data._last_sync_sheet = sheet_name 的记录。
        如果找不到，尝试从 sheet_name 推导 section_id（C 类 sheet 命名约定）。
        """
        # 方式 1：查已有同步记录
        stmt = sa.select(DisclosureNote).where(
            DisclosureNote.last_sync_wp_id == wp_id,
            DisclosureNote.is_deleted == sa.false(),
        )
        result = await db.execute(stmt)
        notes = result.scalars().all()

        for n in notes:
            td = n.table_data or {}
            if td.get("_last_sync_sheet") == sheet_name:
                return {
                    "section_id": n.note_section,
                    "last_sync_at": n.last_sync_at,
                }

        # 方式 2：从 sheet_name 推导（C 类 sheet 命名约定：如 "应收账款附注C" → "五-1-1 应收账款"）
        # 简化：用 sheet_name 作为 section_id 查找
        stmt2 = sa.select(DisclosureNote).where(
            DisclosureNote.note_section.ilike(f"%{sheet_name.replace('附注C', '').replace('附注', '')}%"),
            DisclosureNote.is_deleted == sa.false(),
        ).limit(1)
        result2 = await db.execute(stmt2)
        note2 = result2.scalar_one_or_none()
        if note2:
            return {
                "section_id": note2.note_section,
                "last_sync_at": note2.last_sync_at,
            }

        return None

    async def _get_note(
        self,
        db: AsyncSession,
        project_id: UUID,
        section_id: str,
        *,
        year: int | None = None,
    ) -> DisclosureNote | None:
        """读 disclosure_notes 当前值。

        传 ``year`` 时按年度精确定位（同一 section 跨年度并存时避免
        ``scalar_one_or_none`` 抛 MultipleResultsFound）；不传保持原行为。
        """
        stmt = sa.select(DisclosureNote).where(
            DisclosureNote.project_id == project_id,
            DisclosureNote.note_section == section_id,
            DisclosureNote.is_deleted == sa.false(),
        )
        if year is not None:
            stmt = stmt.where(DisclosureNote.year == year)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    async def _write_audit_log(
        self, db: AsyncSession, action: str, wp_id: UUID, section_id: str, user: User
    ) -> None:
        """写入审计日志 — best_effort（ADR-ALC-07/08 收口）。"""
        try:
            from app.services.audit_log_helper import append_audit_log

            async with db.begin_nested():
                await append_audit_log(db, {
                    "user_id": user.id,
                    "project_id": None,
                    "action": action,
                    "resource_type": "disclosure_note",
                    "resource_id": str(wp_id),
                    "details": {
                        "wp_id": str(wp_id),
                        "section_id": section_id,
                        "source": "workpaper_html",
                    },
                })
        except Exception as exc:
            # best_effort: 审计日志写入失败不阻断主流程
            logger.warning("Failed to write audit log: %s", exc)

    def _broadcast_synced(self, project_id: UUID, section_id: str) -> None:
        """发布 note.synced SSE 事件（非阻塞）。"""
        try:
            from app.services.event_bus import event_bus

            event_bus.broadcast_raw(
                event_type="note.synced",
                extra={
                    "project_id": str(project_id),
                    "section_id": section_id,
                },
            )
        except Exception as exc:
            logger.warning("Failed to broadcast note.synced SSE: %s", exc)


# ─── Module-level singleton ──────────────────────────────────────────────────

wp_disclosure_sync_service = WpDisclosureSyncService()
