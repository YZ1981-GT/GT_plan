"""底稿渲染配置 —— 纯辅助函数与常量（从 wp_render_config.py 抽离）

行为保持一致的重构：本模块仅承载 wp_render_config.py 中自包含的纯/辅助逻辑
（sheet_type 推断、字段来源提取、schema 解包、模板路径解析、confirmation 初始数据、
自定义归类合成、语义注册表缓存）。原路由文件通过 re-import 使这些名字在其命名空间
内仍可解析，故所有既有调用点无需改动。

本模块 **不得** 从 wp_render_config.py 导入（避免循环依赖）。
"""

from __future__ import annotations

import re
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.procedure_models import ProcedureInstance
from app.models.workpaper_models import (
    WorkingPaper,
    WpSourceType,
)
from app.services.wp_classification_service import ClassificationResult

# confirmation 组件首次打开时的空初始数据（_format 标记让前端识别为新格式，显示可编辑空表）
_CONFIRMATION_FORMAT_MAP: dict[str, str] = {
    "confirmation-summary": "confirmation-v1",
    "confirmation-entity-verify": "entity-verify-v1",
    "confirmation-followup": "confirmation-followup-v1",
    "confirmation-diff-reconcile": "diff-reconcile-v1",
    "confirmation-diff-checklist": "diff-checklist-v1",
    "confirmation-alternative-d05": "alternative-d05-v1",
    "confirmation-alternative-d06": "alternative-d06-v1",
    "confirmation-alternative-f05": "alternative-f05-v1",
    "confirmation-alternative-f06": "alternative-f06-v1",
    "confirmation-diff-securities": "diff-securities-v1",
    "confirmation-diff-nonsecurities": "diff-nonsecurities-v1",
    "confirmation-alternative-g06": "alternative-g06-v1",
    "confirmation-alternative-h05": "alternative-h05-v1",
    "confirmation-alternative-k05": "alternative-k05-v1",
    "confirmation-alternative-k06": "alternative-k06-v1",
    "confirmation-reliability": "reliability-v1",
    "confirmation-fraud-risk": "fraud-risk-d08-v1",
    # E0-6 理财产品发函记录表（专属组件，见前端 confirmation/wealthList/）
    "confirmation-wealth-list": "wealth-list-v1",
}


def _confirmation_initial_data(component_type: str) -> dict:
    """为 confirmation 精细组件生成空的新格式初始数据。

    前端组件检测 `_format` 字段 → 识别为新格式 → 显示可编辑空表。
    无 `_format` 则前端降级为"旧格式只读"（设计意图：区分新旧数据）。
    """
    fmt = _CONFIRMATION_FORMAT_MAP.get(component_type, "confirmation-v1")
    return {"_format": fmt, "rows": [], "sampling": {}, "notes": {}, "conclusion": {}}


# ─── 函证覆盖率 population（科目审定总额）解析与注入 ──────────────────────────
# 中文科目名 → TB 标准科目编码前缀（confirmation 相关科目 canonical 子集）
_ACCOUNT_TYPE_TO_CODE_PREFIX: dict[str, str] = {
    "库存现金": "1001", "银行存款": "1002", "其他货币资金": "1012",
    "应收票据": "1121", "应收账款": "1122", "预付账款": "1123",
    "其他应收款": "1221", "长期应收款": "1531",
    "应付票据": "2201", "应付账款": "2202", "预收账款": "2203",
    "其他应付款": "2241", "合同负债": "2203",
    "短期借款": "2001", "长期借款": "2501",
}


