"""附注生成引擎 — 模版驱动生成 + 数值自动填充 + 增量更新

核心功能：
- generate_notes: 根据附注模版种子数据生成附注初稿
- populate_table_data: 从试算表取数填充附注表格
- update_note_values: 增量更新受影响附注数值
- refill_sections: 窄接口，复用填充链重算指定章节单元格
- on_reports_updated: EventBus 事件处理器

Validates: Requirements 4.2, 4.3, 4.4, 4.7, 4.8, 4.9, 4.10, 8.1
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import HTTPException
import sqlalchemy as sa
from sqlalchemy import orm
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import TrialBalance
from app.models.audit_platform_schemas import EventPayload
from app.models.core import Project
from app.models.report_models import (
    ContentType,
    DisclosureNote,
    NoteStatus,
    SourceTemplate,
)
from app.services.note_section_catalog import (
    filter_template_sections,
    normalize_section_code,
    section_title_for_scope,
)
from app.services.note_guidance_patterns import is_plain_guidance_paragraph
from app.services.note_title_hint import merge_title_hint_guidance
from app.services.parent_company_note_sections import (
    PARENT_PROJECT_MISSING_KEY,
    PARENT_SOURCE_META_KEY,
    ParentScopeCache,
    build_parent_source_meta,
    is_parent_company_section,
    resolve_parent_scope_for_notes,
)
from app.services.parent_company_values import load_parent_company_values
from app.services.note_template_service import NoteTemplateService
from app.services.note_template_merge import merge_templates
from app.services.note_custom_template_service import NoteCustomTemplateService
from app.services.note_validation_engine import PRESET_TO_RULE
from app.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 行标签归一化与 binding 行匹配（公共工具）
# ---------------------------------------------------------------------------

def _normalize_row_label(label: str) -> str:
    """全角空格/多空格 → 单半角空格 → strip。

    解决模板用"合　计"（全角空格）、binding 用"合计"（无空格）的静默失配。
    """
    return label.replace("\u3000", " ").replace("  ", " ").strip()


def _get_binding_row(binding_rows: dict[str, Any], label: str) -> dict | None:
    """按行标签查 binding_rows，先精确匹配再归一化容错。

    返回 binding 行 dict 或 None。不猜测语义差异（如"1-2年"vs"1至2年"）——
    标签文本不同的行保持 manual 兜底。
    """
    row = binding_rows.get(label)
    if row is not None:
        return row
    norm = _normalize_row_label(label)
    for bk, bv in binding_rows.items():
        if _normalize_row_label(bk) == norm:
            return bv
    return None


def binding_cell_unbound(cell: Any) -> bool:
    """单元格没有自动取数来源：没有 binding，或 binding 为 manual 且没有预填值（ADR-5，spec note-pull-followup-closure R5）。

    生成附注时这类格不标 manual、只在 ``_cell_meta`` 记 ``unbound`` —— manual 只表示「用户改过」（编辑器标）；原先标
    manual ⇒ 推送 keep_manual、附注公式与合计回填只写自动格，这些格永远进不来数。重新生成 / 刷新也没有值给它们，
    不拿空值覆盖推送 / 公式 / 人工写入的值（``note_cell_merge`` 与 ``refill_sections`` 按此跳过）。
    """
    if not isinstance(cell, dict) or not cell.get("source"):
        return True
    if (cell.get("mode") or "auto") == "manual" or cell.get("source") == "manual":
        return cell.get("manual_value") in (None, "")
    return False



SEED_DATA_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "note_templates_seed.json"


def _load_seed_data() -> dict:
    """加载附注模版种子数据"""
    with open(SEED_DATA_PATH, encoding="utf-8-sig") as f:
        return json.load(f)


# ── Wave4 Task 5.3：模板 check role → 附注校验 preset 枚举（供 collect_inline_rules_for_note 消费）──
# 中文枚举（seed ``check_roles``）直接透传；英文 formula-gen 键（``check_presets``）仅映射语义
# 明确者，其余跳过（不臆造校验规则）。
_CHECK_ROLE_TO_VALIDATION_PRESET = {
    "balance": "余额",
    "sub_item": "其中项",
    "movement": "宽表",
}
# 白名单 = 校验引擎认得的中文枚举（单一来源 PRESET_TO_RULE；原先另写一份 11 项，缺「期间衔接」，注入时静默丢弃）
_VALID_VALIDATION_PRESETS = frozenset(PRESET_TO_RULE)


def _resolve_check_roles(tmpl: dict) -> list[str]:
    """从模板抽取校验 preset 枚举（中文），供注入 ``table_data._validation_rules``。

    ``check_roles``（seed，中文）优先，回退 ``check_presets``（formula-gen 键，英文）。
    中文枚举透传（须在 _VALID_VALIDATION_PRESETS 内）；英文键经 map 转语义明确者，
    未知键跳过（不臆造）。去重保序。
    """
    raw = tmpl.get("check_roles")
    if not isinstance(raw, list) or not raw:
        raw = tmpl.get("check_presets")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        s = item.strip()
        val = s if s in _VALID_VALIDATION_PRESETS else _CHECK_ROLE_TO_VALIDATION_PRESET.get(s)
        if val and val not in out:
            out.append(val)
    return out


def _fill_tree_fields(note: DisclosureNote, tmpl: dict, taken: set[str] | None) -> None:
    """Task 10：模板树形字段（V019）只补空、不覆盖 —— 旧行回填幂等，转换服务 / 用户已写的不动。

    同项目年度已有行占用该 section_id ⇒ 不补（不制造重复）；占用表取不到（``taken is None``）⇒ 一律不补。
    section_id 只在同一模板内稳定，跨模板匹配仍走 variant matrix 与显式别名（AC-3.1）。
    """
    sid = tmpl.get("section_id")
    if note.section_id or not sid or taken is None or sid in taken:
        return
    note.section_id, note.level, note.parent_section_id = sid, tmpl.get("level"), tmpl.get("parent_section_id")
    if isinstance(tmpl.get("sort_index"), int):
        note.sort_index = tmpl["sort_index"]
    taken.add(sid)


def _append_missing_template_tables(
    existing_td: dict,
    new_td: dict,
) -> None:
    """底稿同步来源的 table_data 不覆盖，但把模板中有而现有数据中缺失的表补进 ``_tables``（结构元数据）。

    按表名（name）判断是否已存在。已有同名表不动，只追加缺失的。
    就地修改 existing_td（调用方已持有 note.table_data 引用）。

    🔴 不写 ``sub_table_data``（spec disclosure-dynamic-rows-from-workpaper R1.1）：已同步章节的显示源是投影，
    原先把模板表（带模板行与 binding 取数值）塞进投影 ⇒ 底稿没产出的表也带着模板骨架行显示出来，
    【测试】安徽 八、21 投资性房地产实测。附注表格只跟随底稿实际产出的表与行。
    """
    from copy import deepcopy

    new_tables = new_td.get("_tables")
    if not isinstance(new_tables, list) or not new_tables:
        return
    old_tables = existing_td.get("_tables")
    if not isinstance(old_tables, list):
        old_tables = []
        existing_td["_tables"] = old_tables

    existing_names = {
        (t.get("name") or "").strip()
        for t in old_tables
        if isinstance(t, dict)
    }

    for tbl in new_tables:
        if not isinstance(tbl, dict):
            continue
        name = (tbl.get("name") or "").strip()
        if not name or name in existing_names:
            continue
        old_tables.append(deepcopy(tbl))
        existing_names.add(name)


def _inject_validation_rules(table_data: dict | None, tmpl: dict) -> None:
    """把模板声明的校验 preset 注入 ``table_data._validation_rules``（Wave4 Task 5.3 补装配）。

    背景（实证断链）：``_build_table_data`` 只返回 ``{headers, rows}``，生成链从不把校验
    preset 写进 note.table_data → ``collect_inline_rules_for_note`` 生产中无 inline 规则可消费。
    此处从模板 ``check_roles``/``check_presets`` 解析枚举并写入 sidecar 键 ``_validation_rules``。

    附加式 + 幂等：仅当解析出非空 preset 且 table_data 尚无 ``_validation_rules`` 时注入；
    只新增一个 sidecar 键，不改既有 headers/rows/_tables（渲染忽略未知键 → 零渲染回归）。
    校验由 ``NoteValidationEngine.collect_inline_rules_for_note`` 在 ``validate_all``
    （按需 ``POST /disclosure-notes/.../validate`` 触发）时消费，不在生成时自动跑。
    """
    if not isinstance(table_data, dict):
        return
    if table_data.get("_validation_rules"):
        return
    presets = _resolve_check_roles(tmpl)
    if presets:
        table_data["_validation_rules"] = presets


def _extract_basic_info(wizard_state: dict | None) -> dict:
    state = wizard_state or {}
    return (
        state.get("steps", {}).get("basic_info", {}).get("data")
        or state.get("basic_info", {}).get("data")
        or {}
    )


# ---------------------------------------------------------------------------
# Markdown 标题转中文序号
# ---------------------------------------------------------------------------

_CN_NUMBERS = ['一', '二', '三', '四', '五', '六', '七', '八', '九', '十',
               '十一', '十二', '十三', '十四', '十五', '十六', '十七', '十八', '十九', '二十']


# 匹配"（表N）"占位模式的正则
_TABLE_SUFFIX_RE = re.compile(r"[（(]表\d+[）)]")

# 匹配编号标题的正则（如 "（1）按账龄披露"、"1. 本期计提"）
_NUMBERED_TITLE_RE = re.compile(
    r"^(?:[（(](\d+)[）)]|(\d+)[.、．])\s*(.+)"
)

_GUIDANCE_KEYWORDS = (
    "应",
    "说明",
    "披露",
    "参考附注",
    "提示",
    "注：",
    "注:",
    "评价",
    "确认",
    "列示",
    "逐项",
)


def is_guidance_paragraph(para: str) -> bool:
    """判定单段是否为高置信度指引文字（生成与存量迁移共用）。"""
    s = (para or "").strip()
    if not s:
        return False
    if is_plain_guidance_paragraph(s):
        return True
    wrapped = (
        (s.startswith("（") and s.endswith("）"))
        or (s.startswith("(") and s.endswith(")"))
        or (s.startswith("【") and s.endswith("】"))
        or (s.startswith("《") and s.endswith("》"))
    )
    if not wrapped:
        return False
    return any(kw in s for kw in _GUIDANCE_KEYWORDS)


def _is_table_title_paragraph(para: str) -> bool:
    """短编号标题类段落（供表名消费，不进正文/指引）。"""
    s = (para or "").strip()
    if not s:
        return False
    if s.startswith("#"):          # markdown 标题：任意长度都算标题行
        return True
    if len(s) > 20:                # 非 # 的短标题才受长度约束
        return False
    return bool(_NUMBERED_TITLE_RE.match(s))


def _paragraph_matches_table_name(para: str, table_names: list[str]) -> bool:
    """段落是否**精确等于**某张表名（去掉 markdown # 前缀后比较）。

    模板 text_sections 常把子表标题写成与 tables[].name 完全一致的**无编号纯文本**
    行（如 应收票据 五、4 的「期末本公司已质押的应收票据」），`_is_table_title_paragraph`
    只认 # / 编号标题会漏判 → 这些标题行漏进可编辑正文。此处用**精确等于**判定
    （保守，不用包含匹配，避免误吞含表名子串的实质正文）。
    """
    s = (para or "").lstrip("#").strip()
    if not s:
        return False
    return any(bool(n) and s == n.strip() for n in table_names)


# 括号配对表：跨段/跨行的多段指引块（如 `【提示：` 起、`…】` 止）需先合并为
# 单一段落，`is_guidance_paragraph`（要求首尾同段成对）才能正确判为指引。
_BRACKET_OPEN_TO_CLOSE = {"【": "】", "（": "）", "(": ")", "《": "》"}
_BRACKET_OPEN_CHARS = tuple(_BRACKET_OPEN_TO_CLOSE.keys())


def _bracket_unbalanced(text: str) -> bool:
    """任一开括号数量多于其对应闭括号 → 该文本内的括号块尚未闭合。"""
    return any(
        text.count(o) > text.count(c) for o, c in _BRACKET_OPEN_TO_CLOSE.items()
    )


def _merge_bracket_blocks(paragraphs: list[str]) -> list[str]:
    """合并被拆成多段/多行的括号指引块（`【提示：` … `…】`）为单一段落。

    仅当某段以开括号（【（(《）起且自身未闭合时才启动合并，持续吸纳后续段落
    直至括号配平；配平后作为一个段落输出。若始终未闭合（模板残缺），退回逐段
    原样输出（不吞并后续正文，保持零回归）。已配平/普通正文段落原样透传。
    """
    merged: list[str] = []
    buf: list[str] = []
    for para in paragraphs:
        if buf:
            buf.append(para)
            if not _bracket_unbalanced("\n".join(buf)):
                merged.append("\n".join(buf))
                buf = []
            continue
        stripped = (para or "").strip()
        if stripped.startswith(_BRACKET_OPEN_CHARS) and _bracket_unbalanced(para):
            buf = [para]
        else:
            merged.append(para)
    if buf:                        # 未闭合：逐段原样输出（不合并、不吞后文）
        merged.extend(buf)
    return merged


def _flatten_paragraphs(
    text_sections: list[str] | None,
    text_template: str | None,
) -> list[str]:
    """将 text_sections（按行）/ text_template（按空行块）拍平为段落列表。"""
    paragraphs: list[str] = []
    for section in text_sections or []:
        for line in section.split("\n"):
            line = line.strip()
            if line:
                paragraphs.append(line)
    if not paragraphs and text_template:
        for block in text_template.split("\n\n"):
            block = block.strip()
            if block:
                paragraphs.append(block)
    return paragraphs


def _match_title_to_table_idx(
    title: str,
    table_names: list[str],
    fallback: int,
) -> int | None:
    """把一行标题映射到 table 索引（四级匹配）。

    1. 精确匹配 table name
    2. 编号标题 `（N）xxx` → idx N-1
    3. 包含匹配（标题包含表名 或 表名包含标题）
    4. 兜底：游标 +1（越界则返回 None）
    """
    clean = title.lstrip("#").strip()
    # 1. 精确匹配
    for i, n in enumerate(table_names):
        if n and clean == n:
            return i
    # 2. 编号匹配 （N）xxx / N. xxx → idx N-1
    m = _NUMBERED_TITLE_RE.match(clean)
    if m:
        num = int(m.group(1) or m.group(2))
        if 1 <= num <= len(table_names):
            return num - 1
    # 3. 包含匹配
    for i, n in enumerate(table_names):
        if n and (clean in n or n in clean):
            return i
    # 4. 兜底：游标 +1
    nxt = fallback + 1
    return nxt if nxt < len(table_names) else None


def classify_template_content(
    text_sections: list[str] | None,
    text_template: str | None,
    tables: list[dict] | None = None,
) -> tuple[str | None, str | None, dict[int, str]]:
    """将模板 text_sections/text_template 分流为三类。

    返回 (substantive_text, section_guidance_text, per_table_guidance)：
    - substantive_text: 实质正文（合并）→ text_content
    - section_guidance_text: 无法归属到具体表 / 单表场景的通用提示 → guidance_text
    - per_table_guidance: {table_idx: guidance_str} → _tables[idx].guidance

    游标算法：遍历段落，标题行推进游标（标题行本身丢弃），多表场景下
    指引段落归属到当前游标对应的表；单表/无表场景指引归章节级。

    表标题行只在本章**有表**时才是表标题：无表章节的 ``#`` 小标题 / 短编号行是正文
    （第 25 组：首版无表也丢，国企「十三、1」少了「2.经济利益流出不确定性的说明。」）。

    向后兼容：旧调用方不传 tables → per_table_guidance={}，所有指引归
    section_guidance（行为同旧）。
    """
    paragraphs = _merge_bracket_blocks(_flatten_paragraphs(text_sections, text_template))
    table_names = [(t.get("name") or "").strip() for t in (tables or [])]
    multi_table = len(table_names) > 1

    substantive_parts: list[str] = []
    section_guidance_parts: list[str] = []
    per_table_guidance: dict[int, list[str]] = {}
    current_idx = 0

    for para in paragraphs:
        if is_guidance_paragraph(para):
            if multi_table:
                per_table_guidance.setdefault(current_idx, []).append(para)
            else:
                section_guidance_parts.append(para)
            continue
        if table_names and (_is_table_title_paragraph(para) or _paragraph_matches_table_name(para, table_names)):
            # 标题行：推进游标到匹配的 table_idx（标题行本身不进任何输出）
            # 含两类：① # / 编号标题（_is_table_title_paragraph）
            #        ② 与 tables[].name 精确相等的无编号纯文本标题（_paragraph_matches_table_name）
            if multi_table:
                idx = _match_title_to_table_idx(para, table_names, current_idx)
                if idx is not None:
                    current_idx = idx
            continue
        # 正文
        substantive_parts.append(para)

    substantive = "\n\n".join(substantive_parts) if substantive_parts else None
    section_guidance = (
        "\n\n".join(section_guidance_parts) if section_guidance_parts else None
    )
    table_guidance = {i: "\n\n".join(v) for i, v in per_table_guidance.items() if v}
    return substantive, section_guidance, table_guidance


def identify_guidance(text_content: str) -> tuple[str, str] | None:
    """存量拆分：按段落识别指引；无法可靠识别时返回 None。

    ⚠ 往返语义：拆分按 `\\n\\n` 分两桶后各自 join，**不保留指引段在正文中的原始
    交错位置**。即 `指引A\\n\\n正文B\\n\\n指引C` → guidance=`指引A\\n\\n指引C`、
    remaining=`正文B`，原排版顺序丢失。Property 6 的"往返一致"仅指字符集不丢失，
    **不可**用 `guidance + remaining` 还原原始排版；真正还原只能靠备份表 rollback。
    """
    if not text_content or not str(text_content).strip():
        return None
    segments = _merge_bracket_blocks(text_content.split("\n\n"))
    guidance_segments: list[str] = []
    remaining_segments: list[str] = []
    any_hit = False
    for seg in segments:
        if is_guidance_paragraph(seg.strip()):
            guidance_segments.append(seg)
            any_hit = True
        else:
            remaining_segments.append(seg)
    if not any_hit:
        return None
    guidance = "\n\n".join(guidance_segments)
    remaining = "\n\n".join(remaining_segments)
    return guidance, remaining


def _infer_table_names_from_text(
    built_tables: list[dict],
    text_sections: list[str] | None,
) -> None:
    """动态提取表格标题：name 为空或占位时，从 text_sections 按序号匹配。

    逻辑：
    1. 收集所有 name 需要修复的表格索引
    2. 从 text_sections 中解析编号标题（如 "（1）按账龄披露应收账款"）
    3. 按序号对应回填 built_tables[N].name

    也支持无编号场景：text_sections 中的短标题（≤20字、非空、非指引）按出现顺序对应表格。
    """
    if not built_tables:
        return

    # 收集需要修复 name 的表格索引
    needs_fix: list[int] = []
    for i, tbl in enumerate(built_tables):
        name = (tbl.get("name") or "").strip()
        if not name or _TABLE_SUFFIX_RE.search(name):
            needs_fix.append(i)

    if not needs_fix:
        return

    # 从 text_sections 提取编号标题
    numbered_titles: dict[int, str] = {}  # 1-based index → title
    sequential_titles: list[str] = []  # 非编号的短标题按顺序

    sections_text = text_sections or []
    for section in sections_text:
        for line in section.split("\n"):
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("【"):
                continue
            m = _NUMBERED_TITLE_RE.match(line)
            if m:
                idx = int(m.group(1) or m.group(2))
                title = m.group(3).strip()
                if title and len(title) <= 30:
                    numbered_titles[idx] = title
            elif len(line) <= 20 and not line.startswith("（") and not line.startswith("注"):
                # 短标题候选（非指引、非注释）
                sequential_titles.append(line)

    # 回填策略 1：按编号匹配（"（1）xxx" → 表1, "（2）xxx" → 表2）
    for i in needs_fix:
        idx_1based = i + 1
        if idx_1based in numbered_titles:
            built_tables[i]["name"] = numbered_titles[idx_1based]

    # 回填策略 2：对仍无名称的表格，按 sequential_titles 顺序对应
    remaining = [i for i in needs_fix if not (built_tables[i].get("name") or "").strip() or _TABLE_SUFFIX_RE.search(built_tables[i].get("name", ""))]
    for j, i in enumerate(remaining):
        if j < len(sequential_titles):
            built_tables[i]["name"] = sequential_titles[j]


# seed 模板上声明的列元数据键：需透传到生成的 table_data 才能渲染两级表头
_SEED_COLUMN_META_KEYS = ("columns", "_column_groups")


def _carry_seed_table_guidance(seed_tables: list[dict], built_tables: list[dict]) -> None:
    """把 seed 表显式声明的 ``guidance``（TAB 页签编制提示）写回生成的 table_data。

    与 ``per_table_guidance``（从 ``text_sections`` 按游标推断）的关系：
    seed 上**显式声明**的 guidance 优先——它是人工按源模板红字 / 15号文条款 / 勾稽关系
    撰写的，比按段落游标推断更准确。未声明 guidance 的表保持推断结果不变
    （当前仅 K1 其他应收款 §五、8 / §八、9 显式声明，其余章节零影响）。

    spec: k1-other-receivable-disclosure-alignment R4.3 / R5.4
    """
    for i, seed in enumerate(seed_tables):
        if i >= len(built_tables) or not isinstance(seed, dict):
            continue
        g = seed.get("guidance")
        if isinstance(g, str) and g.strip():
            built_tables[i]["guidance"] = g


def _carry_seed_column_meta(seed: dict, built: dict) -> None:
    """把 seed 表的列元数据（``columns`` / ``_column_groups``）透传到生成的 table_data。

    ``_build_table_data`` 只产出 ``{headers, rows}``，会丢弃 seed 上声明的两级表头
    元数据，导致模板生成（非底稿同步）的附注渲染成扁平表头。此处按需补写。

    幂等 + 零影响：
    - seed 未声明 / 声明为空 / 类型非法（非 list） → 不写任何键
    - ``built`` 已有同名键（如底稿投影已填）→ 不覆盖

    消费方：``DisclosureEditor.activeTableColumns``（嵌套 el-table-column）与
    ``note_word_exporter._build_two_level_header_rows``（fill_multi_header）。

    spec: f2-inventory-disclosure-template-alignment R5 / Property 9
    """
    if not isinstance(seed, dict) or not isinstance(built, dict):
        return
    for key in _SEED_COLUMN_META_KEYS:
        val = seed.get(key)
        if not isinstance(val, list) or not val:
            continue
        if key in built:
            continue
        built[key] = val


def _convert_md_headings_to_numbered(text: str) -> str:
    """将模板中的 ## / ### markdown 标题转为中文序号格式。

    ## 标题  → （一）标题、（二）标题 ...
    ### 标题 → 1. 标题、2. 标题 ...（在每个 ## 下重新计数）
    """
    import re
    lines = text.split('\n')
    result = []
    h2_counter = 0
    h3_counter = 0
    for line in lines:
        m2 = re.match(r'^##\s+(.+)$', line)
        m3 = re.match(r'^###\s+(.+)$', line)
        if m2:
            h2_counter += 1
            h3_counter = 0  # 重置三级计数
            label = _CN_NUMBERS[h2_counter - 1] if h2_counter <= len(_CN_NUMBERS) else str(h2_counter)
            result.append(f'（{label}）{m2.group(1)}')
        elif m3:
            h3_counter += 1
            result.append(f'{h3_counter}. {m3.group(1)}')
        else:
            result.append(line)
    return '\n'.join(result)


# ---------------------------------------------------------------------------
# refill_sections 数据类
# ---------------------------------------------------------------------------

@dataclass
class CellRefillRecord:
    """单元格重算变更记录"""
    section: str          # note_section
    row_index: int
    col_index: int
    old_value: Any
    new_value: Any


@dataclass
class RefillReport:
    """refill_sections 返回的重算报告。

    ``sections_recomputed`` 保留旧 API 名称；``recomputed_sections`` 是新契约的
    语义别名，值不变但完整计算成功的章节也会进入该集合。
    """
    requested_sections: list[str] = field(default_factory=list)
    sections_recomputed: list[str] = field(default_factory=list)
    changed_sections: list[str] = field(default_factory=list)
    failed_sections: list[str] = field(default_factory=list)
    cleared_sections: list[str] = field(default_factory=list)
    text_only_sections: list[str] = field(default_factory=list)
    no_source_sections: list[str] = field(default_factory=list)  # 无可自动计算的格；不算重算成功，清过期由 finalize 定
    cells_updated: int = 0
    records: list[CellRefillRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    error_details: list[dict[str, str]] = field(default_factory=list)
    #: 写入归属被拒的格（spec formula-writer-ownership-and-stale design §13）
    blocked_writes: list[dict[str, Any]] = field(default_factory=list)

    @property
    def recomputed_sections(self) -> list[str]:
        """新契约名称，兼容旧调用方继续使用 sections_recomputed。"""
        return self.sections_recomputed


class DisclosureEngine:
    """附注生成引擎"""

    def __init__(self, db: AsyncSession):
        self.db = db
        #: 生成 / 报表更新合并时写入归属被拒的格（spec formula-writer-ownership-and-stale design §13）
        self.blocked_writes: list[dict[str, Any]] = []
        self._wp_cache: dict = {}
        self._wp_account_cache: dict = {}
        self._tb_cache: dict = {}
        self._wp_fine_cache: dict = {}  # 底稿精细化明细行缓存
        # 母公司章取数上下文（Task 12/13）：母公司章的 binding 取数须指向
        # **同代码同年度 standalone 兄弟项目**而非合并项目自身。惰性构造，
        # 非合并项目 / 未命中母公司章时全程不查库（零回归支点）。
        self._parent_scope_cache: ParentScopeCache | None = None
        # update_note 的跨会话 CAS / 无变化去噪（2026-11-26）：路由读这两个字段
        # 决定是否发 NOTE_SECTION_SAVED、把新摘要写进响应。
        self._last_update_changed: bool | None = None
        self._last_update_digest: str | None = None

    async def _load_note_by_id(self, note_id: UUID) -> DisclosureNote | None:
        """按 id 读当前附注（活跃行）；CAS 与无变化判定共用。"""
        result = await self.db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.id == note_id,
                DisclosureNote.is_deleted == sa.false(),
            )
        )
        return result.scalar_one_or_none()

    # ------------------------------------------------------------------
    # 母公司章取数上下文（Task 12/13）
    # ------------------------------------------------------------------
    async def _parent_scope(self, project_id: UUID, year: int) -> ParentScopeCache:
        """惰性解析并缓存母公司口径（每个 engine 实例只查一次库）。

        判定与取数**完全由 `parent_company_scope` helper 承担**，本层不重写
        `(company_code, audit_year, report_scope)` 三条件（Property 20 的
        源码级守卫按此断言）。
        """
        cached = getattr(self, "_parent_scope_cache", None)
        if cached is not None and cached.matches(project_id, year):
            return cached
        scope = await resolve_parent_scope_for_notes(self.db, project_id, year)
        self._parent_scope_cache = scope
        return scope

    async def _build_resolver_ctx(
        self,
        project_id: UUID,
        year: int,
        section_number: str | None,
        **extra: Any,
    ) -> dict[str, Any]:
        """构造 resolver ctx；母公司章切换到母公司单体项目的 `_tb_cache`。

        非母公司章 / 非合并项目 → 与改造前逐键等价（零回归支点，
        `test_parent_company_note_sourcing` 有 characterization 断言）。

        母公司章命中且兄弟项目存在 → `project_id` 与 `_tb_cache` 双双换成母公司
        单体项目的，并附 `_parent_source_meta` 供载荷溯源（Task 13）。
        兄弟项目缺失 → 不改 `project_id`，但 `_tb_cache` 置空 dict 并标
        `parent_project_missing`：**留空而非取合并数**（需求 8.4，取到合并数
        比取不到更坏 —— 母公司章会静默显示合并口径金额）。
        """
        ctx: dict[str, Any] = {
            "project_id": project_id,
            "year": year,
            "db": self.db,
            "_tb_cache": getattr(self, "_tb_cache", None) or {},
            "_wp_cache": getattr(self, "_wp_cache", None) or {},
            "_prior_notes_cache": getattr(self, "_prior_notes_cache", None) or {},
        }
        if section_number is not None:
            ctx["section_number"] = section_number
        ctx.update(extra)

        if not is_parent_company_section(section_number):
            return ctx

        try:
            scope = await self._parent_scope(project_id, year)
        except Exception as err:  # pragma: no cover - defensive
            # fail-open：母公司口径解析失败不阻断整份附注生成，但**必须留空**
            # 而不是回落合并数（否则母公司章静默显示合并口径）。
            logger.warning(
                "母公司口径解析失败（project=%s year=%s section=%s）：%s；"
                "该章节取数留空",
                project_id, year, section_number, err,
            )
            ctx["_tb_cache"] = {}
            ctx[PARENT_PROJECT_MISSING_KEY] = True
            return ctx

        if scope.resolution_failed:
            # 🔴 「口径解析本身失败」与「确定不是合并项目」必须是两态：
            # 前者是「不知道该取哪个项目」⇒ 必须留空；后者是「确定不是合并项目」
            # ⇒ 按原路径取数。两者合并处理会让 DB 抖动时母公司章静默显示
            # **合并口径金额**（错数，比取不到更坏）。
            logger.warning(
                "母公司口径解析失败（project=%s year=%s section=%s）：该章节取数留空",
                project_id, year, section_number,
            )
            ctx["_tb_cache"] = {}
            ctx[PARENT_PROJECT_MISSING_KEY] = True
            return ctx

        if not scope.is_consolidated:
            # 非合并项目：母公司章按 scope='consolidated_only' 本不该出现在
            # 单体项目的附注里（`filter_template_sections` 已过滤）；真到了
            # 这里说明是存量数据，按原路径取数不改行为。
            return ctx

        if scope.parent_project_id is None:
            logger.info(
                "母公司章 %s 取数留空：项目 %s 尚未建母公司单体（合法状态）",
                section_number, project_id,
            )
            ctx["_tb_cache"] = {}
            ctx[PARENT_PROJECT_MISSING_KEY] = True
            return ctx

        ctx["project_id"] = scope.parent_project_id
        if scope.has_branches:
            ctx["_tb_cache"] = await self._parent_aggregate_tb_cache(project_id, year, scope)
        else:
            # P13：无直属分公司严格保留原 standalone 查询路径与载荷形态
            ctx["_tb_cache"] = await self._parent_tb_cache(scope.parent_project_id, year)
        ctx[PARENT_SOURCE_META_KEY] = build_parent_source_meta(scope)
        return ctx

    @staticmethod
    def _attach_parent_source_meta(
        table_data: Any, ctx: dict[str, Any] | None
    ) -> Any:
        """把 ctx 里的母公司取数溯源落进 table_data 并**返回该 table_data**（Task 13）。

        非母公司章 → ctx 无这两个键 ⇒ **空操作**（零回归支点：改造前后 table_data
        逐键相同）。母公司章 → 落 ``_parent_company_source``（三项溯源）或
        ``parent_project_missing``（前端显示「本项目未建母公司单体」灰态）。

        🔴 只落在**表级** dict 上，不动 ``rows`` —— 母公司章的 rows 由结构任务
        （Task 4~7）拥有，本任务不得改行结构。

        🔴 两条签名约定（勿"精简"回去，各对应一个已实测的 P0）：

        1. **必须返回 ``table_data``**。legacy 路径写的是
           ``return self._attach_parent_source_meta({...}, parent_ctx)``；返回
           ``None`` 会让 ``_build_table_data`` 对**每一张**无 binding 的表返回
           ``None`` ⇒ 整章表格凭空消失，而 ``get_diagnostics`` 与既有测试全绿。
        2. **``ctx`` 允许为 ``None``**。legacy 路径在非母公司章时 ``parent_ctx``
           就是 ``None``；不容忍会抛 ``AttributeError: 'NoneType' has no
           attribute 'get'`` ⇒ 所有 legacy 表构建整体崩溃（已实测复现）。
        """
        if not isinstance(table_data, dict) or not ctx:
            return table_data
        meta = ctx.get(PARENT_SOURCE_META_KEY)
        if isinstance(meta, dict) and meta:
            table_data[PARENT_SOURCE_META_KEY] = meta
        if ctx.get(PARENT_PROJECT_MISSING_KEY):
            table_data[PARENT_PROJECT_MISSING_KEY] = True
        return table_data

    async def _parent_tb_cache(self, parent_project_id: UUID, year: int) -> dict:
        """母公司单体项目的 `trial_balance` 缓存（结构与 `_tb_cache` 逐键一致）。

        复用 `_preload_data_for_notes` 的同一投影口径（按 `standard_account_code`
        与 `account_name` 双键索引、三个字段 audited/unadjusted/opening），
        避免两套取数口径漂移。
        """
        cached = getattr(self, "_parent_tb_cache_store", None)
        key = (parent_project_id, year)
        if isinstance(cached, dict) and key in cached:
            return cached[key]

        tb: dict[str, dict] = {}
        try:
            result = await self.db.execute(
                sa.select(TrialBalance).where(
                    TrialBalance.project_id == parent_project_id,
                    TrialBalance.year == year,
                    TrialBalance.is_deleted == sa.false(),
                )
            )
            for row in result.scalars().all():
                code = row.standard_account_code or row.account_code or ""
                name = row.account_name or row.standard_account_name or ""
                entry = {
                    "audited": float(row.audited_amount or 0),
                    "unadjusted": float(row.unadjusted_amount or 0),
                    "opening": float(row.opening_balance or 0),
                }
                if name:
                    tb[name] = entry
                if code:
                    tb[code] = entry
        except Exception as err:
            logger.warning(
                "母公司单体项目 %s 的 trial_balance 预加载失败：%s；该章节取数留空",
                parent_project_id, err,
            )
            try:
                await self.db.rollback()
            except Exception:
                pass
            tb = {}

        if not isinstance(cached, dict):
            cached = {}
            self._parent_tb_cache_store = cached
        cached[key] = tb
        return tb

    async def _parent_aggregate_tb_cache(
        self, project_id: UUID, year: int, scope: ParentScopeCache
    ) -> dict:
        """有分公司时的母公司章缓存。

        审定数取精确 parent 汇总节点的 ``consolidated``（本部+分公司+已审批母分差额）；
        未审数/期初数只取 parent 子树数据叶子之和，不叠加差额。代码键与名称键仍保持
        `_parent_tb_cache` 的旧形状，resolver 无需另建管道。
        """
        store = getattr(self, "_parent_aggregate_tb_cache_store", None)
        key = (project_id, year, scope.parent_node_key)
        if isinstance(store, dict) and key in store:
            return store[key]

        tb: dict[str, dict] = {}
        try:
            if scope.parent_context is None:
                raise LookupError("母公司汇总上下文缺失")
            values = await load_parent_company_values(
                self.db, project_id, year, scope.parent_context
            )
            for code in sorted(set(values.audited) | set(values.unadjusted) | set(values.opening)):
                entry = {
                    "audited": float(values.audited.get(code, 0)),
                    "unadjusted": float(values.unadjusted.get(code, 0)),
                    "opening": float(values.opening.get(code, 0)),
                }
                tb[code] = entry
                name = values.names.get(code)
                if name:
                    tb[name] = entry
        except Exception as err:
            logger.warning(
                "母公司汇总节点 %s 的金额预加载失败：%s；该章节取数留空",
                scope.parent_node_key,
                err,
            )
            try:
                await self.db.rollback()
            except Exception:
                pass
            tb = {}

        if not isinstance(store, dict):
            store = {}
            self._parent_aggregate_tb_cache_store = store
        store[key] = tb
        return tb

    async def _get_project_basic_info(self, project_id: UUID) -> dict:
        # 🔴 只取 `wizard_state`（加主键），不做全列 ORM 投影：ORM 声明的列可以领先于库
        #    （2026-11-01 实测共享库缺 `projects.amount_unit`、V250 未落库；11-03 他人迁库后已有，
        #    机理仍在），全列 SELECT 会 `UndefinedColumnError` ⇒ 本函数整体失败，而调用方的 fail-open 只会把它变成
        #    「静默退化 + 事务 aborted」。`load_only` 保留 ORM 实体，下面对 `wizard_state`
        #    的回写与 flush 行为不变（UPDATE 只写该列）。
        result = await self.db.execute(
            sa.select(Project)
            .options(orm.load_only(Project.wizard_state))
            .where(
                Project.id == project_id,
                Project.is_deleted == sa.false(),
            )
        )
        project = result.scalar_one_or_none()
        if project is None:
            return {}

        template_service = NoteTemplateService()
        wizard_state, _, changed = template_service.backfill_locked_template_snapshot(project.wizard_state)
        if changed:
            project.wizard_state = wizard_state
            await self.db.flush()
        return _extract_basic_info(project.wizard_state)

    async def _get_custom_template_sections(self, project_id: UUID) -> list[dict]:
        basic_info = await self._get_project_basic_info(project_id)
        template_service = NoteTemplateService()
        locked_snapshot = template_service.get_locked_template_snapshot(basic_info)
        if locked_snapshot is not None:
            return locked_snapshot.get("sections", [])

        template_id = basic_info.get("custom_template_id")
        if not template_id:
            logger.warning("project %s has no custom_template_id in wizard_state", project_id)
            raise HTTPException(status_code=400, detail="当前项目未绑定有效的自定义附注模板，请先在项目基本信息中选择")

        template = template_service.get_template(template_id)
        if template is None:
            logger.warning("custom note template %s not found for project %s", template_id, project_id)
            raise HTTPException(status_code=400, detail="当前项目绑定的自定义附注模板不存在或已失效，请重新选择")
        return template.get("sections", [])

    async def _load_templates(
        self,
        project_id: UUID,
        template_type: str,
        report_scope: str | None = None,
    ) -> list[dict]:
        if report_scope is None:
            basic_info = await self._get_project_basic_info(project_id)
            report_scope = basic_info.get("report_scope")

        if template_type == "custom":
            sections = await self._get_custom_template_sections(project_id)
            return [
                {
                    "note_section": section.get("section_number", f"五、{idx + 1}"),
                    "section_title": section.get("section_title", ""),
                    "account_name": section.get("account_name") or section.get("section_title", ""),
                    "content_type": section.get("content_type")
                    or (
                        "mixed"
                        if section.get("table_template") and section.get("text_template")
                        else "table"
                        if section.get("table_template")
                        else "text"
                    ),
                    "sort_order": idx * 10,
                    "table_template": section.get("table_template") or {},
                    "text_template": section.get("text_template"),
                }
                for idx, section in enumerate(sections)
            ]

        # 从国企版/上市版完整模板文件加载
        if template_type == "listed":
            tpl_path = Path(__file__).resolve().parent.parent.parent / "data" / "note_template_listed.json"
        else:
            tpl_path = Path(__file__).resolve().parent.parent.parent / "data" / "note_template_soe.json"

        try:
            with open(tpl_path, encoding="utf-8-sig") as f:
                tpl_data = json.load(f)
            baseline_sections = tpl_data.get("sections", [])
        except Exception:
            # 降级到旧种子数据
            seed = _load_seed_data()
            sections_raw = seed.get("account_mapping_template", [])
            return sections_raw

        # D3：合并项目级自定义模板（custom 覆盖 baseline，新增按 sort_order 插入）
        # 仅对 soe / listed 生效；template_type == "custom" 走另一机制（上方 NoteTemplateService）
        custom_sections: list[dict] = []
        try:
            custom_svc = NoteCustomTemplateService(self.db)
            custom_payload = await custom_svc.load_custom_template(project_id)
            if custom_payload:
                cs = custom_payload.get("sections")
                if isinstance(cs, list):
                    custom_sections = cs
        except Exception as err:  # pragma: no cover - graceful
            logger.warning(
                "load custom note template failed for project %s: %s; "
                "falling back to baseline only",
                project_id, err,
            )
            custom_sections = []

        sections = merge_templates(baseline_sections, custom_sections)
        sections = filter_template_sections(sections, report_scope)

        return [
            {
                "note_section": normalize_section_code(
                    s.get("section_number", f"五、{idx + 1}"),
                    template_type=template_type,
                ),
                "section_title": section_title_for_scope(s, report_scope),
                "title_hint": s.get("title_hint") if isinstance(s.get("title_hint"), str) else None,
                "account_name": (
                    section_title_for_scope(s, report_scope)
                    if not s.get("account_name") or s.get("account_name") == s.get("section_title")
                    else s.get("account_name")
                ),
                "content_type": s.get("content_type", "table"),
                "sort_order": s.get("sort_order") if isinstance(s.get("sort_order"), (int, float)) else idx * 10,
                "table_template": s.get("table_template") or {},
                "tables": s.get("tables", []),
                "text_template": s.get("text_template"),
                "text_sections": s.get("text_sections", []),
                "check_presets": s.get("check_presets", []),
                "wide_table_presets": s.get("wide_table_presets", []),
                "scope": s.get("scope", "both"),
                "_custom": s.get("_custom", False),
                # Task 10：模板树形字段透传（V019 列）。section_id 只在同一模板内稳定，跨模板仍走显式映射
                "section_id": s.get("section_id"),
                "level": s.get("level"),
                "parent_section_id": s.get("parent_section_id"),
                "sort_index": s.get("sort_index"),
            }
            for idx, s in enumerate(sections)
        ]

    async def _get_active_template_type(self, project_id: UUID) -> str:
        from app.services.note_template_type_resolver import normalize_active_note_template_type
        basic_info = await self._get_project_basic_info(project_id)
        return normalize_active_note_template_type(basic_info.get("template_type"))

    @staticmethod
    def _persist_source_template(template_type: str) -> SourceTemplate | None:
        if template_type == SourceTemplate.soe.value:
            return SourceTemplate.soe
        if template_type == SourceTemplate.listed.value:
            return SourceTemplate.listed
        return None

    # ------------------------------------------------------------------
    # 构建附注表格数据
    # ------------------------------------------------------------------
    async def _preload_data_for_notes(self, project_id: UUID, year: int):
        """预加载底稿和试算表数据到缓存，避免 generate_notes 中165次重复查询"""
        from app.models.workpaper_models import WorkingPaper, WpIndex

        # 底稿数据（汇总 + 精细化明细行）
        # 使用 JOIN 一次查完 WorkingPaper + WpIndex，消除原来的 N+1 查询
        # 只 SELECT 需要的字段，减少数据传输量
        try:
            wp_result = await self.db.execute(
                sa.select(
                    WorkingPaper.parsed_data,
                    WpIndex.wp_code,
                    WpIndex.wp_name,
                )
                .join(WpIndex, WorkingPaper.wp_index_id == WpIndex.id)
                .where(
                    WorkingPaper.project_id == project_id,
                    WorkingPaper.is_deleted == sa.false(),
                    WorkingPaper.parsed_data.isnot(None),
                )
            )
            for parsed_data, wp_code, _wp_name in wp_result.all():
                if not wp_code:
                    continue
                pd = parsed_data or {}
                audited = pd.get("audited_amount")
                unadjusted = pd.get("unadjusted_amount")
                if audited is not None or unadjusted is not None:
                    self._wp_cache[wp_code] = {
                        "audited": float(audited) if audited is not None else None,
                        "unadjusted": float(unadjusted) if unadjusted is not None else None,
                        "opening": None,
                    }
                # 缓存精细化提取的明细行（fine_summary 中的 detail rows）
                fine_summary = pd.get("fine_summary", {})
                if fine_summary:
                    self._wp_fine_cache[wp_code] = fine_summary
        except Exception as _wp_err:
            logger.warning("preload wp data failed: %s", _wp_err)
            try:
                await self.db.rollback()
            except Exception:
                pass

        # 底稿→科目映射
        try:
            mapping_file = Path(__file__).parent.parent.parent / "data" / "wp_account_mapping.json"
            if mapping_file.exists():
                with open(mapping_file, "r", encoding="utf-8-sig") as f:
                    mappings = json.load(f).get("mappings", [])
                for m in mappings:
                    self._wp_account_cache[m.get("wp_code", "")] = m.get("account_name", "")
        except Exception:
            pass

        # 试算表数据
        try:
            result = await self.db.execute(
                sa.select(TrialBalance).where(
                    TrialBalance.project_id == project_id,
                    TrialBalance.year == year,
                    TrialBalance.is_deleted == sa.false(),
                )
            )
            for tb in result.scalars().all():
                code = tb.standard_account_code or tb.account_code or ""
                name = tb.account_name or tb.standard_account_name or ""
                entry = {
                    "audited": float(tb.audited_amount or 0),
                    "unadjusted": float(tb.unadjusted_amount or 0),
                    "opening": float(tb.opening_balance or 0),
                }
                self._tb_cache[name] = entry
                if code:
                    self._tb_cache[code] = entry
        except Exception as _tb_err:
            self._tb_cache = {}
            logger.warning("preload tb data failed: %s", _tb_err)
            try:
                await self.db.rollback()
            except Exception:
                pass
        # 预加载上年附注（避免 generate_notes 循环中 165 次逐章节查询）。
        # 缓存结构扩为 {note_section: {"text": str|None, "table": dict|None}}，
        # 供 resolve_prior_year_note 的 value 模式做单元格级反查（Wave1 Task2.3）。
        # text 读取路径（generate_notes 优先级1）兼容 dict + 旧扁平字符串。
        try:
            prior_notes_result = await self.db.execute(
                sa.select(
                    DisclosureNote.note_section,
                    DisclosureNote.text_content,
                    DisclosureNote.table_data,
                ).where(
                    DisclosureNote.project_id == project_id,
                    DisclosureNote.year == year - 1,
                    DisclosureNote.is_deleted == sa.false(),
                    sa.or_(
                        DisclosureNote.text_content.isnot(None),
                        DisclosureNote.table_data.isnot(None),
                    ),
                )
            )
            prior_cache: dict[str, Any] = {}
            for row in prior_notes_result.fetchall():
                text = (
                    row.text_content
                    if (row.text_content and len(row.text_content) > 20)
                    else None
                )
                table = row.table_data if isinstance(row.table_data, dict) else None
                if text is None and table is None:
                    continue
                prior_cache[row.note_section] = {"text": text, "table": table}
            self._prior_notes_cache = prior_cache
        except Exception as _pn_err:
            logger.warning("preload prior notes failed: %s", _pn_err)
            self._prior_notes_cache = {}

    async def _build_table_data(
        self,
        project_id: UUID,
        year: int,
        table_template: dict,
        *,
        section_number: str | None = None,
        table_index: int = 0,
    ) -> dict | None:
        """从模板构建 table_data，动态提取底稿明细行。

        设计原则：
        - 表格结构（表头、合计行位置、列含义）来自模板
        - 明细行数据从底稿 parsed_data.fine_summary 动态提取
        - 降级：底稿无数据时从试算表取数，再降级用模板预设行
        - 合计行自动求和
        - 单元格模式：auto（自动提数）/ manual（手动锁定）/ locked（公式锁定）

        取数优先级：底稿fine_summary明细行 > 底稿audited_amount > 试算表 > 模板预设行

        Sprint 1 Task 1.3 binding 分支（向后兼容）：
        - 当传入 ``section_number`` 且 binding 加载器命中 → 走新路径
          ``_build_with_binding``（按 binding 字段 7 source 解析器取数）
        - ``table_index`` 是章节内 0-based 表序；越界时不借用首表，直接走 legacy
        - 未命中 / 不传 section_number → 走原 legacy 路径不变（不污染老代码）
        """
        # ── Sprint 1 Task 1.3 binding 分支 ─────────────────────────
        if section_number:
            try:
                from app.services.note_template_bindings_loader import (
                    get_binding_for_table,
                )
                table_binding = get_binding_for_table(section_number, table_index)
            except Exception as _bl_err:
                logger.warning(
                    "binding loader failed for %s table %s: %s; "
                    "falling back to legacy path",
                    section_number, table_index, _bl_err,
                )
                table_binding = None
            if table_binding:
                try:
                    return await self._build_with_binding(
                        project_id, year, section_number,
                        table_template, table_binding,
                        table_index=table_index,
                    )
                except Exception as _bind_err:
                    logger.warning(
                        "_build_with_binding failed for %s table %s: %s; "
                        "falling back to legacy path",
                        section_number, table_index, _bind_err,
                    )
        # ── 原 legacy 路径（不修改）───────────────────────────────
        if not table_template:
            return None

        headers = table_template.get("headers", ["项目", "期末余额", "期初余额"])
        template_rows = table_template.get("rows", [])
        if not template_rows:
            result = {"headers": headers, "rows": []}
            _carry_seed_column_meta(table_template, result)
            return result

        # 使用预加载缓存
        wp_data = getattr(self, '_wp_cache', None) or {}
        wp_account_map = getattr(self, '_wp_account_cache', None) or {}
        tb_map = getattr(self, '_tb_cache', None) or {}

        # ── Task 12/13：母公司章的 legacy 路径同样须换取数源 ──────────────
        # 🔴 母公司章 7 个子节里只有 5 个命中 binding（营业收入与营业成本 / 投资收益 /
        # 现金流量表补充资料 三者无 binding 条目），它们走的正是本 legacy 路径直读
        # `self._tb_cache` = 合并项目的试算表 ⇒ 只接 binding 路径会让这几节**静默显示
        # 合并口径金额**（错数，比取不到更坏）。
        parent_ctx: dict[str, Any] | None = None
        if is_parent_company_section(section_number):
            parent_ctx = await self._build_resolver_ctx(project_id, year, section_number)
            tb_map = parent_ctx.get("_tb_cache") or {}
            # 底稿缓存也一并清空：`_wp_cache` 里是**合并项目**的底稿审定数，
            # 留着会让母公司章优先取到合并口径（legacy 路径底稿优先于试算表）。
            wp_data = {}
        # 底稿精细化提取结果缓存（detail rows）
        wp_fine_cache = getattr(self, '_wp_fine_cache', None) or {}
        if parent_ctx is not None:
            # 同理：`_wp_fine_cache` 是合并项目底稿的 fine_summary 明细行，
            # 留着会让母公司章的动态明细行显示合并口径明细。
            wp_fine_cache = {}

        # 构建底稿数据按科目名索引
        wp_by_account: dict[str, dict] = {}
        for wp_code, data in wp_data.items():
            account_name = wp_account_map.get(wp_code, "")
            if account_name:
                wp_by_account[account_name] = data

        # 查找关联的底稿精细化数据（detail rows）
        # 通过附注科目名 → wp_account_map 反向查找底稿编码 → fine_cache
        wp_code_for_note = table_template.get("wp_code", "")
        if not wp_code_for_note:
            # 反向查找：从 wp_account_map 中找到科目名对应的 wp_code
            note_account = table_template.get("account_name", "")
            for wc, acct_name in (getattr(self, '_wp_account_cache', None) or {}).items():
                if acct_name == note_account:
                    wp_code_for_note = wc
                    break
        fine_detail_rows = []
        if wp_code_for_note and wp_code_for_note in wp_fine_cache:
            fine_data = wp_fine_cache[wp_code_for_note]
            # fine_data 结构：{"closing_audited": ..., "rows": {"detail_0": {...}, "total": {...}}}
            fine_rows = fine_data.get("rows", {}) if isinstance(fine_data, dict) else {}
            fine_detail_rows = [
                r for r in fine_rows.values()
                if isinstance(r, dict) and r.get("is_detail")
            ]

        num_value_cols = len(headers) - 1
        rows = []

        for tr in template_rows:
            label = tr.get("label", "")
            is_total = tr.get("is_total", False)
            account_codes = tr.get("account_codes", [])

            # 合计行：延迟计算
            if is_total:
                values = [None] * num_value_cols
                rows.append({"label": label, "values": values, "is_total": True})
                continue

            # 动态明细占位行：用底稿实际明细替换
            if tr.get("is_dynamic_detail") and fine_detail_rows:
                for dr in fine_detail_rows:
                    dr_label = dr.get("label", "")
                    dr_values = []
                    for col_idx in range(num_value_cols):
                        # 从精细化提取结果中取对应列的值
                        if col_idx == 0:
                            dr_values.append(dr.get("closing_audited") or dr.get("current_audited"))
                        elif col_idx == 1:
                            dr_values.append(dr.get("opening_audited") or dr.get("prior_audited"))
                        else:
                            dr_values.append(None)
                    rows.append({"label": dr_label, "values": dr_values, "is_detail": True})
                continue

            # 普通行：按优先级取数
            values = []
            for col_idx in range(num_value_cols):
                val = None
                if label or account_codes:
                    # 优先从底稿取数
                    wp_entry = wp_by_account.get(label)
                    if wp_entry and wp_entry.get("audited") is not None:
                        if col_idx == 0:
                            val = wp_entry.get("audited")
                        elif col_idx == 1:
                            val = wp_entry.get("opening")
                    else:
                        # 降级从试算表取数
                        tb_entry = tb_map.get(label) or (tb_map.get(account_codes[0]) if account_codes else None)
                        if tb_entry:
                            if col_idx == 0:
                                val = tb_entry.get("audited", 0)
                            elif col_idx == 1:
                                val = tb_entry.get("opening", 0)
                values.append(val)

            rows.append({"label": label, "values": values, "is_total": False})

        # 浮动行表预留：若只有合计行、无数据行，预留 3 行空行供用户填写
        non_total_rows = [r for r in rows if not r.get("is_total")]
        if not non_total_rows and rows:
            # 在第一个合计行之前插入 3 行空白
            first_total_idx = next((i for i, r in enumerate(rows) if r.get("is_total")), len(rows))
            for _ in range(3):
                rows.insert(first_total_idx, {"label": "", "values": [None] * num_value_cols, "is_total": False})

        # 回填合计行（与 binding 路径、刷新同一合计构成）
        self._backfill_totals(rows, num_value_cols, table_template)

        return self._attach_parent_source_meta(
            {"headers": headers, "rows": rows}, parent_ctx
        )

    # ------------------------------------------------------------------
    # Sprint 1 Task 1.3 / 1.4 — binding 驱动的新路径
    # ------------------------------------------------------------------
    @staticmethod
    def _backfill_totals(rows: list[dict], num_value_cols: int, table: dict | None = None, *,
                         protected: set[tuple[int, int]] | None = None,
                         held: list[tuple[int, int, float]] | None = None) -> None:
        """合计 / 小计行回填：按合计构成（``note_total_terms``，单体 / 合并 / 前端同一判定）只写判得准的合计行、
        金额列（标题行库判为比例 / 说明的列不加）、自动格；构成里的格全空不写。

        ``table`` = 这张表（判金额列用表头）；不给 / 没有表头时按 ``num_value_cols`` 列全算。旧口径「上一个合计行之后到
        本行之前的非合计行」把「小计 / 减：坏账准备 / 合计」的合计算成坏账准备、在「其中：」表上重复加明细、把比例列也
        加总、盖掉手工格（spec note-pull-header-formula-closure R5）。
        """
        from app.services.note_formula_tables import recalc_table_totals

        info = dict(table) if isinstance(table, dict) else {}
        info["rows"] = rows
        recalc_table_totals(info, value_columns=num_value_cols, protected=protected, held=held)

    async def _build_with_binding(
        self,
        project_id: UUID,
        year: int,
        section_number: str,
        table_template: dict,
        table_binding: dict,
        *,
        table_index: int = 0,
    ) -> dict:
        """走 binding 驱动路径：按 header_normalize.semantic 调 7 source resolver.

        输出 row 结构兼容前端老代码 — 同时含 ``values`` + ``_cell_modes``
        + ``_cell_meta`` + ``row_type`` + ``label`` + ``is_total``（D1
        sidecar 兼容铁律）。

        合计行先 None 占位，最后用 ``_backfill_totals`` 回填。

        Args:
            project_id: 项目 UUID
            year:       附注会计年度
            section_number: 章节号（用于构造 binding_id）
            table_index: 章节内 0-based 表序，供 resolver 读取同章多表的对应表
            table_template: 模板表（含 headers / rows[*].label / row_type）
            table_binding:  binding json 中对应的表 dict（含 header_normalize /
                            rows[*].binding / rows[*].formula / row_type）

        Returns:
            ``{"headers": [...], "rows": [...]}``  与 legacy 同 schema.
        """
        from app.services.note_source_resolvers import dispatch_resolver

        headers = table_template.get("headers") or []
        template_rows = table_template.get("rows") or []
        if not template_rows:
            return {"headers": headers, "rows": []}

        # 构造 ctx — 注入预加载缓存 + db + project_id + year + section_number
        # 母公司章（十六、* / 十二、*）会在此把 project_id 与 _tb_cache 换成
        # 同代码同年度 standalone 兄弟项目的（Task 12），其余章节逐键等价。
        ctx: dict = await self._build_resolver_ctx(project_id, year, section_number)
        ctx["table_index"] = table_index

        # binding.rows 是 dict (label -> row_binding)
        binding_rows = table_binding.get("rows") or {}
        if not isinstance(binding_rows, dict):
            binding_rows = {}

        # header_normalize 与 headers 一一对应（col 0 通常 row_label）
        header_normalize = table_binding.get("header_normalize") or []
        if not isinstance(header_normalize, list):
            header_normalize = []

        num_value_cols = max(0, len(headers) - 1)
        output_rows: list[dict] = []

        for tr in template_rows:
            if not isinstance(tr, dict):
                continue
            label = tr.get("label", "") or ""
            row_type_raw = tr.get("row_type")
            is_total_flag = bool(tr.get("is_total"))
            is_total = is_total_flag or row_type_raw in {"subtotal", "total"}

            if is_total:
                # 合计行：先 None 占位，最后回填
                output_rows.append({
                    "label": label,
                    "values": [None] * num_value_cols,
                    "is_total": True,
                    "row_type": row_type_raw or "total",
                    "_cell_modes": {},
                    "_cell_meta": {},
                })
                continue

            # 找到这行的 binding（按 label 精确匹配，容错全角空格归一化）
            row_binding = _get_binding_row(binding_rows, label) or {}
            cell_bindings = row_binding.get("binding") or {}
            if not isinstance(cell_bindings, dict):
                cell_bindings = {}

            values: list = []
            cell_modes: dict[str, str] = {}
            cell_meta: dict[str, dict] = {}

            for col_index in range(num_value_cols):
                actual_col = col_index + 1  # col 0 是行 label
                # 取该列 semantic
                semantic: str | None = None
                if actual_col < len(header_normalize) and isinstance(
                    header_normalize[actual_col], dict
                ):
                    semantic = header_normalize[actual_col].get("semantic")
                # header_normalize 缺位 → 留空、不标 manual（没有绑定 ≠ 人工，R5）
                if not semantic:
                    values.append(None)
                    cell_meta[str(col_index)] = {
                        "manual_value": None,
                        "semantic": None,
                        "binding_id": None,
                        "unbound": True,
                    }
                    continue

                # 找 cell binding：先精确，再前缀（同 semantic 多列变体）
                cell = cell_bindings.get(semantic)
                if not cell:
                    prefix = semantic + "_col"
                    for k, v in cell_bindings.items():
                        if isinstance(k, str) and k.startswith(prefix):
                            cell = v
                            break
                if not isinstance(cell, dict):
                    # 缺 binding → 留空、不标 manual（R5）
                    values.append(None)
                    cell_meta[str(col_index)] = {
                        "manual_value": None,
                        "semantic": semantic,
                        "binding_id": None,
                        "unbound": True,
                    }
                    continue

                mode = cell.get("mode") or "auto"
                if mode not in {"auto", "manual", "locked"}:
                    mode = "auto"
                if mode != "locked" and binding_cell_unbound(cell):
                    # binding 为 manual 且没有预填值（「待审计师手工填…」占位）/ 没有取数来源 → 同上，留空不标 manual（R5）
                    values.append(None)
                    cell_meta[str(col_index)] = {
                        "manual_value": None,
                        "semantic": semantic,
                        "binding_id": f"{section_number}.{label}.{semantic}",
                        "unbound": True,
                    }
                    continue

                # 调 resolver — locked / manual 不走自动取数（值留 None 由后续合并接管）
                if mode == "locked":
                    val = None
                elif mode == "manual":
                    val = cell.get("manual_value")
                else:
                    val = await dispatch_resolver(cell, ctx)

                values.append(val)
                cell_modes[str(col_index)] = mode
                meta_entry: dict = {
                    "manual_value": None,
                    "semantic": semantic,
                    "binding_id": f"{section_number}.{label}.{semantic}",
                }
                # 标记 auto 模式下 resolver 返回 None 的单元格（取数失败/数据缺失）
                if mode == "auto" and val is None:
                    meta_entry["resolve_failed"] = True
                cell_meta[str(col_index)] = meta_entry

            output_rows.append({
                "label": label,
                "values": values,
                "is_total": False,
                "row_type": row_type_raw or "data",
                "_cell_modes": cell_modes,
                "_cell_meta": cell_meta,
            })

        # 回填合计行
        self._backfill_totals(output_rows, num_value_cols, table_template)

        out: dict = {"headers": list(headers), "rows": output_rows}
        # Task 13：母公司章取数溯源随表落库（前端溯源面板 / 「本项目未建母公司单体」灰态）
        self._attach_parent_source_meta(out, ctx)
        return out

    async def _build_section_table_data(
        self,
        project_id: UUID,
        year: int,
        tmpl: dict,
        *,
        content_type_str: str | None = None,
        text_sections: list[str] | None = None,
        per_table_guidance: dict[int, str] | None = None,
    ) -> dict | None:
        """按章节模板构建完整 table_data，并为每张表传递真实 0-based 索引。

        ``_tables`` 是多表数据的权威容器，顶层 headers/rows/name 只保留首表
        兼容镜像。生成、空详情重建和增量刷新必须共用这里，避免其中一条路径
        重新回到首表 binding 或把多表降成单表。
        """
        content_type = content_type_str or tmpl.get("content_type", "table")
        tables_list = tmpl.get("tables")
        if isinstance(tables_list, list) and tables_list:
            built_tables: list[dict] = []
            for table_index, tbl in enumerate(tables_list):
                if not isinstance(tbl, dict):
                    built_tables.append({"name": "", "headers": [], "rows": []})
                    continue
                built = await self._build_table_data(
                    project_id,
                    year,
                    tbl,
                    section_number=tmpl.get("note_section"),
                    table_index=table_index,
                )
                if built is None:
                    built = {
                        "name": tbl.get("name", ""),
                        "headers": tbl.get("headers", []),
                        "rows": [],
                    }
                else:
                    built["name"] = tbl.get("name", "")
                _carry_seed_column_meta(tbl, built)
                built_tables.append(built)

            _infer_table_names_from_text(built_tables, text_sections)
            for idx, guidance in (per_table_guidance or {}).items():
                if 0 <= idx < len(built_tables) and guidance:
                    built_tables[idx]["guidance"] = guidance
            _carry_seed_table_guidance(tables_list, built_tables)
            if not built_tables:
                return None
            first = built_tables[0]
            return {
                "headers": first.get("headers", []),
                "rows": first.get("rows", []),
                "name": first.get("name", ""),
                "_tables": built_tables,
            }

        if content_type in ("table", "mixed"):
            table_template = tmpl.get("table_template", {})
            if table_template:
                return await self._build_table_data(
                    project_id,
                    year,
                    table_template,
                    section_number=tmpl.get("note_section"),
                    table_index=0,
                )
        return None

    # ------------------------------------------------------------------
    # Wave2 (Task 3.2)：表内公式二次求值编排（灰度内调用）
    # ------------------------------------------------------------------
    async def _evaluate_note_formulas(
        self,
        project_id: UUID,
        year: int,
        note_section: str,
        table_data: dict,
    ) -> dict:
        """对已构建的 table_data 跑公式家族（sum/report/aging/prior_year_note）
        第二遍求值回填。

        - 复用 ``_resolve_cell_binding`` 从 section binding 重建各格 binding
          （按 table_index 定位多表），不重复造 binding 解析。
        - 交 ``NoteFormulaEvaluator.evaluate_table`` 求值：manual/locked 保留、
          单元格级 fail-open、返回新 table_data（不就地改）。
        - 仅在 ``DISCLOSURE_NOTE_FORMULA_ENABLED`` 开启时被调用（调用方旁路）；
          且公式家族 resolver 内部亦受开关约束，双重零回归保障。
        """
        from app.services.note_formula_evaluator import NoteFormulaEvaluator
        from app.services.note_template_bindings_loader import (
            get_binding_for_section,
        )

        try:
            sec_binding = get_binding_for_section(note_section)
        except Exception:
            sec_binding = None
        sec_tables = (
            (sec_binding.get("tables") or [])
            if isinstance(sec_binding, dict)
            else []
        )

        def _binding_resolver(
            table_index: int,
            label: str,
            col_idx: int,
            cell_meta: dict,
        ) -> dict | None:
            if not (0 <= table_index < len(sec_tables)):
                return None
            tbl_binding = sec_tables[table_index]
            if not isinstance(tbl_binding, dict):
                return None
            binding_rows = tbl_binding.get("rows") or {}
            if not isinstance(binding_rows, dict):
                return None
            header_normalize = tbl_binding.get("header_normalize") or []
            if not isinstance(header_normalize, list):
                header_normalize = []
            return self._resolve_cell_binding(
                label, col_idx, binding_rows, header_normalize, cell_meta,
            )

        # 母公司章在此同样切换到母公司单体项目（Task 12）——公式二次求值与首遍
        # 取数必须同源，否则同一格首遍取母公司数、二次求值又按合并数覆盖。
        ctx: dict[str, Any] = await self._build_resolver_ctx(
            project_id, year, note_section
        )
        ctx["report_data"] = getattr(self, "_report_data_cache", None) or {}
        ctx["_cell_binding_resolver"] = _binding_resolver
        evaluator = NoteFormulaEvaluator()
        return await evaluator.evaluate_table(table_data, ctx)

    # ------------------------------------------------------------------
    # 生成附注
    # ------------------------------------------------------------------
    @staticmethod
    def select_md_template(template_type: str, report_scope: str) -> tuple[str, str]:
        """根据项目 template_type 和 report_scope 自动选择 MD 模板。

        Returns (template_type, scope) tuple for NoteMDTemplateParser.

        Requirements: 21.3
        """
        # Normalize inputs
        t = (template_type or "soe").lower().strip()
        s = (report_scope or "standalone").lower().strip()

        # Map to valid values
        if t not in ("soe", "listed"):
            t = "soe"
        if s not in ("consolidated", "standalone"):
            s = "standalone"

        return (t, s)

    async def generate_notes(
        self,
        project_id: UUID,
        year: int,
        template_type: str = "soe",
        *,
        only_sections: set[str] | None = None,
        strict: bool = False,
        evaluate_formulas: bool = True,
    ) -> list[dict]:
        """根据模版生成附注初稿，写入 disclosure_notes 表。

        ``only_sections``：只生成这些编号，其余一行不碰；``strict``：失败即抛出；``evaluate_formulas=False``：仅生成结构骨架，
        由调用方在底稿披露同步与审定数推送完成后执行最终公式。已软删编号不新建（唯一索引含软删行；软删=删除或裁剪）。

        Validates: Requirements 4.2, 4.3, 4.8, 4.9, 21.3
        """
        from app.services.note_formula_push_guard import PushOwnershipCache
        from app.services.note_write_ownership import WriteGate, merge_holding_pushed_cells

        templates = await self._load_templates(project_id, template_type)
        if only_sections is not None:
            templates = [t for t in templates if t["note_section"] in only_sections]
        source_template = self._persist_source_template(template_type)
        push_cache = PushOwnershipCache(self.db, project_id, year)
        results = []
        # ── 统一入口：公式灰度按项目解析一次传下游（避免逐格查库）──
        from app.services.note_formula_gray_service import is_note_formula_enabled

        self._formula_on = await is_note_formula_enabled(self.db, project_id)

        # 预加载底稿和试算表数据（避免165次重复查询导致事务超时）
        self._wp_cache = {}
        self._tb_cache = {}
        self._wp_account_cache = {}
        self._wp_fine_cache = {}
        self._prior_notes_cache = {}
        try:
            await self._preload_data_for_notes(project_id, year)
        except Exception as _pre_err:
            if strict:
                raise
            logger.warning("preload data for notes failed: %s", _pre_err)
            try:
                await self.db.rollback()
            except Exception:
                pass

        # Task 10：本项目年度已占用的 section_id —— 补树形字段时不制造重复（取不到就一律不补）
        taken_sids: set[str] | None
        deleted_codes: set[str] = set()
        try:
            taken_sids = {sid for sid in (await self.db.execute(
                sa.select(DisclosureNote.section_id).where(
                    DisclosureNote.project_id == project_id, DisclosureNote.year == year,
                    DisclosureNote.is_deleted == sa.false(), DisclosureNote.section_id.is_not(None))
            )).scalars().all() if isinstance(sid, str)}
            deleted_codes = set((await self.db.execute(sa.select(DisclosureNote.note_section).where(
                DisclosureNote.project_id == project_id, DisclosureNote.year == year,
                DisclosureNote.is_deleted == sa.true()))).scalars().all())
        except Exception as _sid_err:
            if strict:
                raise
            logger.warning("load taken section_id failed: %s (tree fields not filled)", _sid_err)
            taken_sids = None
            try:  # PG 上失败的查询会让事务 aborted，后续 upsert 全挂 ⇒ 与上面预加载同口径先回滚
                await self.db.rollback()
            except Exception:
                pass

        for tmpl in templates:
            note_section = tmpl["note_section"]
            if note_section in deleted_codes:
                continue
            section_title = tmpl["section_title"]
            account_name = tmpl.get("account_name") or section_title
            content_type_str = tmpl.get("content_type", "table")
            sort_order = tmpl.get("sort_order", 0)
            
            # 正文内容：两级优先填充策略
            # 1. 上年审计报告附注（如有）→ 2. 模板默认文字。🔴 不调用大模型 / 知识库（用户 2026-10-16：
            #    大模型只在用户手动单击 AI 功能时调用；spec disclosure-note-template-word-realignment §6）
            text_sections = tmpl.get("text_sections", [])
            text_content = None

            # 优先级1：从上年附注拉取（连续审计场景）- 从预加载缓存取，避免逐章节查询。
            # 缓存条目为 {"text","table"} dict（Wave1 Task2.3）；兼容旧扁平字符串 / 测试 stub。
            prior_notes_cache = getattr(self, '_prior_notes_cache', {})
            prior_entry = prior_notes_cache.get(note_section)
            if isinstance(prior_entry, dict):
                prior_text = prior_entry.get("text")
            else:
                prior_text = prior_entry
            if prior_text and len(prior_text) > 20:
                # 上年数据可能混装 guidance（旧版未分流），自动清洗
                split_result = identify_guidance(prior_text)
                if split_result:
                    _prior_guidance, _prior_remaining = split_result
                    text_content = _prior_remaining if _prior_remaining.strip() else None
                    # prior guidance 不覆盖模板 guidance（优先级3会处理模板的）
                else:
                    text_content = prior_text
                if text_content:
                    logger.info("note %s: filled from prior year (cache)", note_section)

            # 优先级2：模板分流 — 指引→guidance_text，实质正文→substantive（替换原灌正文逻辑）
            # 传入 tables 以支持 per-table guidance 归属（多表场景）
            substantive, guidance, per_table_guidance = classify_template_content(
                text_sections, tmpl.get("text_template"), tmpl.get("tables"),
            )
            guidance_text = merge_title_hint_guidance(tmpl.get("title_hint"), guidance)

            if not text_content and substantive:
                text_content = substantive

            # R1 markdown 源头止血：上年/substantive 产出的 markdown 草稿在写入
            # text_content 前归一为纯文本（去 ###/** 标记保文字），前端富文本框不再显字面 markdown。
            if text_content:
                from app.services.note_content_utils import sanitize_note_narrative
                text_content = sanitize_note_narrative(text_content)

            if text_content and content_type_str == "table":
                content_type_str = "mixed"  # 有正文就升级为 mixed

            # 构建 table_data：生成、详情重建和增量刷新共用完整多表编排
            table_data = None
            try:
                table_data = await self._build_section_table_data(
                    project_id,
                    year,
                    tmpl,
                    content_type_str=content_type_str,
                    text_sections=text_sections,
                    per_table_guidance=per_table_guidance,
                )
            except Exception as _tbl_err:
                if strict:
                    raise
                logger.warning("build table_data failed for %s: %s", note_section, _tbl_err)
                table_data = None

            # ── Wave2 (Task 3.2)：表内公式二次求值（灰度内） ──
            # _build_with_binding 首遍未解算公式家族单元格（sum/report/aging 依赖
            # 同表/报表在首遍落值后才能算），此处构表后、upsert 前跑第二遍回填；
            # 随后走既有 merge_table_data_preserving_cell_modes 合并保留 manual/locked。
            # 开关关时旁路（零回归 Property 12）；异常 fail-open 不阻断附注生成。
            if evaluate_formulas and getattr(self, '_formula_on', settings.DISCLOSURE_NOTE_FORMULA_ENABLED) and table_data is not None:
                try:
                    table_data = await self._evaluate_note_formulas(
                        project_id, year, note_section, table_data,
                    )
                except Exception as _ev_err:
                    if strict:
                        raise
                    logger.warning(
                        "evaluate note formulas failed for %s: %s (fail-open)",
                        note_section, _ev_err,
                    )

            # ── Wave4 (Task 5.3)：注入 inline 校验 preset（供 validate_all 消费）──
            # 补装配生成链断链：让 note.table_data 携带 _validation_rules，
            # 使 collect_inline_rules_for_note 在按需校验时能派发规则。附加式、零渲染回归。
            if table_data is not None:
                try:
                    _inject_validation_rules(table_data, tmpl)
                except Exception as _vr_err:  # pragma: no cover - defensive
                    logger.warning(
                        "inject _validation_rules failed for %s: %s (fail-open)",
                        note_section, _vr_err,
                    )

            # Upsert into disclosure_notes
            existing = await self.db.execute(
                sa.select(DisclosureNote).where(
                    DisclosureNote.project_id == project_id,
                    DisclosureNote.year == year,
                    DisclosureNote.note_section == note_section,
                    DisclosureNote.is_deleted == sa.false(),
                )
            )
            note = existing.scalar_one_or_none()

            if note:
                note.section_title = section_title
                note.account_name = account_name
                note.content_type = ContentType(content_type_str)
                # D1 三态合并：已存在 note 且历史 table_data 非空 → 走合并保留 manual/locked
                # 但对底稿同步来源的章节（_source=workpaper），跳过表格覆盖保持底稿数据
                if table_data is not None and note.table_data:
                    existing_source = (note.table_data or {}).get("_source") if isinstance(note.table_data, dict) else None
                    if existing_source in ("workpaper", "workpaper_html"):
                        # 底稿同步来源：不覆盖已有表，但追加模板中新增的子表
                        _append_missing_template_tables(note.table_data, table_data)
                        from sqlalchemy.orm.attributes import flag_modified as _fm
                        _fm(note, "table_data")
                    else:
                        from sqlalchemy.orm.attributes import flag_modified

                        # 写入归属：推送写定的格归公式推送（design §13.4；刷新链路先推送后生成，原来生成把推送值改回绑定值）
                        gate = WriteGate("generate_notes", template_type, note_section, note.table_data)
                        owned = await push_cache.cells(note_section, note.table_data) if gate.governed else {}
                        note.table_data = merge_holding_pushed_cells(note.table_data, table_data, owned, gate)
                        self.blocked_writes.extend(gate.blocked_writes)
                        flag_modified(note, "table_data")
                else:
                    note.table_data = table_data
                # AC-4.6（disclosure-note-doc-upload-and-batch-fill）：批量文字写入设
                # is_local_override=True 后，重新生成不得静默覆盖正文。只保护正文：
                # 表格仍走上面的三态合并（数字须随试算表刷新，manual/locked 单元格另有保护），
                # 标题/指引/来源模板/排序照常随模板更新。
                if not note.is_local_override:
                    note.text_content = text_content
                note.guidance_text = guidance_text
                note.source_template = source_template
                note.sort_order = sort_order
                _fill_tree_fields(note, tmpl, taken_sids)
            else:
                note = DisclosureNote(
                    project_id=project_id,
                    year=year,
                    note_section=note_section,
                    section_title=section_title,
                    account_name=account_name,
                    content_type=ContentType(content_type_str),
                    table_data=table_data,
                    text_content=text_content,
                    guidance_text=guidance_text,
                    source_template=source_template,
                    status=NoteStatus.draft,
                    sort_order=sort_order,
                )
                _fill_tree_fields(note, tmpl, taken_sids)
                # F50 / Sprint 8.19: 附注创建时绑定当前 active dataset
                try:
                    from app.services.dataset_query import bind_to_active_dataset
                    await bind_to_active_dataset(self.db, note, project_id, year)
                except Exception as _bind_err:
                    if strict:
                        raise
                    import logging
                    logging.getLogger(__name__).warning(
                        "disclosure_note dataset binding failed: section=%s err=%s",
                        note_section, _bind_err,
                    )
                self.db.add(note)

            results.append({
                "note_section": note_section,
                "section_title": section_title,
                "account_name": account_name,
                "content_type": content_type_str,
            })

        await self.db.flush()

        # ── Phase 16: 版本链写入 ──
        try:
            from app.services.version_line_service import version_line_service
            latest = await version_line_service.get_latest_version(
                self.db, project_id, "note", project_id
            )
            await version_line_service.write_stamp(
                db=self.db,
                project_id=project_id,
                object_type="note",
                object_id=project_id,
                version_no=latest + 1,
            )
        except Exception as _vl_err:
            if strict:
                raise
            import logging
            logging.getLogger(__name__).warning(f"[VERSION_LINE] note write_stamp failed: {_vl_err}")

        return results

    # ------------------------------------------------------------------
    # 增量更新
    # ------------------------------------------------------------------
    async def update_note_values(
        self,
        project_id: UUID,
        year: int,
        changed_accounts: list[str] | None = None,
    ) -> int:
        """增量更新受影响附注的数值。

        简单实现：重新生成所有附注的 table_data。

        D1 三态合并：通过 ``note_cell_merge.merge_table_data_preserving_cell_modes``
        保留用户在前端切到 manual / locked 的单元格值，仅 auto 单元格用新算的覆盖。

        Validates: Requirements 8.1, R1.3 验收 10/11/12
        """
        from sqlalchemy.orm.attributes import flag_modified

        from app.services.note_formula_push_guard import PushOwnershipCache
        from app.services.note_write_ownership import WriteGate, merge_holding_pushed_cells

        template_type = await self._get_active_template_type(project_id)
        templates = await self._load_templates(project_id, template_type)
        push_cache = PushOwnershipCache(self.db, project_id, year)
        updated = 0

        for tmpl in templates:
            content_type_str = tmpl.get("content_type", "table")
            if content_type_str not in ("table", "mixed"):
                continue

            note_section = tmpl["note_section"]
            table_template = tmpl.get("table_template", {})

            if changed_accounts:
                referenced_codes = set()
                for row in table_template.get("rows", []):
                    referenced_codes.update(row.get("account_codes", []))
                for tbl in tmpl.get("tables", []) or []:
                    if isinstance(tbl, dict):
                        for row in tbl.get("rows", []) or []:
                            referenced_codes.update(row.get("account_codes", []))
                if referenced_codes and not referenced_codes.intersection(set(changed_accounts)):
                    continue

            new_td = await self._build_section_table_data(
                project_id, year, tmpl, content_type_str=content_type_str,
            )

            existing = await self.db.execute(
                sa.select(DisclosureNote).where(
                    DisclosureNote.project_id == project_id,
                    DisclosureNote.year == year,
                    DisclosureNote.note_section == note_section,
                    DisclosureNote.is_deleted == sa.false(),
                )
            )
            note = existing.scalar_one_or_none()
            if note:
                old_td = note.table_data or {}
                if old_td:
                    # 底稿同步来源的章节：跳过表格覆盖保持底稿数据
                    existing_source = old_td.get("_source") if isinstance(old_td, dict) else None
                    if existing_source in ("workpaper", "workpaper_html"):
                        # 不覆盖底稿同步的表格结构，但追加模板新增的子表
                        _append_missing_template_tables(old_td, new_td)
                    else:
                        # 写入归属：推送写定的格归公式推送（design §13.4），其余照三态合并
                        gate = WriteGate("update_note_values", template_type, note_section, old_td)
                        owned = await push_cache.cells(note_section, old_td) if gate.governed else {}
                        note.table_data = merge_holding_pushed_cells(old_td, new_td, owned, gate)
                        self.blocked_writes.extend(gate.blocked_writes)
                else:
                    note.table_data = new_td
                # JSONB 字段需要显式标记，确保嵌套字段持久化
                flag_modified(note, "table_data")
                updated += 1

        await self.db.flush()
        return updated

    # ------------------------------------------------------------------
    # refill_sections — 窄接口，复用填充链重算指定章节
    # ------------------------------------------------------------------
    async def refill_sections(
        self,
        project_id: UUID,
        year: int,
        section_codes: list[str] | None = None,
        *,
        skip_manual: bool = True,
    ) -> RefillReport:
        """复用 _preload_data_for_notes + 逐 cell dispatch_resolver 重算指定章节。

        - 只处理 content_type 含表格的章节；纯文本章节计入 text_only_sections。
        - 仅写 _cell_modes[str(col)]=='auto' 的单元格（skip_manual=True 时）。
        - 逐格比较 old vs new，变化才计 cells_updated 并写回。
        - flag_modified(note,'table_data')；只 flush 不 commit。
        - 取数失败的章节记入 errors，不抛异常。

        Validates: Requirements 2.1, 2.2, 2.4, 2.5, 2.6, 2.7, 1.3
        """
        from sqlalchemy.orm.attributes import flag_modified

        from app.services.note_source_resolvers import (
            dispatch_resolver,
            resolve_formula,
            resolver_miss_detail,
        )
        from app.services.note_template_bindings_loader import get_binding_for_section

        from app.services import note_binding_retire as retire
        from app.services.note_formula_push_guard import PushOwnershipCache
        from app.services.note_write_ownership import (
            ANY_TABLE, BINDING_WRITER, FIELD_ROWS, FIELD_SUB_TABLE, SYNC_WRITER, Verdict, WriteGate,
        )

        report = RefillReport()
        template_type = await self._get_active_template_type(project_id)
        push_cache = PushOwnershipCache(self.db, project_id, year)

        # 1. 预加载缓存
        self._wp_cache = {}
        self._tb_cache = {}
        self._wp_account_cache = {}
        self._wp_fine_cache = {}
        self._prior_notes_cache = {}
        try:
            await self._preload_data_for_notes(project_id, year)
        except Exception as pre_err:
            logger.warning("refill_sections: preload failed: %s", pre_err)
            try:
                await self.db.rollback()
            except Exception:
                pass

        # 2. 查询待处理的附注
        where_clauses = [
            DisclosureNote.project_id == project_id,
            DisclosureNote.year == year,
            DisclosureNote.is_deleted == sa.false(),
        ]
        if section_codes:
            where_clauses.append(DisclosureNote.note_section.in_(section_codes))

        result = await self.db.execute(
            sa.select(DisclosureNote).where(*where_clauses)
        )
        notes = result.scalars().all()
        report.requested_sections = list(dict.fromkeys(
            section_codes if section_codes is not None
            else [note.note_section for note in notes if note.note_section]
        ))

        for note in notes:
            section = note.note_section or ""

            # 3. 纯文本/叙述章节 → 跳过
            ct = note.content_type
            if ct not in (ContentType.table, ContentType.mixed):
                report.text_only_sections.append(section)
                continue

            td = note.table_data
            if not td or not isinstance(td, dict):
                report.text_only_sections.append(section)
                continue

            # 4a. 写入归属（spec formula-writer-ownership-and-stale design §13）：交接章节里底稿披露容器生效 ⇒ 模板表格
            # 已被投影遮住，不再写（原来照写隐藏的 _tables 并计入「已更新」）；推送写定的格归公式推送，模板绑定不改。
            gate = WriteGate(BINDING_WRITER, template_type, section, td)
            if gate.container == FIELD_SUB_TABLE:
                # 投影生效 ⇒ 模板表格被遮住，不论是否在治理域都不写（治理域外原先照写隐藏的 _tables 并计入「已更新」；
                # spec disclosure-dynamic-rows-from-workpaper R1.2）。治理域外 gate.check 会放行，故直接构造判定。
                verdict = (gate.check(table=ANY_TABLE, field=FIELD_ROWS) if gate.governed
                           else Verdict(False, "inactive_container", SYNC_WRITER))
                gate.record(verdict, table=ANY_TABLE, field=FIELD_ROWS)
                report.blocked_writes.extend(gate.blocked_writes)
                # 投影容器章节无 binding 可算（数据来自底稿同步），记 no_source 供 finalize 清过期 stale
                report.no_source_sections.append(section)
                continue
            owned = await push_cache.cells(section, td) if gate.governed else {}
            # 推送写定的格（治理域外也查，遇到模板撤掉公式的格才查）：这些格的值归公式推送，不是本绑定写的，不清
            push_held: dict | None = owned if gate.governed else None

            # 4. 获取 binding + 计算待刷新的表清单
            sec_binding = get_binding_for_section(section)
            sec_tables = (sec_binding.get("tables") or []) if sec_binding else []

            # 多表附注：前端 `currentNoteTables` 与 Word 导出都**优先渲染 `_tables`**，
            # 而顶层 rows 只是生成时 `_tables[0]` 的镜像副本 → 旧实现只刷顶层 rows，
            # 对多表附注等于「白刷」（用户看不到），且 table1..N 从不刷新、
            # 只有 `_tables` 没有顶层 rows 的附注被整章跳过。改为逐表刷新。
            nested = td.get("_tables")
            targets: list[tuple[int, dict]] = []
            if isinstance(nested, list) and nested:
                for _ti, _tbl in enumerate(nested):
                    if isinstance(_tbl, dict) and isinstance(_tbl.get("rows"), list):
                        targets.append((_ti, _tbl))
            if not targets:
                _top_rows = td.get("rows")
                if not _top_rows or not isinstance(_top_rows, list):
                    report.text_only_sections.append(section)
                    continue
                targets.append((0, td))

            # 逐 note 构造 resolver ctx（Task 12：收敛到 `_build_resolver_ctx` 唯一入口）。
            # 🔴 原实现在循环**外**构造一次并复用 ⇒ 母公司章的 refill 会拿合并项目
            # 的 `_tb_cache` 取数（静默显示合并数）。改为逐 note 构造后：
            # 非母公司章零额外查询（`_build_resolver_ctx` 对非母公司章不查库）、
            # 母公司口径经 `_parent_scope_cache` 每实例只解析一次。
            ctx = await self._build_resolver_ctx(project_id, year, section)
            # Wave2：暴露当前 note table_data 供 sum source 反查兄弟单元格
            #（含 `_tables`；resolver 侧按 binding.table_index / ctx.table_index 选表）
            ctx["table_data"] = td

            section_had_error = False
            section_attempted = False
            section_touched = False
            table0_touched = False

            for table_index, table_obj in targets:
                if section_had_error:
                    break
                rows = table_obj.get("rows") or []
                table_binding = (
                    sec_tables[table_index]
                    if 0 <= table_index < len(sec_tables)
                    and isinstance(sec_tables[table_index], dict)
                    else {}
                )
                binding_rows = table_binding.get("rows") or {}
                if not isinstance(binding_rows, dict):
                    binding_rows = {}
                header_normalize = table_binding.get("header_normalize") or []
                if not isinstance(header_normalize, list):
                    header_normalize = []

                headers = table_obj.get("headers") or []
                num_value_cols = max(0, len(headers) - 1)
                # legacy 表 headers 常为空（表头读时由 _cell_meta 语义投影），此时
                # 从行 values 长度推断值列数，否则 num_value_cols=0 使刷新彻底 no-op。
                if num_value_cols == 0:
                    for _r in rows:
                        if isinstance(_r, dict) and isinstance(_r.get("values"), list):
                            num_value_cols = max(num_value_cols, len(_r["values"]))

                ctx["table_index"] = table_index
                table_touched = False
                retired_cols: set[int] = set()  # 本次因模板撤掉公式而清空的列：合计格随之重算 / 清空

                try:
                    for row_idx, row in enumerate(rows):
                        if not isinstance(row, dict):
                            continue
                        if row.get("is_total"):
                            continue  # 合计行由 _backfill_totals 处理

                        values = row.get("values")
                        if not isinstance(values, list):
                            continue

                        cell_modes = row.get("_cell_modes") or {}
                        cell_meta = row.get("_cell_meta") or {}
                        label = row.get("label", "")

                        for col_idx in range(min(num_value_cols, len(values))):
                            mode = cell_modes.get(str(col_idx), "auto")

                            # 从 binding 获取 cell 定义（先解析，供 legacy 判定使用）
                            cell_binding = self._resolve_cell_binding(
                                label, col_idx, binding_rows, header_normalize,
                                cell_meta,
                            )
                            if binding_cell_unbound(cell_binding):
                                # 无 binding / manual 无预填值 → 没有值可算，不拿空值覆盖已写入的值（R5）；例外：本绑定
                                # 自动写的、模板现在把公式撤掉了 ⇒ 清空（公式变了才改数据，note_binding_retire）
                                if retire.binding_retired_cell(section, label, col_idx, cell_modes, cell_binding,
                                                               cell_meta, values, td, table_index, row_idx, table_obj):
                                    push_held = push_held if push_held is not None else await push_cache.cells(section, td)
                                    if (table_index, row_idx, col_idx) not in push_held:
                                        old_val = retire.retire_cell(row, col_idx, cell_modes, cell_meta)
                                        retired_cols.add(col_idx)
                                        table_touched = section_touched = section_attempted = True
                                        report.cells_updated += 1
                                        report.records.append(CellRefillRecord(section, row_idx, col_idx, old_val, None))
                                continue

                            # skip_manual: 仅处理 auto 单元格；但兼容 legacy——老生成器把
                            # 本应自动的单元格硬编码为 manual（无用户手工值），binding 声明
                            # auto 且该格从无用户值时，按 auto 重算并归一为 auto。
                            legacy_refill = False
                            if skip_manual and mode != "auto":
                                if self._is_legacy_auto_cell(
                                    row, col_idx, mode, cell_binding, cell_meta,
                                    values,
                                ):
                                    legacy_refill = True
                                else:
                                    continue

                            # Wave2：公式家族（sum/report/aging）由 resolve_formula 承载
                            # （dispatch_resolver 未注册），受灰度开关约束。
                            # 追加 'formula'：spec disclosure-note-formula-data-population
                            # 决策 3 —— binding 写 source='formula' + formula_kind 子类型。
                            _src = cell_binding.get("source")
                            if _src in ("sum", "report", "aging", "formula"):
                                if not getattr(self, '_formula_on', settings.DISCLOSURE_NOTE_FORMULA_ENABLED):
                                    # 开关关 → 旁路公式家族，绝不用 None 覆盖既有值（零回归）
                                    continue
                                section_attempted = True
                                new_val = await resolve_formula(cell_binding, ctx)
                                if new_val is None:
                                    message = f"{section}：公式单元格无法计算"
                                    report.errors.append(message)
                                    report.error_details.append({
                                        "section": section,
                                        "stage": "formula",
                                        "message": message,
                                    })
                                    section_had_error = True
                                    break
                            else:
                                # 调 dispatch_resolver（含 prior_year_note / 数据源）
                                section_attempted = True
                                new_val = await dispatch_resolver(cell_binding, ctx)
                                if new_val is None:
                                    message = f"{section}：数据解析器未返回结果" + resolver_miss_detail(label, cell_binding)
                                    report.errors.append(message)
                                    report.error_details.append({
                                        "section": section,
                                        "stage": "resolver",
                                        "message": message,
                                    })
                                    section_had_error = True
                                    break

                            old_val = values[col_idx]

                            # 比较 old vs new（规范化比较）
                            if not self._values_differ(old_val, new_val):
                                continue

                            # 写入归属：推送写定的格归公式推送（design §13.3 第 6 步），其余按基础条目
                            owned_cell = owned.get((table_index, row_idx, col_idx))
                            verdict = gate.check(
                                table=owned_cell.table if owned_cell else ANY_TABLE, field=FIELD_ROWS,
                                column=owned_cell.field if owned_cell else None, pushed=owned_cell is not None,
                            )
                            if not verdict.allowed:
                                gate.record(
                                    verdict, table=owned_cell.table if owned_cell else ANY_TABLE,
                                    field=f"table.cell:{owned_cell.field}" if owned_cell else FIELD_ROWS,
                                    row=label or None, incoming=new_val, kept=old_val,
                                )
                                continue

                            # 写回
                            values[col_idx] = new_val
                            # legacy 单元格重算后归一为 auto，使后续刷新走正常自动路径
                            if legacy_refill:
                                cell_modes[str(col_idx)] = "auto"
                                row["_cell_modes"] = cell_modes
                            # 更新 resolve_failed 标记
                            meta_entry = cell_meta.get(str(col_idx))
                            if isinstance(meta_entry, dict):
                                if new_val is None and mode == "auto":
                                    meta_entry["resolve_failed"] = True
                                else:
                                    meta_entry.pop("resolve_failed", None)
                                row["_cell_meta"] = cell_meta
                            table_touched = True
                            section_touched = True
                            report.cells_updated += 1
                            report.records.append(CellRefillRecord(
                                section=section,
                                row_index=row_idx,
                                col_index=col_idx,
                                old_value=old_val,
                                new_value=new_val,
                            ))

                    if section_had_error:
                        break

                    # 重算合计行（逐表）；推送写定的合计格（兜底写入的科目合计等）归公式推送，不重算
                    retire.zero_retired_totals(rows, retired_cols, table_index, push_held)
                    if table_touched:
                        pushed_totals = {
                            (r_i, c_i): cell for (t_i, r_i, c_i), cell in owned.items() if t_i == table_index
                            and not gate.check(table=cell.table, field=FIELD_ROWS, column=cell.field,
                                               pushed=True).allowed
                        }
                        held_totals: list[tuple[int, int, float]] = []
                        self._backfill_totals(rows, num_value_cols, table_obj,
                                              protected=set(pushed_totals), held=held_totals)
                        for r_i, c_i, new_total in held_totals:
                            cell = pushed_totals[(r_i, c_i)]
                            gate.record(
                                gate.check(table=cell.table, field=FIELD_ROWS, column=cell.field, pushed=True),
                                table=cell.table, field=f"table.cell:{cell.field}", row=cell.label,
                                incoming=new_total, kept=rows[r_i]["values"][c_i],
                            )
                        if table_index == 0:
                            table0_touched = True

                except Exception as err:
                    section_had_error = True
                    message = f"{section}: {err}"
                    report.errors.append(message)
                    report.error_details.append({
                        "section": section,
                        "stage": "table",
                        "message": str(err),
                    })
                    logger.warning(
                        "refill_sections: section %s table %s failed: %s",
                        section, table_index, err,
                    )

            report.blocked_writes.extend(gate.blocked_writes)
            if section_had_error:
                if section not in report.failed_sections:
                    report.failed_sections.append(section)
                continue

            if not section_attempted:
                report.no_source_sections.append(section)  # 纯手工/锁定/无 binding：不能宣称重算成功
                continue

            if section_touched:
                # 多表附注：顶层 rows/headers/name 是生成时 `_tables[0]` 的镜像，
                # table0 真被刷新时同步回去，避免"顶层旧 / _tables 新"两份不一致
                # （前端与 Word 导出优先读 _tables，其它 legacy 读取方读顶层）。
                # 仅在 table0 触碰时镜像：否则会用未变的 nested[0] 覆盖顶层
                # （历史数据顶层可能被单独更新过），造成数据回退。
                if (
                    table0_touched
                    and isinstance(nested, list)
                    and nested
                    and isinstance(nested[0], dict)
                ):
                    td["rows"] = nested[0].get("rows") or []
                    _t0_headers = nested[0].get("headers")
                    if isinstance(_t0_headers, list):
                        td["headers"] = _t0_headers
                    if nested[0].get("name") is not None:
                        td["name"] = nested[0].get("name") or ""
                flag_modified(note, "table_data")
                report.changed_sections.append(section)

            # 至少一个自动单元格完成计算即为重算成功；值不变也必须进入该集合。
            report.sections_recomputed.append(section)

        # 5. flush（不 commit）
        await self.db.flush()

        return report

    @staticmethod
    def _is_legacy_auto_cell(
        row: dict,
        col_idx: int,
        mode: str,
        cell_binding: dict,
        cell_meta: dict,
        values: list,
    ) -> bool:
        """判定 legacy 单元格是否应按 auto 重算（供 refill_sections 兼容老数据）。

        仅当全部满足才返回 True（否则尊重用户手工/锁定态）：
          - 存储态 mode == "manual"（locked 绝不重算）
          - row 标记 ``_legacy_row``（老生成器产物，manual 非用户意图）
          - binding 声明该格 mode 为 auto（缺省视为 auto）
          - _cell_meta[col].manual_value 为 None（该格从无用户手工输入）
          - 当前值为空（None / 空串）——已有值不覆盖
        """
        if mode != "manual":
            return False
        if not row.get("_legacy_row"):
            return False
        if (cell_binding.get("mode") or "auto") != "auto":
            return False
        slot = cell_meta.get(str(col_idx))
        if isinstance(slot, dict) and slot.get("manual_value") is not None:
            return False
        cur = values[col_idx] if col_idx < len(values) else None
        return cur is None or cur == ""

    @staticmethod
    def _resolve_cell_binding(
        label: str,
        col_idx: int,
        binding_rows: dict,
        header_normalize: list,
        cell_meta: dict,
    ) -> dict | None:
        """从 binding json 还原单个单元格的 resolver binding dict。

        优先级：
        1. cell_meta 中记录的 binding 信息（semantic → binding_rows[label].binding[semantic]）
        2. header_normalize 定位 semantic → binding_rows[label].binding[semantic]
        3. 都没有 → None（跳过该单元格）
        """
        # 确定 semantic
        semantic: str | None = None
        meta_entry = cell_meta.get(str(col_idx))
        if isinstance(meta_entry, dict):
            semantic = meta_entry.get("semantic")

        if not semantic:
            actual_col = col_idx + 1  # col 0 is row label
            if actual_col < len(header_normalize) and isinstance(
                header_normalize[actual_col], dict
            ):
                semantic = header_normalize[actual_col].get("semantic")

        if not semantic:
            return None

        # 查 binding_rows（容错全角空格归一化，与 _build_with_binding 一致）
        row_binding = _get_binding_row(binding_rows, label) or {}
        cell_bindings = row_binding.get("binding") or {}
        if not isinstance(cell_bindings, dict):
            return None

        # 精确匹配
        cell = cell_bindings.get(semantic)
        if not cell:
            # 前缀匹配
            prefix = semantic + "_col"
            for k, v in cell_bindings.items():
                if isinstance(k, str) and k.startswith(prefix):
                    cell = v
                    break

        if not isinstance(cell, dict):
            return None

        return cell

    @staticmethod
    def _values_differ(old_val: Any, new_val: Any) -> bool:
        """比较两个值是否不同（规范化 None/Decimal/float 比较）。"""
        if old_val is None and new_val is None:
            return False
        if old_val is None or new_val is None:
            return True
        # 数值比较：统一 float
        try:
            return float(old_val) != float(new_val)
        except (TypeError, ValueError):
            return str(old_val) != str(new_val)

    # ------------------------------------------------------------------
    # 获取附注
    # ------------------------------------------------------------------
    async def _project_scope_columns(self, project_id: UUID) -> tuple[str | None, str | None]:
        """``(template_type, report_scope)``；读不到 / 形态不对 ⇒ ``(None, None)``（不过滤）。

        口径源**复用生成链已有的那一个**：``_get_project_basic_info``（wizard
        ``basic_info``）—— 与 ``_load_templates`` / ``_get_active_template_type``
        同源，真库 5 个正式项目逐项与 ``projects`` 两列一致。
        🔴 不在本层查 ``Project.report_scope``：母公司取数口径的单一真源约束
        （``test_parent_company_note_sourcing`` Property 20）禁止本层自拼
        ``(company_code, audit_year, report_scope)``，源码级判据按文本断言。

        fail-open 的理由：这是**读**侧过滤，失败时退回原行为（全量返回）不会丢数据；
        反过来若把异常当成「全部不适用」会让目录树整棵变空。

        🔴 fail-open 必须连事务一起降级：PG 上一条语句失败后事务进入 aborted，
        只吞异常不回滚到保存点的话，**同一请求后续每条语句都会
        `InFailedSQLTransactionError`** —— 调用方看到的不是「降级后照常返回」，而是 500。
        （实测形态：共享库缺 `projects.amount_unit` 时，附注目录树整条请求 500。）
        所以这里把读取放进 `begin_nested()`，失败回滚到保存点再降级。

        `begin_nested` 按能力取：本函数有若干调用方传的是只实现了 ``execute`` 的测试替身
        （`SimpleNamespace`），它们背后没有事务、也就没有需要保护的东西；真实
        ``AsyncSession`` 一定有这个方法。保存点真的起作用这件事由真库用例
        ``test_aql_notes_tree_savepoint_pg.py`` 钉住（去掉保存点即打红）。
        """
        begin_nested = getattr(self.db, "begin_nested", None)
        savepoint = await begin_nested() if begin_nested is not None else None
        try:
            basic_info = await self._get_project_basic_info(project_id)
        except Exception as err:  # pragma: no cover - 读侧降级
            if savepoint is not None:
                await savepoint.rollback()
            logger.warning("notes tree: resolve project scope failed for %s: %s", project_id, err)
            return None, None
        else:
            if savepoint is not None:
                await savepoint.commit()
        if not isinstance(basic_info, dict):
            return None, None
        template_type = basic_info.get("template_type")
        scope = basic_info.get("report_scope")
        if not isinstance(template_type, str):
            return None, None
        return template_type, scope if isinstance(scope, str) else None

    async def get_notes_tree(
        self,
        project_id: UUID,
        year: int,
    ) -> list[dict]:
        """获取附注目录树（按项目口径过滤：单体项目不返回合并专属章节）。

        🔴 2026-09-30：原实现直接返回 DB 全部未删行、不看口径。附注生成本身按模板
        scope 过滤，但底稿披露同步是另一条写入口（从不过滤）⇒ 单体项目里被同步写进了
        「合并范围的变化」「母公司财务报表主要项目注释」等合并专属章节，目录树原样显示。
        读侧与 Word 导出（``note_applies_to_report_scope``）、生成侧
        （``filter_template_sections``）改为同一判据 ``section_allowed_for_project``。
        """
        from app.services.note_section_catalog import section_allowed_for_project

        result = await self.db.execute(
            sa.select(DisclosureNote)
            .where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.is_deleted == sa.false(),
            )
            .order_by(DisclosureNote.sort_order)
        )
        notes = result.scalars().all()
        template_type, report_scope = await self._project_scope_columns(project_id)
        if template_type is not None:
            notes = [
                n
                for n in notes
                if section_allowed_for_project(n.note_section, template_type, report_scope)
            ]
        # has_data：与 NoteWordExporter._has_content 收敛为同一共享 helper
        # （note_content_utils.note_has_data，单一真源），防"附注树标记≠Word 导出结果"漂移
        # （spec disclosure-notes-selective-generation Req2）。is_empty(not_applicable)→false。
        from app.services.note_content_utils import note_has_data

        return [
            {
                "id": str(n.id),
                "note_section": n.note_section,
                "section_title": n.section_title,
                "account_name": n.account_name,
                "content_type": n.content_type.value if n.content_type else None,
                "status": "not_applicable" if n.is_empty else (n.status.value if n.status else "draft"),
                "sort_order": n.sort_order, "has_data": note_has_data(n),
                "is_stale": bool(getattr(n, "is_stale", False)), "stale_source": getattr(n, "stale_source", None),
            }
            for n in notes
        ]

    async def get_note_detail(
        self,
        project_id: UUID,
        year: int,
        note_section: str,
    ) -> DisclosureNote | None:
        """获取指定附注章节详情

        如果 table_data 为空但模板有表格定义，自动从模板重建表格结构。
        """
        result = await self.db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.note_section == note_section,
                DisclosureNote.is_deleted == sa.false(),
            )
        )
        note = result.scalar_one_or_none()

        # 自动修复：table_data 为空时从模板重建
        if note and not note.table_data and note.content_type in (ContentType.table, ContentType.mixed):
            try:
                template_type = "soe"
                if note.source_template and "listed" in str(note.source_template):
                    template_type = "listed"
                templates = await self._load_templates(project_id, template_type)
                tmpl = next((t for t in templates if t.get("note_section") == note_section), None)
                if tmpl:
                    table_data = await self._build_section_table_data(
                        project_id,
                        year,
                        tmpl,
                        content_type_str=tmpl.get("content_type"),
                        text_sections=tmpl.get("text_sections", []),
                    )
                    if table_data:
                        note.table_data = table_data
                    if note.table_data:
                        from sqlalchemy.orm.attributes import flag_modified
                        flag_modified(note, "table_data")
                        await self.db.flush()
                        await self.db.commit()
            except Exception as e:
                logger.warning("auto rebuild table_data failed for %s: %s", note_section, e)

        return note

    async def get_template_structure(
        self,
        project_id: UUID,
        year: int,
        note_section: str,
        *,
        table_name: str | None = None,
        table_index: int | None = None,
    ) -> dict | None:
        """获取附注章节某张表的原始模板结构（「🔄 恢复模板结构」用，Requirements 38.5 / 38.6）。

        多表章节按当前表的表名 / 序号找模板里的同一张表，找不到返回 None（不拿章节第一张表顶，
        见 ``note_template_structure``）；返回表头、逐列定义与行（仅结构，不含项目数据）。
        """
        from app.services.note_template_structure import pick_template_table, template_structure

        template_type = await self._get_active_template_type(project_id)
        templates = await self._load_templates(project_id, template_type)
        tmpl = next((t for t in templates if t.get("note_section") == note_section), None)
        if not tmpl:
            return None
        tables_list = tmpl.get("tables", [])
        if tables_list:
            tbl = pick_template_table(tables_list, table_name=table_name, table_index=table_index)
            return template_structure(tbl) if tbl is not None else None
        # 单表格模板（旧格式）：只有一张表，表名没有意义
        table_template = tmpl.get("table_template") or {}
        if isinstance(table_template, dict) and table_template:
            return template_structure({**table_template, "name": ""})
        return None

    async def update_note(
        self,
        note_id: UUID,
        table_data: dict | None = None,
        text_content: str | None = None,
        guidance_text: str | None = None,
        status: NoteStatus | None = None,
        *,
        user_id: UUID | None = None,
        expected_digest: str | None = None,
    ) -> DisclosureNote | None:
        """更新附注章节内容；有字段要改就盖「最近一次编辑」（``note_edit_stamp``，第 24 组）。

        2026-11-06 起经 ``mutate_note_by_id`` 统一内核写入（C2 收口）：PG 下
        ``pg_advisory_xact_lock`` + ``FOR UPDATE`` + ``deepcopy(table_data)`` +
        按稳定 hash 判 changed，一处 flag_modified + 一次 UPDATE；外部签名、
        pushed_row_violations 409 语义、note_edit_stamp 戳章行为完全不变。

        2026-11-26（穿透复盘 P0/P2）：
        - ``expected_digest``：跨会话 CAS。携带时在锁内与当前内容摘要比对，不匹配抛
          409 ``NOTE_CONTENT_CONFLICT``（带当前摘要与当前内容）；缺省保持旧语义，
          自动写入 / AI 写回不受影响。摘要函数 ``note_content_digest``。
        - 无变化去噪：四个业务字段与库中逐项相等时**不**盖编辑时间（updated_at/by 不动），
          返回对象上带 ``content_changed=False``，路由据此跳过 NOTE_SECTION_SAVED 事件。

        Validates: Requirements 4.10
        """
        from app.services.disclosure.note_section_write_kernel import mutate_note_by_id
        from app.services.note_content_digest import note_content_digest, note_content_conflict
        from app.services.note_edit_stamp import stamp_note_edit
        from app.services.note_formula_provenance import replace_keeping_server_sidecars
        from app.services.note_pushed_row_guard import PUSHED_ROW_PROTECTED, pushed_row_violations

        captured: dict[str, DisclosureNote | None] = {"note": None}
        # 先取当前值做 CAS 与无变化判定：在锁内、与写入同一事务，避免 TOCTOU。
        current = await self._load_note_by_id(note_id)
        if current is None:
            return None
        if expected_digest is not None:
            current_digest = note_content_digest(
                current.text_content, current.table_data,
            )
            if expected_digest != current_digest:
                raise note_content_conflict(current)

        def _field_changed() -> bool:
            if table_data is not None and table_data != current.table_data:
                return True
            if text_content is not None and text_content != current.text_content:
                return True
            if guidance_text is not None and guidance_text != current.guidance_text:
                return True
            if status is not None and status != current.status:
                return True
            return False

        changed = _field_changed()

        def _mutator(note: DisclosureNote, workspace: dict[str, Any]) -> None:
            captured["note"] = note
            # 集团下推固定行保护：在**原 note.table_data** 与**传入 new table_data**
            # 之间比较，和历史口径保持一致（workspace 是 note.table_data 的 deepcopy，
            # 这里刻意**不**用 workspace 比，避免 mutator 本身的 deepcopy 隔离影响判定）。
            if table_data is not None:
                if bad := pushed_row_violations(note.table_data, table_data):
                    raise HTTPException(status_code=409, detail={
                        "error_code": PUSHED_ROW_PROTECTED, "rows": bad,
                        "message": "集团下推的固定行不能删除、改名或去掉下推标记：" + "、".join(
                            f"「{v['table']}」{v['row']}（{v['problem']}）" for v in bad[:5]) + (" 等" if len(bad) > 5 else "")})

            if changed and any(v is not None for v in (table_data, text_content, guidance_text, status)):
                stamp_note_edit(note, user_id)

            if table_data is not None:
                # 内核按 workspace 的新旧 hash 比较；直接把 workspace 内容替换成 new table_data
                replace_keeping_server_sidecars(workspace, table_data)
            if text_content is not None:
                note.text_content = text_content
            if guidance_text is not None:
                note.guidance_text = guidance_text
            if status is not None:
                note.status = status

        result = await mutate_note_by_id(self.db, note_id=note_id, mutator=_mutator)
        if result is None:
            return None
        note = captured["note"]
        # 供路由判断是否发事件（dataclass 不可加属性 → 存到本实例字段）。
        self._last_update_changed = changed
        self._last_update_digest = note_content_digest(note.text_content, note.table_data)
        return note

    # ------------------------------------------------------------------
    # 事件处理器
    # ------------------------------------------------------------------
    async def on_reports_updated(self, payload: EventPayload) -> None:
        """监听 reports_updated 事件，触发附注增量更新。

        Validates: Requirements 8.1
        """
        logger.debug(
            "on_reports_updated: project=%s, accounts=%s",
            payload.project_id, payload.account_codes,
        )
        year = payload.year
        if not year:
            logger.warning("on_reports_updated: missing year, skipping")
            return

        await self.update_note_values(
            payload.project_id, year, payload.account_codes,
        )
        await self.db.flush()

    # ------------------------------------------------------------------
    # 上年数据查询（Phase 11 Task 5.1 / 5.2）
    # ------------------------------------------------------------------
    async def get_prior_year_data(
        self, project_id: UUID, year: int, note_section: str,
    ) -> dict | None:
        """查询上年（year-1）同一附注章节的 table_data，用于前端双列对比。"""
        prior_year = year - 1
        result = await self.db.execute(
            sa.select(DisclosureNote).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == prior_year,
                DisclosureNote.note_section == note_section,
                DisclosureNote.is_deleted == sa.false(),
            )
        )
        note = result.scalar_one_or_none()
        if note:
            return {
                "year": prior_year,
                "table_data": note.table_data,
                "text_content": note.text_content,
            }
        # 兜底：从上年试算表取审定数
        return await self._get_prior_from_trial_balance(project_id, prior_year, note_section)

    async def _get_prior_from_trial_balance(
        self, project_id: UUID, year: int, note_section: str,
    ) -> dict | None:
        """从上年试算表取审定数，构造简化的上年数据。"""
        # 通过 note_section 找到关联的科目编码（从种子数据映射）
        seed = _load_seed_data()
        account_codes: list[str] = []
        for section in seed.get("sections", []):
            if section.get("note_section") == note_section:
                account_codes = section.get("account_codes", [])
                break
        if not account_codes:
            return None

        result = await self.db.execute(
            sa.select(
                TrialBalance.standard_account_code,
                TrialBalance.audited_amount,
            ).where(
                TrialBalance.project_id == project_id,
                TrialBalance.year == year,
                TrialBalance.standard_account_code.in_(account_codes),
                TrialBalance.is_deleted == sa.false(),
            )
        )
        rows = result.all()
        if not rows:
            return None
        amounts = {r.standard_account_code: float(r.audited_amount or 0) for r in rows}
        return {"year": year, "table_data": None, "amounts": amounts}

    # ------------------------------------------------------------------
    # Sprint 2 Task 2.3 — CellTrace 溯源链端点支持（R3）
    # ------------------------------------------------------------------
    async def trace_cell(
        self,
        note_id: UUID,
        row_idx: int,
        col_idx: int,
        *,
        table_index: int = 0,
    ) -> dict:
        """单元格溯源 — 委托 disclosure_trace 模块。

        详细文档见 app.services.disclosure_trace.trace_cell
        """
        from app.services.disclosure_trace import trace_cell as _trace_cell

        return await _trace_cell(
            self.db, note_id, row_idx, col_idx,
            tb_cache=getattr(self, "_tb_cache", None), table_index=table_index,
        )

    @staticmethod
    def _expand_formula(binding: dict) -> str:
        """公式展开代理 — 委托 disclosure_trace 模块（保持测试兼容）。"""
        from app.services.disclosure_trace import _expand_formula
        return _expand_formula(binding)

