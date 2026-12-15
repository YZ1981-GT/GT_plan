"""A-程序表中控台生成策略

当 a-program-console / a1-dashboard / a2-adjustment-console / a3-consolidation-console
类型的 sheet 无持久化 programs 时，从模板 xlsx 或 procedure_table_templates 生成程序清单。
返回结构与 GtAProgramConsole.vue 的 AProgramHtmlData 接口一致。
"""

from __future__ import annotations

import copy
import logging

import sqlalchemy as sa

from ._context import RenderContext

logger = logging.getLogger(__name__)


from app.services.wp_program_sub_steps import enrich_program_row, parse_sub_steps


async def _generate_a_program_data(
    file_path: str | None,
    sheet_name: str,
    existing: dict | None = None,
    *,
    db=None,
    project_id=None,
    wp_code: str | None = None,
    year: int | None = None,
    business_category: str = "C",
) -> dict:
    """当 a-program-console sheet 无持久化 programs 时，生成程序清单。

    两条数据源（优先级）：
    1. **procedure_table_templates.json 自动汇总**（A1~A17）：当 wp_code 命中模板且
       提供了 db+project_id 时，用 `ProcedureTableService` 生成带自动值的程序行
       （如 A2 的 AJE/RJE/Passed 笔数实时统计），summary 拼进 program_desc，
       ref_index 作为 linked_workpapers 渲染可点击索引 chip。
    2. **模板 xlsx 提取**（兜底）：无匹配模板或缺 db 时，从底稿 xlsx 解析程序清单。

    返回结构与 GtAProgramConsole.vue 的 AProgramHtmlData 接口一致。
    解析失败 / 文件缺失 → programs 为空列表（前端仍显示空态，不报错）。
    """
    from app.services.wp_program_extract import extract_program_rows

    programs: list[dict] = []

    # ─── 优先：procedure_table 模板 + 自动汇总（A1~A17 接线） ─────────────
    if db is not None and project_id is not None and wp_code:
        try:
            from app.services.procedure_table_auto_service import (
                ProcedureTableService,
                get_template,
            )

            if get_template(wp_code) is not None:
                svc = ProcedureTableService(db)
                table = await svc.get_procedure_table(
                    project_id, year or 0, wp_code, business_category
                )
                for it in table.get("items", []):
                    summary = it.get("summary")
                    desc = it.get("content", "")
                    applicable = it.get("applicable")
                    status = "not_applicable" if applicable == "na" else "pending"
                    # 解析子程序步骤：content 中 \n（N）... 格式为子步骤
                    parent_desc, sub_steps = parse_sub_steps(desc)
                    programs.append({
                        "id": f"row-{it.get('seq')}",
                        "program_no": it.get("seq"),
                        "program_desc": parent_desc,
                        "program_category": it.get("category") or it.get("program_category") or "",
                        "assertions": {},
                        "linked_workpapers": it.get("ref_index", "") or "",
                        "status": status,
                        "phase": it.get("phase"),
                        "summary": summary or "",
                        "sub_steps": sub_steps,
                    })
        except Exception as e:  # noqa: BLE001 — 降级到 xlsx 提取，不阻塞渲染
            logger.warning("A-程序表模板自动汇总失败 %s: %s", wp_code, e)
            programs = []
            # 事务可能已 aborted → rollback 恢复
            if db is not None:
                try:
                    await db.rollback()
                except Exception:
                    pass

    # ─── 兜底：从模板 xlsx 提取 ─────────────────────────────────────────
    if not programs and file_path:
        try:
            programs = extract_program_rows(file_path, sheet_name)
            programs = [enrich_program_row(p) for p in programs]
        except Exception as e:  # noqa: BLE001 — 降级不阻塞渲染
            logger.warning("A-程序表提取失败 %s/%s: %s", file_path, sheet_name, e)
            programs = []

    # ─── 兜底 2：按 sheet 级编码重新解析模板文件后再提取 ─────────────────
    # 多文件科目（如 F2）的父码模板可能不含该程序表 sheet（F2-55A 位于
    # "F2-55至F2-58 合同履约成本.xlsx"），用 sheet 编码定位真正来源文件。
    if not any(p.get("program_desc", "").strip() for p in programs) and wp_code:
        try:
            from app.services.wp_template_finder import find_template_file_any

            alt_path = find_template_file_any(wp_code)
            if alt_path and str(alt_path) != (file_path or ""):
                alt_programs = extract_program_rows(str(alt_path), sheet_name)
                alt_programs = [enrich_program_row(p) for p in alt_programs]
                if any(p.get("program_desc", "").strip() for p in alt_programs):
                    programs = alt_programs
                    file_path = str(alt_path)
        except Exception as e:  # noqa: BLE001 — 降级不阻塞渲染
            logger.warning("A-程序表按编码重解析失败 %s/%s: %s", wp_code, sheet_name, e)

    # 有效性检测：如果 extract_program_rows 提取的行全是空描述（无实质内容），
    # 说明该 sheet 不是程序表结构（如 D0-5/D0-6 替代程序检查表），清空让 grid_fallback 接管。
    if programs and not any(p.get("program_desc", "").strip() for p in programs):
        programs = []

    # ─── 终极兜底：程序行仍为空 → 从 xlsx 提取只读网格（至少显示模板原样） ──
    # 适用于：替代程序检查表(D0-5/D0-6)等非标准程序行结构的 sheet，
    # class_code 被标为 A- 但内容实际是表格型。
    grid_fallback: dict | None = None
    if not programs and file_path:
        try:
            from app.services.wp_grid_extract import extract_grid, strip_standard_header

            grid = extract_grid(file_path, sheet_name)
            if isinstance(grid, dict) and grid.get("cells"):
                grid_fallback = strip_standard_header(grid)
        except Exception as e:  # noqa: BLE001
            logger.debug("A-程序表 grid 兜底提取失败 %s/%s: %s", file_path, sheet_name, e)

    result: dict = {
        "programs": programs,
        "trim_decisions": [],
    }

    # 如果有 grid 兜底数据，标记供前端切换到只读网格模式渲染
    if grid_fallback:
        result["grid_fallback"] = grid_fallback

    # ─── 合并已保存的用户覆盖值（execution_summary / status） ─────────────
    if db is not None and project_id is not None and wp_code and programs:
        # 防御：前面 get_procedure_table 中 resolver 失败可能让事务 abort 且 rollback 被吞，
        # 需确保事务可用后再查询（InFailedSQLTransaction 根因修复）。
        # SQLAlchemy AsyncSession 中检测方式：尝试一个轻量 SQL，失败则 rollback。
        try:
            await db.execute(sa.text("SELECT 1"))
        except Exception:
            try:
                await db.rollback()
            except Exception:
                pass
        try:
            from app.services.field_override_service import FieldOverrideService
            override_svc = FieldOverrideService(db)
            overrides = await override_svc.get_batch(project_id, year or 0, program_override_scope(wp_code))
            for prog in programs:
                item_key = str(prog.get("program_no", ""))
                if item_key in overrides:
                    saved = overrides[item_key]
                    if "execution_summary" in saved:
                        prog["execution_summary"] = saved["execution_summary"]
                    if "status" in saved and saved["status"]:
                        prog["status"] = saved["status"]
        except Exception as e:  # noqa: BLE001
            logger.warning("加载程序表 override 失败 wp_code=%s: %s", wp_code, e)
            try:
                await db.rollback()
            except Exception:
                pass

    # 保留已有签字信息（若 sheet 之前存过部分数据）
    if existing and isinstance(existing.get("signatures"), list):
        result["signatures"] = existing["signatures"]
    return result