async def _resolve_confirmation_population(
    db: AsyncSession,
    project_id: UUID | str,
    year: int | None,
    rows: list[dict],
) -> float | None:
    """从函证行的科目类型解析科目审定总额（Σ 相关科目 trial_balance 审定）。

    - 中文科目名（account_type）→ 编码前缀 → SUM(audited_amount) LIKE '前缀%'。
    - 每前缀净额取绝对值后累加（科目账面余额量级；trial_balance v2 本为自然正数，abs 为安全兜底）。
    - 无法映射任一前缀 / year 缺失 / SUM 为 0 → None（Skip-on-missing，不臆测、不返回 0 冒充）。
    - 查询异常 → None（fail-open，不阻断渲染）。
    """
    if not rows or year is None:
        return None
    types = {str(r.get("account_type") or "").strip() for r in rows if isinstance(r, dict)}
    prefixes = {p for t in types if (p := _ACCOUNT_TYPE_TO_CODE_PREFIX.get(t))}
    if not prefixes:
        return None
    total = 0.0
    matched = False
    try:
        for prefix in prefixes:
            result = await db.execute(
                sa.text(
                    "SELECT SUM(audited_amount) AS s FROM trial_balance "
                    "WHERE project_id = :pid AND year = :year AND is_deleted = false "
                    "AND standard_account_code LIKE :pat"
                ),
                {"pid": str(project_id), "year": year, "pat": f"{prefix}%"},
            )
            s = result.scalar()
            if s is not None:
                matched = True
                total += abs(float(s))
    except Exception:  # noqa: BLE001 — 取数失败不阻断渲染
        return None
    if not matched or total <= 0:
        return None
    return total


async def _inject_confirmation_population(
    db: AsyncSession,
    project_id: UUID | str,
    year: int | None,
    sheet_html_data: dict,
) -> None:
    """向 confirmation-summary 的 htmlData 加法式注入 project_context.population_amount。

    - 仅处理含 confirmation-v1 rows 的 dict；不改 rows/_format/其它字段（additive）。
    - population 不可解析 → 注入 null（前端据此显示"不可用"，不用 0 冒充）。
    """
    if not isinstance(sheet_html_data, dict):
        return
    rows = sheet_html_data.get("rows")
    population = await _resolve_confirmation_population(
        db, project_id, year, rows if isinstance(rows, list) else []
    )
    ctx = sheet_html_data.setdefault("project_context", {})
    if isinstance(ctx, dict):
        ctx["population_amount"] = population


async def _inject_h0_book_amounts(
    db: AsyncSession,
    project_id: UUID | str,
    year: int | None,
    wp_code: str | None,
    sheet_html_data: dict,
) -> None:
    """向 **H0-1** 的 ``confirmation-summary`` htmlData 加法式注入按品种账面金额。

    用于源模板 `函证结果汇总表H0-1` 下区「一、函证情况」矩阵 R30
    「本期（期末）账面金额」行的自动取数（可手工覆盖）。

    🔴 **为什么走加法式注入而不是 RENDERER_DISPATCH**：
    ``confirmation-summary`` 是 **七枢纽共享** componentType，注册进
    ``RENDERER_DISPATCH`` 会让 D0/E0/F0/G0/K0/L0 的载荷一起改道。本函数沿用
    :func:`_inject_confirmation_population` 的通道，并按 ``wp_code`` 前缀门控。

    契约（h0-confirmation-source-fidelity-and-linkage R3.5/R3.6/Property 10）：
    - ``wp_code`` 前缀非 ``H0`` → 直接 return（其余六枢纽载荷逐字节不变）
    - 只写 ``project_context.h0_book_amounts`` / ``h0_book_source_codes``，
      不改 ``rows``/``_format``/其它字段
    - 「注入整体失败」与「解析成功但本项目无此科目」必须可区分：
      前者**键不存在**，后者键存在且值为 ``None``（前端分别渲染
      「未取数（可手填）」与「本项目无此科目」）
    """
    if not isinstance(sheet_html_data, dict):
        return
    if not str(wp_code or "").strip().upper().startswith("H0"):
        return

    from app.services.four_table.h0_book_amounts import (
        ResolverContext,
        resolve_h0_book_amounts,
    )

    result = await resolve_h0_book_amounts(
        ResolverContext(db=db, project_id=project_id, year=year)
    )
    ctx = sheet_html_data.setdefault("project_context", {})
    if not isinstance(ctx, dict):
        return
    ctx["h0_book_amounts"] = result.amounts
    ctx["h0_book_source_codes"] = result.source_codes
    if result.conflicts:
        ctx["h0_book_conflicts"] = result.conflicts


