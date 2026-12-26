# -*- coding: utf-8 -*-
"""Task 74 第一半：把 writer 清册里全部未裁决行逐条裁决进 reviewed overlay。

spec: workpaper-html-onlyoffice-bidirectional-writeback-closure / Wave 7 Task 74
Requirements: 2.1, 2.2, 2.11, 2.12, 9.11, 12.6, 12.7, 13.4 · Property 4, Property 61

═══ 这个脚本是什么、不是什么 ══════════════════════════════════════════════════

**是**：把评审结论（「这一行属于哪条 lane、为什么」）写成**可复核、可复跑的规则表**，再由规则
表逐行渲染 `version_domain_note`。规则表里每一条 `Rule` 都带 `lane` + `why`（lane 归属理由）+
`target`（这条 lane 的迁移目标 / 阻塞理由），这三样就是人工裁决本体；注解里的**事实**部分则一律
从该行自己的 AST 事实渲染，不允许出现该行没有的事实。

**不是**：不是让生成器发明裁决。`generate_workpaper_writer_inventory.py` 仍然「从不发明裁决」——
它只读 overlay。本脚本是 overlay 的**编辑器**，跑完之后 overlay 仍是那份 reviewed 产物，且：

* 规则表 fail-closed：任何一行没有命中规则 ⇒ 直接抛错，绝不给默认 lane（默认 lane 就是
  「未裁决伪装成已裁决」）；
* 注解只允许引用该行**真实存在**的事实键，`check_task74_domain_adjudication_notes.py` 反向逐条
  重算（注解里引用的每个事实必须能在该行 facts 里找到），所以把 A 行的注解粘到 B 行会打红；
* 域标签不改任何 verdict：`bypasses_unified_commit` 等 13 条准则全部由源码派生，裁决只清
  `unadjudicated_writer` / `unadjudicated_resolver` 两条。这一点由
  `test_task74_domain_adjudication.py::test_adjudicating_clears_exactly_two_criteria` 行为级断言。

用法（仓库根）::

    python backend/scripts/gen/adjudicate_task74_writer_domains.py --check
    python backend/scripts/gen/adjudicate_task74_writer_domains.py --apply
    python backend/scripts/gen/generate_workpaper_writer_inventory.py --apply   # 随后必跑
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

_REPO = Path(__file__).resolve().parents[3]
_OVERLAY = _REPO / "backend" / "data" / "workpaper_writer_domain_overlay.json"
_GENERATOR = _REPO / "backend" / "scripts" / "gen" / "generate_workpaper_writer_inventory.py"


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("writer_inventory_generator", _GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ─── 事实渲染：注解里的每一句事实都来自该行自己的 facts ──────────────────────


def _fact_clauses(entry: dict[str, Any]) -> list[str]:
    """把该行的 AST 事实渲染成注解可用的短句。只渲染真实存在的事实。"""
    facts = entry["facts"]
    clauses: list[str] = []
    if facts["sql_update_columns"]:
        clauses.append(
            "raw SQL mutates " + ", ".join(f"`{c}`" for c in facts["sql_update_columns"])
        )
    if facts["content_fields_written"]:
        clauses.append(
            "assigns " + ", ".join(f"`{c}`" for c in facts["content_fields_written"])
        )
    if facts["version_fields_written"]:
        clauses.append(
            "moves the version field " + ", ".join(f"`{c}`" for c in facts["version_fields_written"])
        )
    if entry["delegates_to_content_writer"]:
        clauses.append(
            "delegates the content write to "
            + ", ".join(f"`{d}`" for d in entry["delegates_to_content_writer"])
        )
    if facts["commit_receivers"]:
        clauses.append(
            "owns its own transaction boundary (commit on "
            + ", ".join(f"`{r}`" for r in facts["commit_receivers"])
            + ")"
        )
    elif facts["flush_receivers"]:
        clauses.append(
            "flushes without committing (flush on "
            + ", ".join(f"`{r}`" for r in facts["flush_receivers"])
            + ")"
        )
    if entry["resolver_identities"]:
        clauses.append(
            "reaches the workpaper/template file through "
            + ", ".join(f"`{r}`" for r in entry["resolver_identities"])
        )
    literals = sorted({item["literal"] for item in facts["ad_hoc_paths"]})
    if literals:
        clauses.append(
            "builds the path from the literals " + ", ".join(f"`{l}`" for l in literals)
        )
    if facts["artifact_writes"]:
        traced = sorted({item["target"] for item in facts["artifact_write_targets"]})
        clauses.append(
            "writes an artifact via "
            + ", ".join(f"`{a}`" for a in facts["artifact_writes"])
            + f" (destination classified {', '.join(traced)})"
        )
    if facts["after_save_calls"]:
        clauses.append(
            "calls the save orchestrator " + ", ".join(f"`{c}`" for c in facts["after_save_calls"])
        )
    if facts["unified_commit_calls"]:
        clauses.append(
            "already reaches the unified boundary through "
            + ", ".join(f"`{c}`" for c in facts["unified_commit_calls"])
        )
    return clauses


def _evidence_clause(entry: dict[str, Any]) -> str:
    tests = entry["characterization_tests"]
    if not tests:
        return (
            "No test file resolves a call site to it, so it is also one of the "
            "`writer_without_characterization_test` rows"
        )
    return "Characterization call sites resolve in " + ", ".join(f"`{t}`" for t in tests)


def _shape_clause(entry: dict[str, Any]) -> str:
    """这一行的**结构形态**对迁移意味着什么。逐行由 facts 派生，同 lane 内也不相同。"""
    facts = entry["facts"]
    columns = set(facts["sql_update_columns"])
    fields = set(facts["content_fields_written"])
    bits: list[str] = []

    if any(column.endswith(".<delete>") for column in columns):
        bits.append(
            "it deletes store rows outright, and a delete has no content to attach a version to "
            "-- the strongest form of an application no revision consumer can see"
        )
    remark = "checklist_responses.remark" in columns
    conclusion = "checklist_responses.conclusion" in columns
    if remark and conclusion:
        bits.append(
            "one statement moves both `remark` and `conclusion`, so a single application already "
            "spans two content columns and would need one commit covering both"
        )
    elif remark:
        bits.append(
            "it upserts the `remark` column, the cell-text carrier of this store, so every saved "
            "cell is a business content application"
        )
    elif conclusion:
        bits.append(
            "it upserts the `conclusion` column, which carries the auditor's verdict text rather "
            "than a cell value"
        )

    if "working_paper.parsed_data" in columns and not fields:
        bits.append(
            "it mutates `working_paper.parsed_data` in SQL rather than through the ORM object, so "
            "no ORM-level version hook can ever observe it"
        )
    version_columns = sorted(
        column
        for column in columns
        if column in {"working_paper.content_revision", "working_paper.file_version"}
    )
    if version_columns:
        bits.append(
            "the column it moves is a version column ("
            + ", ".join(f"`{column}`" for column in version_columns)
            + "), not business content"
        )
    if "parsed_data" in fields:
        persists = bool(
            facts["commit_receivers"] or facts["flush_receivers"] or columns
        )
        if persists:
            bits.append(
                "it read-modify-writes the whole `parsed_data` column on the ORM object, which is "
                "the shape that loses concurrent edits when two applications overlap"
            )
        else:
            bits.append(
                "it assigns `parsed_data` on its receiver with no session call anywhere in the "
                "same function, so whether the assignment ever reaches the database depends on "
                "who owns the object -- the AST predicate cannot tell, which is exactly why this "
                "row needs a written adjudication instead of a derived verdict"
            )
    scoped = sorted(field for field in fields if field.startswith("parsed_data[") )
    if scoped:
        bits.append(
            "it writes the scoped key(s) " + ", ".join(f"`{field}`" for field in scoped)
            + ", so only part of the column moves per application"
        )
    if "file_path" in fields:
        bits.append(
            "it repoints `file_path` on its receiver, which changes what a later resolver returns "
            "without moving any counter"
        )
    if entry["canonical_resolver"]:
        bits.append(
            f"it already reaches the file through the canonical `{entry['canonical_resolver']}`"
        )
    elif entry["resolver_identities"]:
        bits.append(
            "it never reaches the canonical `resolve_wp_file`, which is why it is also counted in "
            "`non_canonical_resolver_only`"
        )
    if facts["commit_receivers"] and entry["delegates_to_content_writer"]:
        bits.append(
            "the transaction boundary lives here while the write itself is one level down, so the "
            "boundary and the application are already split across two functions"
        )
    if facts["swallowed_exception_lines"]:
        bits.append(
            f"{len(facts['swallowed_exception_lines'])} except handler(s) swallow without "
            "re-raising, so a failed write can still look successful to the caller"
        )
    if not bits:
        bits.append(
            "its only structural fact is the kind classification itself, so there is nothing here "
            "that a version consumer could observe"
        )
    return "Shape: " + "; ".join(bits)


# ─── 规则表 = 人工裁决本体 ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Rule:
    """一条裁决规则。`match` 命中的行全部进 `lane`，注解由 why/target + 该行事实渲染。"""

    key: str
    lane: str
    why: str
    target: str
    match: Callable[[dict[str, Any]], bool] = field(repr=False)


def _mod(entry: dict[str, Any]) -> str:
    return entry["module"]


def _leaf(entry: dict[str, Any]) -> str:
    return entry["writer_id"].split("::", 1)[1].rsplit(".", 1)[-1]


#: writer_id → entry，供委派链解析。由 `build_adjudications` 在分类前装配。
_INDEX: dict[str, dict[str, Any]] = {}


def _resolved(entry: dict[str, Any], picker: Callable[[dict[str, Any]], set[str]]) -> set[str]:
    """沿真实委派图（`delegates_to_content_writer`）传递求 `picker` 的并集。

    🔴 用委派图而不是函数名正则：入口层的 lane 取决于**内容最终落到哪个存储**，而不是它叫什么。
    名字正则会在第一个 `Cls.method` 形态的被委派方上失手（实测：
    `review_prompt::review_workpaper` → `BatchReviewService.persist_review_results`）。
    """
    seen: set[str] = set()
    stack = [entry]
    out: set[str] = set()
    while stack:
        current = stack.pop()
        writer_id = current["writer_id"]
        if writer_id in seen:
            continue
        seen.add(writer_id)
        out |= picker(current)
        for target in current["delegates_to_content_writer"]:
            nxt = _INDEX.get(target)
            if nxt is not None:
                stack.append(nxt)
    return out


def _own_stores(entry: dict[str, Any]) -> set[str]:
    return set(entry["content_stores_written"])


def _own_content_fields(entry: dict[str, Any]) -> set[str]:
    return set(entry["facts"]["content_fields_written"])


def _writes_only_checklist(entry: dict[str, Any]) -> bool:
    """内容（含经委派）只落 `checklist_responses`，一个字节都不进 `working_paper`。"""
    return _resolved(entry, _own_stores) == {"checklist_responses"}


def _own_html_data_marker(entry: dict[str, Any]) -> set[str]:
    """该行**自己**是否写 `parsed_data.html_data`。

    两种被实测到的形态，都要认：

    * 直接赋值 `wp.parsed_data['html_data']` ⇒ 生成器记进 `content_fields_written`；
    * `_save_html_data` 那种「Python 侧改 `parsed['html_data'][sheet]` 后整列 UPDATE」⇒ 生成器
      只看到 `working_paper.parsed_data` 这一列（局部变量 `parsed` 的下标不算 `parsed_data`），
      所以判据是「函数名 `_save_html_data` **且** 真的写了那一列」，两个条件缺一不认。
    """
    if "parsed_data['html_data']" in _own_content_fields(entry):
        return {"html_data"}
    if (
        _leaf(entry) == "_save_html_data"
        and "working_paper.parsed_data" in entry["facts"]["sql_update_columns"]
    ):
        return {"html_data"}
    return set()


def _reaches_html_data(entry: dict[str, Any]) -> bool:
    """内容（含经委派）最终写进 `parsed_data.html_data`。"""
    return "html_data" in _resolved(entry, _own_html_data_marker)


#: 逐 writer_id 精确裁决表（数据）在同目录的 `task74_writer_explicit_adjudications.py`。
#: 本脚本也会被 importlib 按路径加载（守卫里），故显式把本目录放进 sys.path 再导入兄弟模块。
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from task74_writer_explicit_adjudications import EXPLICIT as _EXPLICIT  # noqa: E402

#: 模式规则。顺序敏感：先精确、后模式；命中即停。
_RULES: tuple[Rule, ...] = (
    # ═══ resolver 域 ═══════════════════════════════════════════════════
    Rule(
        key="wopi_resolver",
        lane="wopi",
        why="A WOPI host entry point that resolves the workpaper's physical file through the "
        "canonical `resolve_wp_file` before serving or accepting Office bytes; it belongs with "
        "`WOPIHostService.put_file`, which Task 3 adjudicated into the same lane",
        target="Read-side WOPI members hold no content, so their obligation is the resolver one: "
        "keep using the canonical resolver (they already do) and never grow a private path or a "
        "second version counter next to `put_file`'s unified commit",
        match=lambda e: _mod(e) == "app.services.wopi_service",
    ),
    Rule(
        key="storage_version_listing",
        lane="history_restore",
        why="The read half of the version-snapshot lane: it lists the `.versions/` snapshots that "
        "`WpStorageService.save_version` (already adjudicated `history_restore`) produced, "
        "resolving the live file through the canonical `resolve_wp_file`",
        target="Nothing to commit -- it is a listing. Task 20 measured this row as one of the two "
        "false characterization credits (a guard that merely mentioned the module credited it), so "
        "its real obligation is a test that actually calls it before the history lane is claimed "
        "verified",
        match=lambda e: e["writer_id"] == "app.services.wp_storage_service::WpStorageService.list_versions",
    ),
    Rule(
        key="template_finder",
        lane="export_storage_resolver",
        why="A template-library lookup: it answers 'which template file backs this wp_code', "
        "which is the resolver lane `wp_export.wp_file_resolver::_template_fallback` already "
        "occupies -- not a content write",
        target="Requirement 9.11 wants one canonical resolver for the *workpaper* file; template "
        "lookup is a second, legitimate namespace, so convergence here means the finder stays the "
        "only entry into it instead of every caller re-globbing `wp_templates`",
        match=lambda e: _mod(e) == "app.services.wp_template_finder",
    ),
    Rule(
        key="docx_sync_project_file",
        lane="export_storage_resolver",
        why="Locates the project's docx under the `workpapers` storage tree for the A-cycle Word "
        "sync to read back, composing the path itself instead of calling the canonical resolver",
        target="The sync's write half is adjudicated separately (`checklist_response_store`); this "
        "half must move onto the canonical resolver, otherwise the file the sync reads and the "
        "file a download serves can drift apart -- the exact second-authority split Requirement "
        "9.11 is about",
        match=lambda e: _leaf(e) == "_get_project_file",
    ),
    Rule(
        key="template_path_resolver",
        lane="export_storage_resolver",
        why="Resolves a template/render path for a read-only consumer (render config, guidance "
        "chat, program-table data, docx conversion, account package). It reaches the file through "
        "the template finder or its own path composition, never through `resolve_wp_file`",
        target="Same convergence obligation as the rest of the resolver lane: one canonical entry "
        "for the workpaper file and one for the template library. Until then every one of these "
        "rows is a place where a renamed or relocated file silently changes what the reader sees",
        match=lambda e: _mod(e)
        in {
            "app.routers.wp_guidance_chat",
            "app.routers.wp_render_config",
            "app.routers.wp_render_config_helpers",
            "app.routers.wp_render_strategies._a_program",
            "app.routers.wp_template_docx",
            "app.services.wp_account_package_resolver",
            # 2026-11-03 清册重算新增：模板库路径的只读消费方（A30 检查表解析、A5-1 / C
            # 循环 phase5 权威模板定位、归档包模板根）。
            "app.services.archive_inventory",
            "app.services.checklist_index_parser",
            "app.services.workpaper_sync.phase5_a51_cashflow_audit",
            "app.services.workpaper_sync.phase5_c_control_test",
        },
    ),
    Rule(
        key="download_export_resolver",
        lane="export_storage_resolver",
        why="A download/preview/export path that resolves the bytes to serve by composing a "
        "`storage/...` path or by asking the template finder, exactly like the "
        "`WpDownloadService` / `WpExportEngine` rows Task 3 put in this lane",
        target="Serving bytes is not a content application, so no version field may move here. "
        "The debt is the resolver split: while these rows keep their own path arithmetic, "
        "'what the user downloads' and 'what the canonical resolver returns' are two answers to "
        "one question",
        # 2026-11-03：attachments 的 download / preview 已退役（a6c1fa93a 改走 C3 存储计划），
        # office_preview::_resolve_local_path 已删除 —— 从这张表里拿掉，它们若被重新发现
        # 必须重新裁决，而不是被这条旧规则静默接住。
        # 2026-11-12：completion_phase 的 export-word / check-export-incomplete 两个端点已删除
        # （spec ``api-prefix-fix-recovery`` 任务 4：它们与 ``wp_export_word`` 同路径且先注册，
        # 遮蔽后者的唯一实现，且自身因 ``WorkingPaper`` 无 ``wp_code`` 列恒 500）——
        # 同理从这张表里拿掉。锚点仍在的对象是 wp_download / wp_template_download 的四个
        # 下载预览行与 export_job_service 的进度行；被重新发现的 export-word 入口属
        # ``wp_export_word`` 路由，不再进 writer 清册。
        match=lambda e: e["writer_id"]
        in {
            "app.routers.wp_download::get_cloud_url",
            "app.routers.wp_template_download::download_template_by_code",
            "app.routers.wp_template_download::download_template_prefilled",
            "app.routers.wp_template_download::preview_template_as_pdf",
            "app.services.export_job_service::ExportJobService.update_progress",
        },
    ),
    Rule(
        key="excel_html_sidecar_reader",
        lane="export_storage_resolver",
        why="A read-side member of the excel_html sidecar: it resolves "
        "`storage/projects/{pid}/excel_html/...` itself to serve HTML, cell info, a version list, "
        "a diff or a module export. The sidecar is a live parallel authority mounted through "
        "`router_registry`, and these rows are how it is read",
        target="Nothing to commit, but nothing to keep either: Requirement 12.9 asks for the "
        "sidecar to be bound to workpaper identity or deleted, and Requirement 12.7 requires "
        "equivalence evidence plus a rollback point first. Until that product decision lands, "
        "every one of these readers is a second answer to 'what is this workpaper's content'",
        match=lambda e: _mod(e) == "app.routers.excel_html",
    ),
    # ═══ working_paper 内容写路径 ══════════════════════════════════════
    Rule(
        key="html_data_writer",
        lane="html_save",
        why="Writes workpaper business content into `parsed_data.html_data` -- the store and the "
        "shape of the canonical HTML save (`wp_html_save::save_html_data`). Its own body performs "
        "that write",
        target="`save_html_data` is already migrated: Task 16 routes it through "
        "`build_html_content_mutation_service`, so this row's migration is not a design question "
        "but the same adapter applied at this call site -- and the second transaction boundary "
        "(where it has one) must disappear with it",
        match=lambda e: bool(_own_html_data_marker(e)),
    ),
    Rule(
        key="html_data_delegator",
        lane="html_save",
        why="The entry point of an HTML-shaped save: it holds no content of its own, and following "
        "its delegation edges to the end lands in `parsed_data.html_data`",
        target="It inherits `save_html_data`'s migrated adapter through its delegate; the remaining "
        "obligation on this chain is that no second transaction boundary is opened around it -- "
        "wherever one exists today, a single business application spans two commits, which "
        "Requirement 2.4 forbids",
        match=lambda e: not _own_stores(e) and _reaches_html_data(e),
    ),
    Rule(
        key="dedicated_calc_router",
        lane="dedicated_router",
        why="A dedicated cycle-calculation endpoint (or the private helper it delegates to) that "
        "writes its result straight into `working_paper.parsed_data`. Task 3 put the equivalent "
        "editor-side rows (`wp_editor_router`, `wp_structure`, "
        "`wp_parsed_data_service::write_cell_to_parsed_data`) in this lane",
        target="These are real content applications, so each needs the unified boundary: read the "
        "current `content_revision`, apply, commit once through `ContentMutationService`. Today this "
        "lane persists outside that boundary (most of its rows open their own commit), which is why "
        "one calculation can leave the version unchanged while the content moves",
        match=lambda e: _mod(e).startswith("app.routers.wp_")
        and (
            _leaf(e).startswith("_maybe_apply")
            or bool(
                {"parsed_data", "parsed_data['user_formulas']", "parsed_data['action_data']"}
                & set(e["facts"]["content_fields_written"])
            )
            or "working_paper.parsed_data" in e["facts"]["sql_update_columns"]
            or any(
                "_maybe_apply" in target or "::_fill_parsed_data" in target
                for target in e["delegates_to_content_writer"]
            )
        ),
    ),
    Rule(
        key="dedicated_router_service",
        lane="dedicated_router",
        why="A service behind the dedicated editor/prefill/procedure endpoints that writes "
        "`working_paper.parsed_data` (or delegates to the function that does). Task 3 already "
        "adjudicated `wp_parsed_data_service::write_cell_to_parsed_data` into this lane, so the "
        "rest of the same stack belongs with it",
        target="One unified commit per business application. The lane's specific hazard is "
        "layering: the router commits, the service commits, and the engine assigns -- so the same "
        "edit can move `parsed_data` two or three times with no version movement at all",
        match=lambda e: _mod(e)
        in {
            "app.routers.audit_check",
            "app.routers.working_paper",
            "app.routers.wp_ai_confirm",
            "app.routers.wp_editor_router",
            "app.routers.wp_fine_rules",
            "app.routers.wp_formula",
            "app.routers.wp_procedure_status",
            "app.services.audit_check.aggregator",
            "app.services.prefill_engine",
            "app.services.procedure_projection_service",
            "app.services.procedure_trim_engine",
            "app.services.wp_evidence_ocr_service",
            "app.services.wp_explanation_service",
            "app.routers.wp_prefill_preview",
        },
    ),
    # ═══ checklist_responses 第二权威 ═════════════════════════════════
    Rule(
        key="checklist_store",
        lane="checklist_response_store",
        why="Its business content lands in `checklist_responses`, the second content authority "
        "Requirement 9.11 names: no `working_paper` row is touched, so nothing about this write "
        "is visible to any `working_paper` version consumer",
        target="This is the lane Task 20's evidence flagged as declared-but-empty (97 rows). "
        "Migrating it is not an adapter tweak: `ContentMutationService` commits `working_paper` "
        "content, so the unified protocol first has to own a `checklist_responses` content scope "
        "-- until it does, every one of these rows is a business application with no revision at "
        "all. That work is Task 74's second half and is deliberately not done in this pass",
        match=_writes_only_checklist,
    ),
    # ═══ 导出 / 出品物渲染 ════════════════════════════════════════════
    Rule(
        key="render_to_file",
        lane="export_storage_resolver",
        why="Renders a deliverable (docx/pdf/xlsx) and points `file_path` at the produced file, "
        "the same role as `wp_xlsx_export_service::_sync_export_workpaper_xlsx` and "
        "`WpExportEngine._export_docx` in this lane",
        target="A rendered deliverable is derived output, so no business `content_revision` may "
        "move for it. What must converge is where the bytes land: while each renderer composes "
        "its own destination, `file_path` can point at a file the canonical resolver would never "
        "return",
        match=lambda e: _mod(e)
        in {
            "app.services.deliverable_refresh_service",
            "app.services.deliverable_service",
            "app.services.export_progress_service",
            "app.services.pdf_export_engine",
            "app.services.word_template_filler",
            # 2026-11-03 清册重算新增：交付三件套的下载重出、失败重试与一键全套执行器。
            "app.routers.deliverable",
            "app.services.export_job_service",
            "app.services.full_deliverables_executor",
        },
    ),
    # ═══ 模板下发 / 底稿生成 ══════════════════════════════════════════
    Rule(
        key="provisioning",
        lane="template_provisioning",
        why="Provisions the workpaper itself -- it creates or replaces the physical file (and the "
        "`working_paper` row that points at it) from a template or a conversion source, which is "
        "the lane `init_workpaper_from_template` and `WpMigrationService.migrate_workpaper` "
        "already occupy",
        target="Provisioning legitimately creates content, but it has to do it once, through the "
        "canonical resolver, inside the unified boundary. Today this lane composes storage paths "
        "itself and persists outside that boundary, so a freshly provisioned workpaper starts life "
        "with content that no revision ever recorded",
        match=lambda e: _mod(e)
        in {
            "app.routers.wp_template",
            "app.routers.consol_workpaper",
            "app.services.b60_plan_service",
            "app.services.chain_orchestrator",
            "app.services.workpaper_generation_service",
            "app.services.wp_conversion._generate",
            "app.services.wp_standard_conversion_service",
            # 2026-11-03 清册重算新增：两阶段生成 operation、模板复制、按需绑定独立文件
            # （lazy file）与积压回填、合并底稿壳、裁剪后重生成、parsed_data 占位。
            # 同模块里的只读判定行（classify / needs_own_file）已在 _EXPLICIT 单独裁决。
            "app.routers.wp_generation_operation_flow",
            "app.routers.wp_template_copy_router",
            "app.routers.wp_template_files",
            "app.routers.wp_template_xlsx",
            "app.services.consol_workpaper_shell",
            "app.services.procedure_trim_cleanup",
            "app.services.template_engine",
            "app.services.workpaper_file_backlog",
            "app.services.wp_generate_file",
            "app.services.wp_generation_operation_service",
            "app.services.wp_parsed_data_service",
        },
    ),
    # ═══ 回滚 / 历史恢复 ══════════════════════════════════════════════
    Rule(
        key="snapshot_rollback",
        lane="history_restore",
        why="Restores a previously captured snapshot by delegating to "
        "`VersionTrailService.rollback_to_snapshot`, which Task 3 adjudicated `history_restore` "
        "and Task 18 already routed through the unified commit",
        target="The write itself is migrated inside the delegate; what remains on this chain is that "
        "no second transaction boundary wraps it, so a restore stays exactly one content application "
        "with exactly one revision movement",
        match=lambda e: any(
            target.endswith("::VersionTrailService.rollback_to_snapshot")
            for target in e["delegates_to_content_writer"]
        ),
    ),
    Rule(
        key="cycle_import_entry",
        lane="checklist_response_store",
        why="A cycle import endpoint whose delegation chain ends in the `checklist_responses` "
        "store: the uploaded workbook's cells become checklist remarks/conclusions, and no "
        "`working_paper` row is touched anywhere on the chain",
        target="Same blocker as the rest of the second-authority lane: the unified protocol has no "
        "`checklist_responses` content scope yet, so the import cannot open a content version at "
        "all. The extra debt on this chain is any transaction boundary opened around the delegate: "
        "the boundary and the write already sit in different functions",
        match=lambda e: not _own_stores(e)
        and _resolved(e, _own_stores) == {"checklist_responses"},
    ),
    Rule(
        key="formula_runtime_mutation_entry",
        lane="dedicated_router",
        why="An entry point (formula-hub table linkage, detail estimate, note pull preparation, "
        "D1-1 row import) whose workpaper writes all go through "
        "`WorkpaperMutationAdapter.apply_many`, the formula-runtime adapter already adjudicated "
        "into this lane: parsed_data targets land through `write_cell_to_parsed_data`, checklist "
        "targets through `_apply_checklist_group`",
        target="Same obligation as the adapter: one unified commit per application once the "
        "protocol owns a `checklist_responses` scope. The extra debt on these chains is every "
        "transaction boundary opened around the adapter call",
        match=lambda e: not _own_stores(e)
        and any(
            writer_id.endswith("::WorkpaperMutationAdapter.apply_many")
            for writer_id in _resolved(e, lambda current: {current["writer_id"]})
        ),
    ),
)


def classify(entry: dict[str, Any]) -> tuple[str, str, str, str]:
    """返回 (rule_key, lane, why, target)。命不中即抛 —— 默认 lane 是禁止的。"""
    explicit = _EXPLICIT.get(entry["writer_id"])
    if explicit is not None:
        return ("explicit:" + entry["writer_id"], *explicit)
    for rule in _RULES:
        if rule.match(entry):
            return rule.key, rule.lane, rule.why, rule.target
    raise SystemExit(
        "[FAIL] no adjudication rule matches "
        f"{entry['writer_id']} (kind={entry['kind']} stores={entry['content_stores_written']} "
        f"facts={json.dumps({k: v for k, v in entry['facts'].items() if v}, ensure_ascii=False)}). "
        "Add an explicit adjudication or a rule -- a default lane would be an undecided writer "
        "wearing an adjudicated label."
    )


def _entered_from(entry: dict[str, Any]) -> str:
    """谁在清册里委派到它（反向边）。迁移时「从哪进来」是逐行不同的实操信息。"""
    callers = sorted(
        other["writer_id"]
        for other in _INDEX.values()
        if entry["writer_id"] in other["delegates_to_content_writer"]
    )
    if not callers:
        return "no other inventory row delegates to it, so it is an entry point of its own"
    return "entered from " + ", ".join(f"`{caller}`" for caller in callers)


def build_note(entry: dict[str, Any], why: str, target: str) -> str:
    """身份/入边（派生） + lane 理由（人工） + 该行事实与形态（派生） + 迁移目标（人工） + 证据。"""
    clauses = _fact_clauses(entry)
    measured = "; ".join(clauses) if clauses else "no content or resolver fact beyond its kind"
    return (
        f"`{entry['qualname']}` in `{entry['source_path']}` ({entry['kind']}), "
        f"{_entered_from(entry)}. Lane: {why}. Measured: {measured}. "
        f"{_shape_clause(entry)}. {target}. {_evidence_clause(entry)}."
    )


def _identity_prefix(entry: dict[str, Any]) -> str:
    return f"`{entry['qualname']}` in `{entry['source_path']}`"


def _is_owned_by_this_script(entry: dict[str, Any]) -> bool:
    """这条已有裁决是不是本脚本写的？

    判据是**自描述的身份前缀**（`` `qualname` in `source_path` ``），不是外部名单：脚本因此可以
    重复跑（改了措辞就重渲染自己的行），同时绝不会碰 Task 3 那 49 条人工注解 —— 它们全都以散文
    开头，没有这个前缀。
    """
    note = (entry["adjudication"] or {}).get("version_domain_note") or ""
    return note.startswith(_identity_prefix(entry))


def build_adjudications(
    inventory: dict[str, Any]
) -> tuple[dict[str, dict[str, str]], Counter, int]:
    _INDEX.clear()
    _INDEX.update({entry["writer_id"]: entry for entry in inventory["entries"]})
    added: dict[str, dict[str, str]] = {}
    histogram: Counter = Counter()
    refreshed = 0
    for entry in inventory["entries"]:
        if entry["adjudication"]["status"] == "adjudicated":
            if not _is_owned_by_this_script(entry):
                continue
            refreshed += 1
        rule_key, lane, why, target = classify(entry)
        added[entry["writer_id"]] = {
            "domain": lane,
            "version_domain_note": build_note(entry, why, target),
        }
        histogram[lane] += 1
    return added, histogram, refreshed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the overlay")
    parser.add_argument("--check", action="store_true", help="report without writing")
    parser.add_argument("--dump", help="write the proposed adjudications to a JSON file for review")
    args = parser.parse_args(argv)

    generator = _load_generator()
    overlay = json.loads(_OVERLAY.read_text(encoding="utf-8"))
    rows, function_facts = generator.collect_source_facts()
    inventory = generator.build_inventory(rows, overlay, function_facts)

    added, histogram, refreshed = build_adjudications(inventory)
    print(f"rows this script owns: {len(added)} (newly adjudicated {len(added) - refreshed}, "
          f"re-rendered {refreshed})")
    for lane, count in sorted(histogram.items(), key=lambda item: (-item[1], item[0])):
        print(f"  {lane:26} {count}")
    notes = [value["version_domain_note"] for value in added.values()]
    if not notes:
        print("[FAIL] no row to adjudicate and none owned by this script -- nothing to verify")
        return 1
    print(f"note length: min={min(map(len, notes))} max={max(map(len, notes))}")
    print(f"distinct notes: {len(set(notes))} / {len(notes)}")

    if args.dump:
        Path(args.dump).write_text(
            json.dumps(added, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"[OUT] {args.dump}")

    if len(set(notes)) != len(notes):
        duplicates = [note for note, count in Counter(notes).items() if count > 1]
        print(f"[FAIL] {len(duplicates)} notes are not unique -- a shared note is a template")
        return 1

    if not args.apply:
        print("[CHECK] overlay not written (pass --apply)")
        return 0

    merged = dict(overlay["adjudications"])
    foreign = sorted(
        writer_id
        for writer_id in set(merged) & set(added)
        if not (merged[writer_id].get("version_domain_note") or "").startswith("`")
    )
    if foreign:
        print(f"[FAIL] would overwrite adjudications this script does not own: {foreign[:5]}")
        return 1
    merged.update(added)
    overlay["adjudications"] = {key: merged[key] for key in sorted(merged)}
    overlay["task"] = (
        "Wave 0 Task 3 (initial 49) + Wave 7 Task 74 (domain adjudication of the remaining 270)"
    )
    _OVERLAY.write_text(
        json.dumps(overlay, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"[APPLY] {_OVERLAY} now carries {len(overlay['adjudications'])} adjudications")
    print("[NEXT] python backend/scripts/gen/generate_workpaper_writer_inventory.py --apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