def program_override_scope(sheet_code: str) -> str:
    """程序表字段覆盖（状态 / 执行说明）的 scope：生成分支按它读，render 结果里的 ``override_scope`` 回传给前端按它写。

    🔴 写读必须同一个 scope：前端原来用传入的 sheetName 拼（整册嵌入时没传 ⇒ 写进 ``A1``；A 类顶层是「审计程序A7」这类表名），
    这里按表码读 ⇒ 用户改的状态 / 执行说明刷新后看不到（spec audit-year-calendar-fallback-ratchet R0）。
    """
    return f"procedure_table:{sheet_code}"


def resolve_program_template_code(sheet_name: str, wp_code: str) -> str:
    """提取程序表 sheet 级编码，并在循环前缀不一致时优先尝试父码推导。

    逻辑：
    1. 从 sheet_name 正则提取编码（如 "函证程序表F0A" → "F0A"）
    2. 若提取到的编码循环前缀与父 wp_code 循环前缀不同（如 F0A vs L0）,
       优先尝试 "{wp_code}A"（如 "L0A"），get_template 命中则用之
    3. get_template 未命中或循环前缀一致 → 返回原提取值
    4. 提取失败 → 回退父 wp_code

    保证零回归：同循环场景逐字不变；跨循环场景有模板才替换，否则回退原值（xlsx 兜底）。
    """
    import re as _re

    extracted = wp_code  # default fallback
    _m = _re.search(
        r"([A-Z]\d+(?:-\d+)?[A-Z](?:-\d+)*|[A-Z]\d+[A-Z](?:-\d+)*|[A-Z]\d+-\d+[A-Z]?)",
        sheet_name or "",
    )
    if _m:
        extracted = _m.group(1)

    # 解析循环前缀（字母+数字部分，如 F0/D2/L0）
    extracted_prefix_m = _re.match(r"([A-Z]\d+)", extracted)
    wp_code_prefix_m = _re.match(r"([A-Z]\d+)", wp_code)
    extracted_prefix = extracted_prefix_m.group(1) if extracted_prefix_m else ""
    wp_code_prefix = wp_code_prefix_m.group(1) if wp_code_prefix_m else ""

    if extracted_prefix and wp_code_prefix and extracted_prefix != wp_code_prefix:
        # 循环前缀不一致 → 优先尝试父码推导的 key
        from app.services.procedure_table_auto_service import get_template
        candidate = f"{wp_code}A"
        if get_template(candidate) is not None:
            return candidate
        # 候选无模板 → 回退原提取值（xlsx 兜底零回归）

    return extracted