async def _inject_l0_book_amounts(
    db: AsyncSession,
    project_id: UUID | str,
    year: int | None,
    wp_code: str | None,
    sheet_html_data: dict,
) -> None:
    """向 **L0-1** 的 ``confirmation-summary`` htmlData 加法式注入按品种账面金额。

    用于源模板 `函证结果汇总表L0-1` 下区「一、函证情况」矩阵 `E30`/`F30`
    「本期（期末）账面金额」两格的自动取数（可手工覆盖）。L0 恰 2 个品种
    （源 `E29 长期应付款` / `F29 应付债券`），无 ``……`` 可扩位。

    🔴 **为什么走加法式注入而不是 RENDERER_DISPATCH**：
    ``confirmation-summary`` 是 **七枢纽共享** componentType，注册进
    ``RENDERER_DISPATCH`` 会让 D0/E0/F0/G0/H0/K0 的载荷一起改道。本函数沿用
    :func:`_inject_confirmation_population` 的通道，并按 ``wp_code`` 前缀门控
    （门控**早于**取数调用，避免为其余六枢纽白跑 DB 查询）。

    契约（l0-confirmation-source-alignment R3.3/R3.4/R10.1/R10.2 · Property 12）：
    - ``wp_code`` 前缀非 ``L0`` → 直接 return（其余六枢纽载荷逐字节不变）
    - 只写 ``project_context.l0_book_amounts`` / ``l0_book_source_codes``，
      不改 ``rows``/``_format``/其它字段
    - 「注入整体失败」与「解析成功但本项目无此科目」必须可区分：
      前者**键不存在**，后者键存在且值为 ``None``（前端分别渲染
      「未取数（可手填）」与「本项目无此科目」）→ 前端 **不得写 ``?? {}`` 兜底**，
      那会把前者变成后者，让全部品种显示「本项目无此科目」
    """
    if not isinstance(sheet_html_data, dict):
        return
    # 🔴 门控**早于**取数调用 —— 否则会为其余六枢纽白跑一轮 tb_balance 查询，
    #    且 `project_context` 会被塞进 L0 专属键（波及 D0/E0/F0/G0/H0/K0 载荷）。
    if not str(wp_code or "").strip().upper().startswith("L0"):
        return

    from app.services.four_table.l0_book_amounts import (
        ResolverContext,
        resolve_l0_book_amounts,
    )

    result = await resolve_l0_book_amounts(
        ResolverContext(db=db, project_id=project_id, year=year)
    )
    ctx = sheet_html_data.setdefault("project_context", {})
    if not isinstance(ctx, dict):
        return
    ctx["l0_book_amounts"] = result.amounts
    ctx["l0_book_source_codes"] = result.source_codes
    if result.conflicts:
        ctx["l0_book_conflicts"] = result.conflicts


def inject_applicable_standards(sheets: list[dict], standards: list[str]) -> int:
    """向每个 sheet 的 ``html_data.project_context`` 统一注入 ``applicable_standards``。

    🔴 为什么统一注入：各 render 策略**各写一份** ``_load_project_context``（60+ 份），
    多数根本不下发适用准则；I1~I6 下发的是**原始 v2 对象**
    （``{entity_type, scope, stage}``），而前端 ``normalizeApplicableStandards``
    只认字符串/数组/``{type|code|value}`` → 拿到对象直接返回 ``[]``，门控恒空：
    D3 两版披露 Tab 对所有项目都显示「当前项目不适用…」（用户不可达），
    其余循环则门控恒开（允许在国企项目编辑上市 Tab，数据写进错误章节）。

    统一注入是**覆盖式**（不是 setdefault）：策略层残留的 v2 对象必须被规范列表替换，
    否则前端仍归一成 ``[]``。

    Args:
        sheets: render-config 的 sheets 列表（就地修改）
        standards: :func:`derive_applicable_standards` 的输出（字符串列表）

    Returns:
        实际注入的 sheet 数（供日志/测试断言）

    Spec: applicable-standards-frontend-wiring R1.2 / R4.3
    """
    if not standards:
        return 0
    injected = 0
    for sheet in sheets:
        if not isinstance(sheet, dict):
            continue
        html_data = sheet.get("html_data")
        if not isinstance(html_data, dict):
            continue
        ctx = html_data.setdefault("project_context", {})
        if not isinstance(ctx, dict):
            continue
        ctx["applicable_standards"] = list(standards)
        injected += 1
    return injected


# ─── 同请求 memo 与共享载荷（spec platform-perf-hotspots R1 / R2）──────────────

