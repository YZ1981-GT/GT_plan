"""系统管理与基础设施路由注册

覆盖原 router_registry.py 中以下分组：
  §1  基础设施（认证/健康/WOPI）
  §2  项目与向导
  §3  查账与试算（四表穿透/试算表/调整/重要性/错报）
  §6  合并报表
  §8  系统管理与扩展
  §24 账表导入 v2
  §25 账表数据管理
  §26 Sprint 10 F43: 账表导入子系统健康检查
  §27 Sprint 8 F48: 校验规则说明文档
  §28 E2E 业务流程：数据质量检查
  §29 E2E 业务流程：工作流进度
  §53 Sprint 11：项目级配置中心
  §54 template-library-coordination：模板库管理
  §59 Address Registry V2
  §92 Redis 健康检查（§92 编号复用，实际为 health_redis）
  §96 Redis 健康检查（Phase 4 F5）
  §118 proposal-remaining-18 AT-2: Office 文件在线预览（LibreOffice）
  §120 MT-8 日志集中查看（admin only）
  §127 审计日志哈希链校验
"""
from fastapi import FastAPI


def register_system_routers(app: FastAPI) -> None:
    """注册系统管理与基础设施相关路由"""

    # ═══ §1. 基础设施（认证/健康/WOPI） ═══
    from app.api.auth import router as auth_router
    from app.api.health import router as health_router
    from app.api.probes import router as probes_router
    from app.api.users import router as users_router
    from app.api.wopi import router as wopi_router

    app.include_router(auth_router, prefix="/api/auth", tags=["认证"])
    app.include_router(users_router, prefix="/api/users", tags=["用户"])
    app.include_router(health_router, prefix="/api", tags=["健康检查"])
    app.include_router(probes_router, tags=["探针"])  # /livez, /readyz at root (no /api prefix)
    app.include_router(wopi_router, prefix="/wopi", tags=["WOPI"])

    # ═══ §103. Phase 6 F6: 二次密码验证 ═══
    from app.routers.password_confirm import router as password_confirm_router
    app.include_router(password_confirm_router, tags=["auth"])

    # ═══ §2. 项目与向导 ═══
    from app.routers.project_wizard import router as project_wizard_router
    from app.routers.batch_project import router as batch_project_router
    from app.routers.account_chart import router as account_chart_router
    from app.routers.mapping import router as mapping_router
    from app.routers.report_line_mapping import router as rlm_router
    from app.routers.data_import import router as data_import_router
    from app.routers.data_lifecycle import router as data_lifecycle_router
    from app.routers.continuous_audit import router as continuous_audit_router
    from app.routers.ledger_datasets import router as ledger_datasets_router
    from app.routers.dataset_force_unbind import router as dataset_force_unbind_router
    # 项目当前审计阶段与预审截止日（凭证身份 spec 任务 8）
    from app.routers.project_audit_phase import router as project_audit_phase_router

    for r in [batch_project_router, project_wizard_router, project_audit_phase_router, account_chart_router,
              mapping_router, rlm_router, data_import_router, data_lifecycle_router,
              continuous_audit_router, ledger_datasets_router,
              dataset_force_unbind_router]:
        app.include_router(r, tags=["项目与数据"])

    # 导入智能增强
    from app.routers.import_intelligence import router as import_intel_router
    app.include_router(import_intel_router, tags=["项目与数据"])

    # 统一导入模板
    from app.routers.import_templates import router as import_templates_router
    app.include_router(import_templates_router)

    # ═══ §3. 查账与试算 ═══
    from app.routers.drilldown import router as drilldown_router
    from app.routers.ledger_penetration import router as ledger_router
    # 挂凭（sample-voucher / sampled-vouchers）：与 ledger_router 同一 URL 前缀，凭证身份 spec 任务 6 迁出
    from app.routers.voucher_links import router as voucher_links_router
    from app.routers.trial_balance import router as tb_router
    from app.routers.adjustments import router as adj_router
    # 调整分录复核流转（提交复核 / 撤回提交 / 批量复核 / 复核人）与项目级 Excel 导入 —— 同前缀、路径不重叠
    from app.routers.adjustment_review import router as adj_review_router
    from app.routers.adjustment_import import router as adj_import_router
    from app.routers.adjustment_client_booking import router as adj_booking_router
    from app.routers.adjustment_treatment import router as adj_treatment_router
    from app.routers.materiality import router as mat_router
    from app.routers.misstatements import router as mis_router
    from app.routers.events import router as events_router
    from app.routers.tb_sync import router as tb_sync_router
    from app.routers.data_validation import router as dv_router
    from app.routers.consistency import router as consistency_router

    for r in [drilldown_router, ledger_router, voucher_links_router, tb_router, adj_router, adj_review_router,
              adj_import_router, adj_booking_router, adj_treatment_router, mat_router, mis_router, events_router, tb_sync_router,
              dv_router, consistency_router]:
        app.include_router(r, tags=["查账与试算"])

    # ═══ §3b. 通用 auto_data_source resolver API ═══
    from app.routers.auto_data import router as auto_data_router
    app.include_router(auto_data_router, tags=["auto-data"])

    # ═══ §6. 合并报表 ═══
    from app.routers.consolidation import router as consol_router
    from app.routers.consol_scope import router as cs_router
    from app.routers.consol_trial import router as ct_router
    from app.routers.internal_trade import router as it_router
    from app.routers.component_auditor import router as ca_router
    from app.routers.goodwill import router as gw_router
    from app.routers.forex import router as fx_router
    from app.routers.minority_interest import router as mi_router
    from app.routers.consol_notes import router as cn_router
    from app.routers.consol_report import router as cr_router
    from app.routers.consol_report_breakdown import router as crb_router
    from app.routers.consol_worksheet import router as cw_router
    from app.routers.consol_worksheet_data import router as cwd_router
    from app.routers.consol_note_sections import router as cns_router
    from app.routers.consol_cell_comments import router as ccc_router
    from app.routers.account_note_mapping import router as anm_router
    from app.routers.formula_audit_log import router as fal_router
    from app.routers.custom_query import router as cq_router
    from app.routers.query_evidence import router as qev_router
    from app.routers.query_builder import router as qb_router
    from app.routers.consol_refresh import router as crf_router
    from app.routers.consol_push import router as cpush_router
    from app.routers.consol_operation import router as cop_router
    from app.routers.consol_post_elimination import router as cpe_router
    from app.routers.consol_readiness import router as cready_router
    from app.routers.consol_note_formulas import router as cnf_router
    from app.routers.consol_scope_confirmation import router as csc_router
    from app.routers.share_change_events import router as sce_router
    from app.routers.consol_note_detail_templates import router as cndt_router
    from app.routers.consol_note_mapping_workbench import router as cnwb_router
    from app.routers.consol_note_workbench_templates import router as cnmt_router
    from app.routers.consol_workpaper import router as cwps_router
    # consol_note_mapping_templates（V202 规则模板库 / 值确认 / 结构锁）已退役（spec note-pull-followup-closure R16）

    for r in [consol_router, cs_router, ct_router, it_router, ca_router,
              gw_router, fx_router, mi_router, cn_router, cr_router,
              cw_router, cwd_router, cns_router, ccc_router, anm_router, fal_router, cq_router, qev_router, qb_router,
              crf_router, crb_router, cpush_router, cop_router, cpe_router, cready_router, cnf_router, csc_router, sce_router,
              cndt_router, cnwb_router, cnmt_router, cwps_router]:
        app.include_router(r, tags=["合并报表"])

    # ═══ §7.1 高级查询：退役写入口的 410 兼容桩 ═══
    # 路由保留只为让旧客户端得到稳定、可诊断的 410；桩无数据库、认证或请求体依赖，
    # 不会触达数据库、审计或 outbox（写入方已删除）。实际编辑统一进入来源业务页面。
    from app.routers.custom_query_writeback import router as cqw_router
    app.include_router(cqw_router)

    # ═══ §8. 系统管理与扩展 ═══
    from app.routers.gt_coding import router as gtc_router
    from app.routers.t_accounts import router as ta_router
    from app.routers.metabase import router as mb_router
    from app.routers.attachments import router as att_router
    from app.routers.attachment_evidence_metadata import router as att_meta_router
    from app.routers.custom_templates import router as cust_router
    from app.routers.accounting_standards import router as as_router
    from app.routers.i18n import router as i18n_router
    from app.routers.audit_types import router as at_router
    from app.routers.signatures import router as sig_router
    from app.routers.ai_plugins import router as aip_router
    from app.routers.regulatory import router as reg_router
    from app.routers.ai_unified import router as aiu_router
    from app.routers.ai_models import router as aim_router
    from app.routers.recycle_bin import router as rb_router
    from app.routers.private_storage import router as ps_router
    from app.routers.knowledge_base import router as kb_router
    from app.routers.knowledge_folders import router as kf_router
    from app.routers.knowledge_document_meta import router as kmeta_router
    from app.routers.template_library import router as tl_router
    from app.routers.feature_flags import router as ff_router
    from app.routers.task_center import router as tc_router
    from app.routers.performance import router as perf_router
    from app.routers.security import router as sec_router
    from app.routers.system_settings import router as ss_router
    from app.routers.shared_config import router as sc_router

    for r in [gtc_router, ta_router, mb_router, att_router, att_meta_router, cust_router,
              as_router, i18n_router, at_router, sig_router, aip_router,
              reg_router, aiu_router, aim_router, rb_router, ps_router,
              kb_router, kf_router, kmeta_router, tl_router, ff_router, tc_router, perf_router, sec_router,
              ss_router, sc_router]:
        app.include_router(r, tags=["系统管理"])

    # ═══ §8b. 权限中心子系统（sys_role / user_role / project_role_tree / departments） ═══
    # 四者均自带完整 /api 前缀（/api/system/roles、/api/system/user-roles、
    # /api/system/user-project-role-tree、/api/departments），直接注册不加前缀。
    from app.routers.departments import router as departments_router
    from app.routers.operation_logs import router as operation_logs_router
    from app.routers.sys_role import router as sys_role_router
    from app.routers.user_role import router as user_role_router
    from app.routers.project_role_tree import router as project_role_tree_router

    for r in [departments_router, sys_role_router, user_role_router, project_role_tree_router,
              operation_logs_router]:
        app.include_router(r)

    # 地址坐标注册表
    from app.routers.address_registry import router as addr_router
    app.include_router(addr_router, tags=["系统管理"])

    # ═══ 公式管理深度优化（spec: formula-management-deep-optimization） ═══
    from app.routers.formula_health import router as fh_router
    from app.routers.formula_debug import router as fd_router
    from app.routers.formula_push_verify import router as fpv_router
    from app.routers.formula_timeline import router as ft_router
    for r in [fh_router, fd_router, fpv_router, ft_router]:
        app.include_router(r, tags=["公式管理"])

    # 系统字典（枚举字典集中管理）
    from app.routers.system_dicts import router as sdict_router
    app.include_router(sdict_router, tags=["系统管理"])

    # ═══ §24. 账表导入 v2 ═══
    from app.routers.ledger_import_v2 import router as ledger_import_v2_router
    from app.routers.ledger_raw_extra import router as ledger_raw_extra_router
    app.include_router(ledger_import_v2_router, tags=["ledger-import-v2"])
    app.include_router(ledger_raw_extra_router, tags=["ledger-import-v2"])

    # ═══ §24b. 符号约定方向 API ═══
    from app.routers.sign_convention import router as sign_convention_router
    app.include_router(sign_convention_router, tags=["符号约定"])

    # ═══ §25. 账表数据管理 ═══
    from app.routers.ledger_data import router as ledger_data_router
    app.include_router(ledger_data_router, tags=["ledger-data"])

    # ═══ §26. Sprint 10 F43: 账表导入子系统健康检查 ═══
    from app.routers.ledger_import_health import router as ledger_health_router
    app.include_router(ledger_health_router, tags=["health"])

    # §96 Redis 健康检查
    from app.routers.health_redis import router as health_redis_router
    app.include_router(health_redis_router, tags=["health"])

    # ═══ §27. Sprint 8 F48: 校验规则说明文档 ═══
    from app.routers.validation_rules import router as validation_rules_router
    app.include_router(validation_rules_router, tags=["ledger-import-validation-rules"])

    # ═══ §28. E2E 业务流程：数据质量检查 ═══
    from app.routers.data_quality import router as data_quality_router
    app.include_router(data_quality_router, tags=["data-quality"])

    # ═══ §29. E2E 业务流程：工作流进度 ═══
    from app.routers.workflow_status import router as workflow_status_router
    app.include_router(workflow_status_router, tags=["workflow"])

    # ═══ §53. Sprint 11：项目级配置中心 ═══
    from app.routers.project_config import router as project_config_router
    app.include_router(project_config_router, tags=["project-config"])

    # ═══ §233. platform-global-display-settings-closure：账号级显示偏好 ═══
    from app.routers.user_display_preferences import router as display_prefs_router
    app.include_router(display_prefs_router, tags=["display-preferences"])

    # ═══ §234. platform-heavy-jobs-and-capacity-closure B5：通用耐久任务状态 / 取消 / 重试 ═══
    # 前端 platformJobs.ts 断线、刷新后从这里恢复。router 自带完整前缀；此前文件已入库却漏了
    # 这一行，三个端点在应用里恒 404（test_router_modules_mounted 因此红）。
    from app.routers.platform_jobs import router as platform_jobs_router
    app.include_router(platform_jobs_router, tags=["platform-jobs"])

    # ═══ §53b. 项目级账龄配置（AgingConfigService 增强版） ═══
    from app.routers.aging_config import router as aging_config_router
    app.include_router(aging_config_router, tags=["aging-config"])

    # ═══ §53c. B60 适用性矩阵 / 计划更新 / 质控 ═══
    from app.routers.b60_plan import router as b60_plan_router
    app.include_router(b60_plan_router, tags=["b60-plan"])

    # ═══ §53d. B60 章节定义 API —— 只在 workpaper 组「数据」里注册一次 ═══
    # 原先这里也 include 了同一个 router（同一函数注册两次，这里先注册、没有登录校验）；2026-10-31 删除，
    # 守卫 tests/test_duplicate_route_registration_baseline.py。

    # ═══ §53e. B50-3 确定审计范围：试算表重要科目预填 ═══
    from app.routers.b50_scope import router as b50_scope_router
    app.include_router(b50_scope_router, tags=["b50-scope"])

    # ═══ §54. template-library-coordination：模板库管理 ═══
    from app.routers.template_library_mgmt import router as template_library_mgmt_router
    app.include_router(template_library_mgmt_router, tags=["template-library-mgmt"])

    # ═══ §59. Address Registry V2 ═══
    from app.routers.address_registry_v2 import router as address_registry_v2_router
    app.include_router(address_registry_v2_router, tags=["address-registry-v2"])

    # ═══ §118. proposal-remaining-18 AT-2: Office 文件在线预览（LibreOffice 转 PDF） ═══
    from app.routers.office_preview import router as office_preview_router
    app.include_router(office_preview_router, tags=["office-preview"])

    # ═══ §120. MT-8 日志集中查看（admin only） ═══
    from app.routers.logs_viewer import router as logs_viewer_router
    app.include_router(logs_viewer_router, tags=["admin-logs"])

    # ═══ §121. V3 Req 1: 归档项目例外通道 ═══
    from app.routers.archived_exception import router as archived_exception_router
    from app.routers.archived_exception import unarchive_router
    app.include_router(archived_exception_router, tags=["归档例外通道"])
    app.include_router(unarchive_router, tags=["归档例外通道"])

    # ═══ §122. V3 Req 6.5: AI 内容溯源（pending / confirm / revise / reject） ═══
    from app.routers.ai_content import router as ai_content_router
    app.include_router(ai_content_router, tags=["AI 内容溯源"])

    # ═══ §130. doc-level-ai-chat: 文档级 AI 对话（streaming + 留痕 + 采纳确认流） ═══
    from app.routers.doc_ai_chat import router as doc_ai_chat_router
    app.include_router(doc_ai_chat_router, tags=["文档级AI对话"])

    # ═══ §130.1 MCP scoped REST（dsh-agent-panel-integration Task 25 / Req 11.5~11.9） ═══
    # 🔴 6 个 /api/ai-chat/mcp/* 端点（tokens / tokens/child / tokens/revoke /
    #    tools / tools/call / budget/{run_id}）此前从未 include → 整套 MCP scoped token
    #    能力（ResourceAccessResolver 校验 + ExportMaskService 脱敏 + 预算 + 哈希链审计）
    #    对调用方是 404。前缀 /api/ai-chat/mcp 与 doc_ai_chat 的静态段/`/doc/{..}` 路径
    #    不重叠，注册顺序无歧义。全部端点均已带鉴权依赖
    #    （get_current_user 或 _validate_mcp_token），不新增未认证入口。
    from app.routers.ai_chat_mcp import router as ai_chat_mcp_router
    app.include_router(ai_chat_mcp_router, tags=["AI Chat MCP"])

    # ═══ §130.2 DSH 子进程模型请求环回转发（dsh-kb-ocr-local-first-routing ADR-DKR-001） ═══
    # 只收本机直连 + run 令牌（HMAC、绑定 run、短时效），不接受登录态、不对浏览器开放。
    from app.routers.dsh_model_forward import router as dsh_model_forward_router
    app.include_router(dsh_model_forward_router)

    # ═══ §123. V3 Req 7.4: 跨模块冲突调解（list_pending / list / resolve） ═══
    from app.routers.cross_module_conflicts import router as cross_module_conflicts_router
    app.include_router(cross_module_conflicts_router, tags=["跨模块冲突调解"])

    # ═══ §124. V3 Req 9.2: 数据信任度聚合查询 ═══
    from app.routers.trust_score import router as trust_score_router
    app.include_router(trust_score_router, tags=["数据信任度"])

    # ═══ §125. V3 Req 10.2: 可解释状态机 ═══
    from app.routers.status_machine import router as status_machine_router
    app.include_router(status_machine_router, tags=["可解释状态机"])

    # ═══ §126. V3 Req 11.3: 时光机自动快照 ═══
    from app.routers.time_machine import router as time_machine_router
    app.include_router(time_machine_router, tags=["时光机"])

    # ═══ §126b. 试算表版本快照 ═══
    from app.routers.tb_snapshot import router as tb_snapshot_router
    app.include_router(tb_snapshot_router, tags=["trial-balance-snapshots"])

    # ═══ §127. 审计日志哈希链校验 ═══
    from app.routers.audit_logs import router as audit_logs_router
    app.include_router(audit_logs_router, prefix="/api", tags=["audit-logs"])

    # ═══ §128. Refinement Round 1/2 补注册（此前漏注册导致端点 404） ═══
    # 这些 router 文件早已存在且功能完整，但从未在 router_registry 注册。
    # check_router_registration.py pre-commit hook 检出后统一补齐。
    from app.routers.archive import router as archive_router
    from app.routers.batch_assign_enhanced import router as batch_assign_enhanced_router
    from app.routers.batch_brief import router as batch_brief_router
    from app.routers.cost_overview import router as cost_overview_router
    from app.routers.knowledge_tsj import router as knowledge_tsj_router
    from app.routers.rotation import router as rotation_router
    from app.routers.workhour_approve import router as workhour_approve_router
    from app.routers.workpaper_remind import router as workpaper_remind_router

    # 自带完整 /api 前缀的 router（直接注册，不加额外前缀）
    # Task 16 CROSS-CUTTING-WP-GATE：含 {wp_id} 的 router（workpaper_remind/batch_assign_enhanced）
    # 经 include_router_with_wp_gate 附加 dedicated_wp_gate（对无 wp_id 路由安全 no-op）。
    from app.routers._wp_gate import include_router_with_wp_gate as _inc_wp_gate

    for r in [
        archive_router,              # /api/projects/{project_id}/archive/*
        batch_assign_enhanced_router,  # /api/workpapers/batch-assign-enhanced
        batch_brief_router,          # /api/projects/briefs/batch
        cost_overview_router,        # /api/projects/{project_id}/cost-overview
        knowledge_tsj_router,        # /api/knowledge/tsj/*
        workhour_approve_router,     # /api/workhours/batch-approve
        workpaper_remind_router,     # /api/projects/{project_id}/workpapers/*
    ]:
        _inc_wp_gate(app, r)

    # rotation_router 内部 prefix="/rotation"，需补 /api 前缀 → /api/rotation/*
    app.include_router(rotation_router, prefix="/api")

    # ═══ §136. review-prompt-sheet-level-split: 底稿级复核提示词 ═══
    from app.routers.review_prompt import router as review_prompt_router
    app.include_router(review_prompt_router, tags=["review-prompt"])

    # ═══ §131. platform-linkage-contract-stale P0-3: 路由解析 ═══
    from app.routers.linkage_resolve import router as linkage_resolve_router
    app.include_router(linkage_resolve_router, tags=["linkage"])

    # ═══ §132. platform-linkage-contract-stale P1-1: 统一穿透查询 ═══
    from app.routers.linkage_trace import router as linkage_trace_router
    app.include_router(linkage_trace_router, tags=["linkage"])

    # ═══ §133. ACNR 地址坐标名称注册中心（M0 只读 lookup/resolve） ═══
    from app.routers.acnr import router as acnr_router
    app.include_router(acnr_router, tags=["ACNR"])

    # ═══ §133. zero-downtime-deployment: DB-backed Feature Flags V2 (灰度) ═══
    from app.api.feature_flags import router as feature_flags_v2_router
    app.include_router(feature_flags_v2_router, tags=["Feature Flags V2"])

    # ═══ §134. 底稿编制指导面板 ═══
    from app.routers.wp_guidance_chat import router as wp_guidance_chat_router
    _inc_wp_gate(app, wp_guidance_chat_router, tags=["底稿编制指导"])

    # ═══ §135. evidence-governance: Facade + Ref + OCR ═══
    from app.routers.evidence_governance import router as evidence_governance_router
    from app.routers.evidence_governance import (
        attachments_router as evidence_governance_attachments_router,
    )
    from app.routers.evidence_governance import (
        observability_router as evidence_governance_observability_router,
    )
    from app.routers.evidence_ref_router import router as evidence_ref_router
    from app.routers.ocr_governance_router import router as ocr_governance_router

    # Wave 9 HTTP 接线：AI 门禁 / Citation / Review / Archive / Legal Hold thin routers
    # （委托既有 evidence_governance 服务；UAT-09/10/11/12/13 经网络契约可达）。
    from app.routers.ai_evidence_gate_router import router as ai_evidence_gate_router
    from app.routers.citation_router import router as citation_router
    from app.routers.review_evidence_router import router as review_evidence_router
    from app.routers.archive_manifest_router import router as archive_manifest_router
    from app.routers.legal_hold_router import router as legal_hold_router

    for r in (
        evidence_governance_router,
        evidence_governance_observability_router,
        evidence_governance_attachments_router,
        evidence_ref_router,
        ocr_governance_router,
        ai_evidence_gate_router,
        citation_router,
        review_evidence_router,
        archive_manifest_router,
        legal_hold_router,
    ):
        app.include_router(r)