async def render(ctx: RenderContext) -> dict | None:
    """返回 sheet_html_data，None 表示不变（使用已有）。

    仅当 a-program-console 类 sheet 尚无持久化 programs 数据时才自动生成：
    - programs：审计程序行列表（序号/描述/分类/认定/底稿索引）
    - trim_decisions：裁剪决策列表
    - signatures：已有签字信息（保留）

    数据源优先级：
    1. procedure_table_templates 自动汇总（A1~A17）
    2. 模板 xlsx 兜底提取
    """
    # 多文件聚合：程序表 sheet（如 D2 父码下的 "D2A 应收账款实质性程序表"）的
    # procedure_table 模板与模板文件应按 **sheet 级编码**（D2A）解析，而非父码 wp_code(D2)。
    # 使用 resolve_program_template_code 处理循环前缀不一致的场景（如 L0 的 "函证程序表F0A" → "L0A"）。
    _sheet_code = resolve_program_template_code(ctx.classification.sheet_name or "", ctx.wp_code)

    # 已有持久化 programs 数据则不重新生成——但若全是空描述且无用户编辑痕迹视同无效
    if isinstance(ctx.sheet_html_data, dict) and ctx.sheet_html_data.get("programs"):
        _persisted = ctx.sheet_html_data["programs"]
        # 有效性判定：有描述内容 OR 有用户编辑痕迹（status 非默认 pending/execution_summary 非空）
        _has_substance = any(
            p.get("program_desc", "").strip()
            or p.get("execution_summary", "").strip()
            or p.get("status") not in (None, "", "pending")
            for p in _persisted
        )
        if _has_substance:
            # 细裁投影：展示状态跟随程序行任务（只改本次响应的副本，不回写）。
            # 投影没改动也返回副本：前端要靠其中的 override_scope 决定字段覆盖写到哪
            projected = copy.deepcopy(ctx.sheet_html_data)
            await project_row_applicability(ctx, projected, _sheet_code)
            await project_sheet_trims(ctx, projected, _sheet_code)
            projected["override_scope"] = program_override_scope(_sheet_code)
            return projected
        # 全空描述且无编辑 → 继续重新生成（grid_fallback 接管）
    # 程序表内容来自 sheet 自己的来源模板（聚合 source_files），否则全局模板路径
    _src_files = [f for f in (getattr(ctx, "source_files", None) or []) if f]
    _file_path = _src_files[0] if _src_files else ctx.template_file_path

    sheet_html_data = await _generate_a_program_data(
        file_path=_file_path,
        sheet_name=ctx.classification.sheet_name,
        existing=ctx.sheet_html_data if isinstance(ctx.sheet_html_data, dict) else None,
        db=ctx.db,
        project_id=ctx.project_id,
        wp_code=_sheet_code,
        year=ctx.year,
        business_category=ctx.business_category,
    )

    # procedure-delegation-notification / Task 4：叠加 task overlay（纯读，缺 task 标
    # materialization_required）。默认关闭（expand 阶段不改既有读语义），只有
    # PROCEDURE_ROW_TASKS_ENABLED=True 才注入；只读、失败降级、不阻塞渲染。
    await _apply_task_overlay(ctx, sheet_html_data)
    await project_row_applicability(ctx, sheet_html_data, _sheet_code)
    await project_sheet_trims(ctx, sheet_html_data, _sheet_code)
    sheet_html_data["override_scope"] = program_override_scope(_sheet_code)

    return sheet_html_data