# D 循环渲染器：输出与具体页签无关（只读 wp_id / project_id / year / business_category，
# d1 / d2 另写一个 html_data["sheet_name"]），但不在整册专属集合里 ⇒ 原先每个页签重跑一次
# （D2 一次 render-config 跑 15 遍：checklist_responses / 项目 / 关联方 / 试算表取数各 15 次）。
# 同一请求内按 componentType 只跑一次，其余页签复用并补本页 sheet_name（_memo_hit_html_data）。
# 守卫：test_render_config_workbook_scoped_memo.py 用 AST 钉住这些渲染器不读页签相关字段。
_WORKBOOK_SCOPED_RENDERERS: frozenset[str] = frozenset({
    "d1-notes-receivable",
    "d2-accounts-receivable",
    "d3-prepaid-accounts",
    "d4-operating-revenue",
    "d5-receivables-financing",
    "d6-contract-assets",
    "d7-contract-liabilities",
})


def _memo_hit_html_data(memoized: dict, component_type: str, sheet_name: str) -> dict:
    """memo 命中时本页签的 html_data。

    整册专属组件沿用原行为（同一对象，html_data.sheet_name 是第一页的名字）；
    D 循环渲染器的结果带 sheet_name 时换成本页名字（浅拷贝，大块载荷按引用复用），
    与逐页重跑的输出逐键相同。
    """
    if component_type in _WORKBOOK_SCOPED_RENDERERS and "sheet_name" in memoized:
        return {**memoized, "sheet_name": sheet_name}
    return memoized


_SHARE_CONTAINER_TYPES = (dict, list, tuple, set)


def _html_share_key(html_data: dict) -> tuple | None:
    """分组键：除 sheet_name 外每个键的值，容器按对象身份、标量按类型 + 值。

    没有非空容器的（如 OnlyOffice 占位 ``{"onlyoffice": True, "sheet_name": …}``）不参与共享。
    """
    parts: list[tuple] = []
    has_payload = False
    for key, value in html_data.items():
        if key == "sheet_name":
            continue
        if isinstance(value, _SHARE_CONTAINER_TYPES):
            parts.append((key, "id", id(value)))
            has_payload = has_payload or len(value) > 0
            continue
        try:
            hash(value)
        except TypeError:
            parts.append((key, "id", id(value)))
            continue
        parts.append((key, type(value).__name__, value))
    return tuple(parts) if has_payload else None


def share_duplicated_html_data(response: dict) -> dict:
    """R1：内容相同（只差 sheet_name）的页签 html_data 只下发一份。

    线上形状：顶层 ``shared_html_data: {"h1": {...}}``（去掉 sheet_name）；同组页签的
    ``html_data`` 只留 ``sheet_name``（原先没有就为空对象），并带 ``html_data_ref: "h1"``。
    前端 ``expandSharedHtmlData`` 逐页 ``{...structuredClone(shared[ref]), ...html_data}`` 还原。

    分组只认对象身份（memo 产出的页签：整册专属的同一对象、D 循环的 ``{**memo, sheet_name}``），
    不序列化比较 —— 内容碰巧相同的独立对象照旧各自下发。不改入参：返回新 dict，
    没有可共享的页签时原样返回入参本身。只由路由在 ``share_html_data=1`` 时调用。
    """
    sheets = response.get("sheets")
    if not isinstance(sheets, list) or len(sheets) < 2:
        return response
    groups: dict[tuple, list[int]] = {}
    for index, sheet in enumerate(sheets):
        html_data = sheet.get("html_data") if isinstance(sheet, dict) else None
        if not isinstance(html_data, dict):
            continue
        share_key = _html_share_key(html_data)
        if share_key is not None:
            groups.setdefault(share_key, []).append(index)
    shared: dict[str, dict] = {}
    new_sheets = list(sheets)
    for members in groups.values():
        if len(members) < 2:
            continue
        ref = f"h{len(shared) + 1}"
        first = sheets[members[0]]["html_data"]
        shared[ref] = {key: value for key, value in first.items() if key != "sheet_name"}
        for index in members:
            html_data = sheets[index]["html_data"]
            rest = {"sheet_name": html_data["sheet_name"]} if "sheet_name" in html_data else {}
            new_sheets[index] = {**sheets[index], "html_data": rest, "html_data_ref": ref}
    if not shared:
        return response
    return {**response, "sheets": new_sheets, "shared_html_data": shared}


# 标准底稿编号判定：统一使用 ACNR grammar_v1 的 STANDARD_WP_CODE_RE (R12.2)
# 旧版 [A-I]\d 已修正为 [A-S]\d，覆盖 J~S 循环（R12.4, R12.5）
from app.services.acnr.grammar import is_standard_wp_code as _is_standard_wp_code_fn


# ─── sheet_type 推断辅助（Task 2.1: schema 显式 > 启发式 > null）─────────────

# 从 wp_generic_processor._detect_sheet_type 提取的启发式映射表
# 将旧式返回值（summary/detail/analysis/procedure 等）映射到 SheetContentType 枚举
_HEURISTIC_TO_SHEET_CONTENT_TYPE: dict[str, str] = {
    "summary": "audit_sheet",
    "detail": "detail_table",
    "analysis": "analysis",
    "procedure": "procedure",
    "adjustment": "adjustment",
    "disclosure": "disclosure",
    "movement": "detail_table",
    "aging": "analysis",
}


def _infer_sheet_type_from_schema(sheet_schema: dict | None, full_schema: dict | None) -> str | None:
    """从 schema YAML 中提取显式 sheet_type（优先 per-sheet，否则顶层）。

    Returns:
        显式配置的 sheet_type 字符串，或 None（schema 未配置）。
    """
    # per-sheet schema 中有 sheet_type
    if isinstance(sheet_schema, dict) and sheet_schema.get("sheet_type"):
        return str(sheet_schema["sheet_type"])
    # 顶层 schema 有 sheet_type（单 sheet yaml）
    if isinstance(full_schema, dict) and full_schema.get("sheet_type"):
        return str(full_schema["sheet_type"])
    return None


def _infer_sheet_type_by_heuristic(sheet_name: str) -> str | None:
    """用中文关键词启发式推断 sheet_type（与 wp_generic_processor._detect_sheet_type 同口径）。

    Returns:
        SheetContentType 枚举字符串，或 None（无法推断）。
    """
    name = sheet_name or ""
    # 顺序很重要：更具体的关键词优先匹配
    if "函证" in name or "询证" in name:
        return "confirmation_summary"
    if "控制测试" in name:
        return "control_test"
    if "内控" in name and "了解" in name:
        return "control_understanding"
    if "控制" in name and "了解" in name:
        return "control_understanding"
    if "控制" in name and "测试" in name:
        return "control_test"
    if "审定" in name or "汇总" in name:
        return "audit_sheet"
    if "明细" in name or "清单" in name:
        return "detail_table"
    if "分析" in name or "测算" in name or "复核" in name:
        return "analysis"
    if "程序" in name:
        return "procedure"
    if "调整" in name:
        return "adjustment"
    if "披露" in name or "附注" in name:
        return "disclosure"
    if "结论" in name:
        return "conclusion"
    if "目录" in name or "索引" in name or "驾驶" in name or "控制台" in name:
        return "control_panel"
    return None


def _load_semantic_registry() -> dict:
    """加载 D1/D2 语义标注注册表（缓存于模块级变量）。"""
    global _SEMANTIC_REGISTRY_CACHE
    if _SEMANTIC_REGISTRY_CACHE is not None:
        return _SEMANTIC_REGISTRY_CACHE
    import json
    # schema 文件实际位于 backend/data/ledger_adapters/wp_render_schema/
    registry_path = Path(__file__).parent.parent.parent / "data" / "ledger_adapters" / "wp_render_schema" / "d1_d2_semantic_registry.json"
    if registry_path.exists():
        try:
            data = json.loads(registry_path.read_text(encoding="utf-8"))
            _SEMANTIC_REGISTRY_CACHE = data.get("sheets", {})
        except (json.JSONDecodeError, OSError):
            _SEMANTIC_REGISTRY_CACHE = {}
    else:
        _SEMANTIC_REGISTRY_CACHE = {}
    return _SEMANTIC_REGISTRY_CACHE


_SEMANTIC_REGISTRY_CACHE: dict | None = None


def _infer_sheet_type_from_registry(sheet_name: str) -> str | None:
    """从 D1/D2 语义标注注册表查找 sheet_type。"""
    registry = _load_semantic_registry()
    entry = registry.get(sheet_name)
    if entry and isinstance(entry, dict):
        st = entry.get("sheet_type")
        if st and isinstance(st, str):
            return st
    return None