async def project_sheet_trims(ctx: RenderContext, sheet_html_data: dict, template_code: str) -> bool:
    """表级裁剪投影（spec c-class-one-click-trim R5）：引用的底稿表全部已裁、或程序行本身在 C 类清单里被裁的
    待执行行显示为不适用（理由带前缀）；条件不再成立时复原。只读、失败不阻塞渲染；返回是否改动。"""
    from app.services.sheet_trim_state import project_program_trims, try_load_sheet_trim_state

    programs = sheet_html_data.get("programs") if isinstance(sheet_html_data, dict) else None
    if not programs:
        return False
    state = await try_load_sheet_trim_state(ctx.db, ctx.project_id)
    return project_program_trims(state, programs, template_code) if state is not None else False


async def project_row_applicability(ctx: RenderContext, sheet_html_data: dict, template_code: str) -> bool:
    """细裁投影（spec procedure-trim-generation-delegation-chain 需求 6.3）：程序行任务的适用性决定展示状态。

    - 任务不适用 ⇒ 行 ``status=not_applicable``，``trim_reason`` = 最近一次控制台裁剪的理由；
    - 任务最近一次行级决定（控制台细裁 / 裁剪方案的行条目）是「恢复」而行仍是不适用 ⇒ 置 ``pending``（恢复后待重新
      执行）。粗裁级联与粗裁恢复执行不算（整张底稿的决定，粗裁期间底稿在回收站、页面没被改过）。
    没有任务、或任务没有行级决定的行不动（页面里原有的状态照旧）。只读、失败不阻塞渲染；返回是否改动。
    同一程序号对应多条任务时，任一不适用即不适用。
    """
    programs = sheet_html_data.get("programs") if isinstance(sheet_html_data, dict) else None
    wp_index_id = getattr(getattr(ctx, "working_paper", None), "wp_index_id", None)
    if not programs or ctx.db is None or ctx.project_id is None or wp_index_id is None:
        return False
    try:
        from app.models.procedure_models import ProcedureRowTask, ProcedureRowTaskHistory
        from app.services.procedure_row_trim_service import ROW_RESTORE_EVENTS, ROW_TRIM_EVENTS, normalize_program_no

        async with ctx.db.begin_nested():
            tasks = (await ctx.db.execute(sa.select(
                ProcedureRowTask.id, ProcedureRowTask.program_no, ProcedureRowTask.applicability_status,
            ).where(
                ProcedureRowTask.project_id == ctx.project_id,
                ProcedureRowTask.wp_index_id == wp_index_id,
                ProcedureRowTask.sheet_key == template_code,
                ProcedureRowTask.is_deleted == sa.false(),
                ProcedureRowTask.program_no.isnot(None),
            ))).all()
            events = (await ctx.db.execute(sa.select(
                ProcedureRowTaskHistory.task_id, ProcedureRowTaskHistory.event_type, ProcedureRowTaskHistory.reason,
            ).where(
                ProcedureRowTaskHistory.task_id.in_([t[0] for t in tasks]),
                ProcedureRowTaskHistory.event_type.in_(ROW_TRIM_EVENTS + ROW_RESTORE_EVENTS),
            ).order_by(ProcedureRowTaskHistory.lock_version.desc(),  # 同一任务按任务版本（创建时间是事务开始时间，
                       ProcedureRowTaskHistory.created_at.desc()))).all() if tasks else []  # 并发时先后不可靠）
    except Exception as e:  # noqa: BLE001 — 投影只读增强，失败不阻塞渲染
        logger.debug("program row applicability projection 跳过 wp_code=%s: %s", ctx.wp_code, e)
        return False

    latest: dict = {}
    for task_id, event_type, reason in events:
        latest.setdefault(task_id, (event_type, reason))
    by_no: dict[str, list] = {}
    for task_id, no, applicability in tasks:
        by_no.setdefault(normalize_program_no(no), []).append((applicability, latest.get(task_id)))

    changed = False
    for row in programs:
        group = by_no.get(normalize_program_no(row.get("program_no")))
        if not group:
            continue
        trimmed = [ev for app, ev in group if app == "not_applicable"]
        if trimmed:
            reason = next((ev[1] for ev in trimmed if ev and ev[0] == "trim_not_applicable" and ev[1]), None)
            if row.get("status") != "not_applicable" or (reason and row.get("trim_reason") != reason):
                row["status"] = "not_applicable"
                if reason:
                    row["trim_reason"] = reason
                changed = True
        elif row.get("status") == "not_applicable" and any(ev and ev[0] in ROW_RESTORE_EVENTS for _, ev in group):
            row["status"] = "pending"
            row.pop("trim_reason", None)
            changed = True
    return changed


async def _apply_task_overlay(ctx: RenderContext, sheet_html_data: dict) -> None:
    """纯读：把 ProcedureRowTask overlay 合并到 program 行（Design D3 / 需求 2.7）。

    绝不触发 upsert/materialize/任何写库；异常吞掉，渲染不受影响。
    """
    from app.core.config import settings

    if not getattr(settings, "PROCEDURE_ROW_TASKS_ENABLED", False):
        return
    programs = sheet_html_data.get("programs") if isinstance(sheet_html_data, dict) else None
    if not programs or ctx.db is None or ctx.project_id is None:
        return
    wp_index_id = getattr(getattr(ctx, "working_paper", None), "wp_index_id", None)
    if wp_index_id is None:
        return
    try:
        from app.services.procedure_task_materialization_service import (
            ProcedureTaskMaterializationService,
        )

        svc = ProcedureTaskMaterializationService(ctx.db)
        await svc.overlay_program_rows(ctx.project_id, wp_index_id, programs)
    except Exception as e:  # noqa: BLE001 — overlay 只读增强，失败不阻塞渲染
        logger.debug("program task overlay 跳过 wp_code=%s: %s", ctx.wp_code, e)