def _resolve_sheet_type(
    sheet_schema: dict | None,
    full_schema: dict | None,
    sheet_name: str,
) -> str | None:
    """按优先级确定 sheet_type: schema 显式 > registry > 启发式 > None。"""
    # 1. schema 显式值
    explicit = _infer_sheet_type_from_schema(sheet_schema, full_schema)
    if explicit:
        return explicit
    # 2. 注册表（D1/D2 试点标注）
    registry_value = _infer_sheet_type_from_registry(sheet_name)
    if registry_value:
        return registry_value
    # 3. 启发式
    heuristic = _infer_sheet_type_by_heuristic(sheet_name)
    if heuristic:
        return heuristic
    # 4. 无法确定
    return None


def _extract_field_sources(sheet_schema: dict | None, full_schema: dict | None, sheet_name: str = "") -> dict:
    """从 schema YAML 或 registry 中提取 field_sources 配置。

    优先级: per-sheet schema > full schema > registry。

    Returns:
        字段来源配置 dict，或空 {}（schema 未配置）。
    """
    # per-sheet schema 中有 field_sources
    if isinstance(sheet_schema, dict) and isinstance(sheet_schema.get("field_sources"), dict):
        return sheet_schema["field_sources"]
    # 顶层 schema 有 field_sources（单 sheet yaml）
    if isinstance(full_schema, dict) and isinstance(full_schema.get("field_sources"), dict):
        return full_schema["field_sources"]
    # 注册表中查找 field_sources（Task 4.4）
    if sheet_name:
        registry = _load_semantic_registry()
        entry = registry.get(sheet_name)
        if entry and isinstance(entry, dict) and isinstance(entry.get("field_sources"), dict):
            return entry["field_sources"]
    return {}


async def _has_custom_procedure(
    db: AsyncSession, project_id: UUID, wp_code: str
) -> bool:
    from app.services.procedure_identity import normalize_wp_code
    wp_code = normalize_wp_code(wp_code) or ""
    n = (
        await db.execute(
            sa.select(sa.func.count())
            .select_from(ProcedureInstance)
            .where(
                ProcedureInstance.project_id == project_id,
                ProcedureInstance.wp_code == wp_code,
                ProcedureInstance.is_custom == True,  # noqa: E712
                ProcedureInstance.is_deleted == False,  # noqa: E712
            )
        )
    ).scalar() or 0
    return n > 0


def _looks_like_standard_wp_code(wp_code: str) -> bool:
    return _is_standard_wp_code_fn(wp_code)


async def _maybe_custom_classifications(
    db: AsyncSession,
    project_id: UUID,
    wp_code: str,
    wp_name: str | None,
    classifications: list,
    working_paper: WorkingPaper,
) -> list:
    """无模板归类时，为自定义程序/自建底稿合成 CUSTOM → componentType=custom。"""
    if classifications:
        return classifications
    use_custom = await _has_custom_procedure(db, project_id, wp_code)
    if not use_custom and working_paper.source_type == WpSourceType.manual:
        use_custom = not _looks_like_standard_wp_code(wp_code)
    if not use_custom:
        return classifications
    # sheet_name 与 parsed_data.html_data 的键一致（保存时用 wp_code 作 sheet 名）
    sheet_name = wp_code
    return [
        ClassificationResult(
            wp_code=wp_code,
            sheet_name=sheet_name,
            class_code="CUSTOM",
            class_="自定义底稿",
            scope="standalone",
            is_real_workpaper=True,
            delegated_module=None,
            render_schema_path=None,
            template_version_id=None,
        )
    ]


def _unpack_sheet_schema(schema_data: dict | None, sheet_name: str) -> dict | None:
    """按 sheet 名解包 schema（前端组件读顶层 sub_tables/fields）。"""
    if not isinstance(schema_data, dict):
        return None
    nested = schema_data.get("sheets")
    if isinstance(nested, dict) and sheet_name in nested:
        per_sheet = nested[sheet_name]
        if isinstance(per_sheet, dict):
            merged = {k: v for k, v in schema_data.items() if k != "sheets"}
            merged.update(per_sheet)
            return merged
    if schema_data.get("sub_tables") or schema_data.get("fields"):
        return schema_data
    return None


def _resolve_template_path(working_paper, wp_code: str) -> str | None:
    """模板文件路径：优先 file_path，否则回退 wp_templates 库。

    0 字节实例文件按缺失处理（xlsx / docx 都是 zip，0 字节不可能可读）：和平药房 2026-06-18
    批量生成过 24 个 0 字节占位文件，原先命中 is_file() 就不回退，A16-1 等结构化视图一律
    「模板解析失败」（spec page-4xx-and-open-without-write R4.2）。
    """
    fp = working_paper.file_path
    try:
        if fp and Path(fp).is_file() and Path(fp).stat().st_size > 0:
            return fp
    except OSError:
        pass
    try:
        from app.services.wp_template_init_service import find_template_file_any
        t = find_template_file_any(wp_code)
        return str(t) if t else fp
    except Exception:  # noqa: BLE001
        return fp


# ---------------------------------------------------------------------------
# Canonical sheet identity helpers（guidance Task 10 — 被测试契约引用）
# 原在 wp_render_config.py 末尾，原样移入（该文件 re-import，引用路径不变）。
# ---------------------------------------------------------------------------


# 嵌入编码提取：比 _SHEET_CODE_RE（末尾锚定、仅大写尾字母）更宽泛，
# 允许编码在 sheet_name 中间、小写字母尾缀（如 D0-4b、F1-CONF）。
_EMBEDDED_CODE_RE = re.compile(r"([A-Z]\d+(?:-\d+)*(?:-?[A-Za-z]+)?)")


def annotate_sheet_identity(sheet: dict) -> dict:
    """为单个 render-config sheet dict 添加 canonical identity 字段（in-place）.

    - ``sheet_code``: 从 sheet_name 提取的标准编码，或保留显式值
    - ``sheet_code_reason``: 来源（explicit_code / embedded_code / no_canonical_code / whole_workbook）
    - ``whole_workbook``: 整册标记
    """
    whole = bool(sheet.get("whole_workbook", False))

    # whole_workbook 标记冲突检测
    if whole:
        if sheet.get("sheet_code") and str(sheet["sheet_code"]).strip():
            raise ValueError(
                f"whole_workbook=True 不应携带 sheet_code=null 以外的值，"
                f"实际 sheet_code={sheet['sheet_code']!r}"
            )
        sheet.setdefault("sheet_code", None)
        sheet["sheet_code_reason"] = "whole_workbook"
        sheet["whole_workbook"] = True
        return sheet

    sheet.setdefault("whole_workbook", False)

    # 已有显式 sheet_code
    existing_code = sheet.get("sheet_code")
    if existing_code is not None and str(existing_code).strip():
        # 检查 sheet_name 里的解析结果是否冲突
        parsed = _EMBEDDED_CODE_RE.search(sheet.get("sheet_name") or "")
        if parsed and parsed.group(1) != str(existing_code).strip():
            raise ValueError(
                f"sheet_name 中的解析结果 {parsed.group(1)!r} 与 "
                f"显式 sheet_code {existing_code!r} 冲突（解析结果冲突）"
            )
        sheet["sheet_code_reason"] = "explicit_code"
        return sheet

    # 从 sheet_name 提取
    name = sheet.get("sheet_name") or ""
    m = _EMBEDDED_CODE_RE.search(name)
    if m:
        sheet["sheet_code"] = m.group(1)
        sheet["sheet_code_reason"] = "embedded_code"
    else:
        sheet["sheet_code"] = None
        # 保留调用方已设置的 reason（如 virtual_sheet_without_standard_code）
        if not sheet.get("sheet_code_reason"):
            sheet["sheet_code_reason"] = "no_canonical_code"

    return sheet


def annotate_sheet_identities(
    sheets: list[dict],
    parent_wp_code: str | None = None,
) -> list[dict]:
    """对 sheet 列表批量标注 canonical identity（in-place，返回原列表）."""
    from app.services.guidance_render_identity import (
        annotate_sheet_canonical_identity,
    )

    for sheet in sheets:
        annotate_sheet_identity(sheet)
        if parent_wp_code:
            annotate_sheet_canonical_identity(sheet, parent_wp_code=parent_wp_code)
    return sheets
