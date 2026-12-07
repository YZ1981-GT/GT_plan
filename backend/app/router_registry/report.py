"""报表与附注路由注册

覆盖原 router_registry.py 中以下分组：
  §4  报表与附注（report_config/reports/cfs/disclosure_notes/audit_report/export/...）
  §44 报表 Excel 导出
  §45 附注 Word 导出
  §46 附注国企版↔上市版互转
  §47 附注高级功能（上年导入/交叉引用/变动分析）
  §48 Sprint 10：集团模板继承与下发
  §49 Sprint 10：附注章节锁定
  §50 Sprint 10：报表附注数据锁定与版本快照
  §52 Sprint 10：附注章节模板可扩展性
  §92 Phase 3 F1 双向穿透：附注来源追溯
  §93 Phase 3 F1.2 双向穿透：报表行构成科目
  §94 Phase 4 F2: 多年度对比分析
  §105 公式推送（chain-closure-phase2-formula-push-engine）
"""
from fastapi import FastAPI


def register_report_routers(app: FastAPI) -> None:
    """注册报表与附注相关路由"""

    # ═══ §4. 报表与附注 ═══
    from app.routers.report_config import router as rc_router
    from app.routers.reports import router as reports_router
    from app.routers.cfs_worksheet import router as cfs_router
    from app.routers.disclosure_notes import router as dn_router
    from app.routers.audit_report import router as ar_router
    from app.routers.export import router as export_router
    from app.routers.note_templates import router as nt_router
    from app.routers.note_wp_mapping import router as nwm_router
    from app.routers.note_trim import router as ntr_router
    from app.routers.note_ai import router as nai_router
    from app.routers.report_trace import router as rt_router
    from app.routers.word_export import router as word_export_router
    from app.routers.report_mapping import router as report_mapping_router
    from app.routers.deliverable import router as deliverable_router
    # 从 report_config 迁出的两个子路由（同前缀 /api/report-config），紧随其后注册以保持匹配顺序
    from app.routers.tb_detail_formulas import router as tb_detail_router
    from app.routers.report_drill_down import router as drill_down_router
    # 同前缀、只有字面量段的路由必须**先于**含参数段的路由注册（Starlette 按注册顺序取第一条命中）：
    # row-note-mapping / candidates 否则被 report_config 的 GET /{config_id} 截走；note_wp_mapping 的 /{pid}/wp-mapping、
    # note_trim 的 /{pid}/sections… 否则被 disclosure_notes 的 /{pid}/{year}… 截走。守卫 tests/test_route_shadow_guard.py。
    from app.routers.report_row_note_mapping import router as row_note_router
    from app.routers.report_config_baseline import router as report_config_baseline_router

    app.include_router(row_note_router, tags=["报表与附注"])
    # §98 report-config-baseline（主模板回填 + 联动）：原在本组之后注册，/candidates 被 /{config_id} 截走
    app.include_router(report_config_baseline_router, tags=["report-config-baseline"])
    for r in [rc_router, tb_detail_router, drill_down_router, reports_router, cfs_router,
              nwm_router, ntr_router, dn_router, ar_router,
              export_router, nt_router, nai_router,
              rt_router, word_export_router, report_mapping_router]:
        app.include_router(r, tags=["报表与附注"])

    app.include_router(deliverable_router, tags=["deliverable-center"])

    # ═══ deliverable-lineage-and-writeback: 溯源 + 章节状态 ═══
    from app.routers.deliverable_lineage import router as deliverable_lineage_router
    app.include_router(deliverable_lineage_router, tags=["deliverable-lineage"])

    # ═══ §44. 报表 Excel 导出 ═══
    from app.routers.report_export import router as report_export_router
    app.include_router(report_export_router, tags=["report-export"])

    # ═══ §45. 附注 Word 导出 ═══
    from app.routers.note_export import router as note_export_router
    app.include_router(note_export_router, tags=["note-export"])

    # ═══ §46. 附注国企版↔上市版互转 ═══
    from app.routers.note_conversion import router as note_conversion_router
    app.include_router(note_conversion_router, tags=["note-conversion"])

    # ═══ §47. 附注高级功能（上年导入/交叉引用/变动分析） ═══
    from app.routers.note_advanced import router as note_advanced_router
    app.include_router(note_advanced_router, tags=["note-advanced"])

    # ═══ §48. Sprint 10：集团模板继承与下发 ═══
    from app.routers.note_group_template import router as note_group_template_router
    app.include_router(note_group_template_router, tags=["note-group-template"])

    # ═══ §49. Sprint 10：附注章节锁定（多人协作） ═══
    from app.routers.note_section_lock import router as note_section_lock_router
    app.include_router(note_section_lock_router, tags=["note-section-lock"])

    # ═══ §50. Sprint 10：报表附注数据锁定与版本快照 ═══
    from app.routers.note_data_lock import router as note_data_lock_router
    app.include_router(note_data_lock_router, tags=["note-data-lock"])

    # ═══ §52. Sprint 10：附注章节模板可扩展性 ═══
    from app.routers.note_custom_section import router as note_custom_section_router
    app.include_router(note_custom_section_router, tags=["note-custom-section"])

    # ═══ §52b. Sprint 3 Task 3.2：项目级自定义附注模板存储 + 版本回滚 ═══
    from app.routers.note_custom_template import router as note_custom_template_router
    app.include_router(note_custom_template_router, tags=["note-custom-template"])

    # ═══ §92. Phase 3 F1 双向穿透：附注来源追溯 ═══
    from app.routers.note_trace import router as note_trace_router
    app.include_router(note_trace_router, tags=["note-trace"])

    # ═══ §93. Phase 3 F1.2 双向穿透：报表行构成科目 ═══
    from app.routers.reports import line_composition_router
    app.include_router(line_composition_router, tags=["report-line-composition"])

    # ═══ §93b. Sprint 4 Task 4.3：报表行 → 附注引用反向溯源 ═══
    from app.routers.report_note_references import router as report_note_refs_router
    app.include_router(report_note_refs_router, tags=["report-note-references"])

    # ═══ §94. Phase 4 F2: 多年度对比分析 ═══
    from app.routers.reports import multi_year_router
    app.include_router(multi_year_router, tags=["multi-year-compare"])

    # ═══ §95. Sprint A.7：集团附注模板基线（D6 升级） ═══
    from app.routers.group_note_baseline import router as group_note_baseline_router
    app.include_router(group_note_baseline_router, tags=["group-note-baseline"])

    # ═══ §96. Sprint C.0：附注离线导出/导入（D15） ═══
    from app.routers.note_offline import router as note_offline_router
    app.include_router(note_offline_router, tags=["note-offline"])

    # ═══ §97. wp-traceability-panel：统一溯源端点 ═══
    from app.routers.lineage import router as lineage_router
    app.include_router(lineage_router, tags=["lineage"])

    # ═══ §98. report-config-baseline：主模板回填 + 联动 —— 已移到 §4 先于 report_config 注册 ═══

    # ═══ §99. P2-2: 签发一致性清单 ═══
    from app.routers.signoff_checklist import router as signoff_checklist_router
    app.include_router(signoff_checklist_router, tags=["signoff-checklist"])

    # ═══ §100. formula-management-library：logic_check 报表勾稽执行端点 ═══
    from app.routers.formula_logic_check import router as formula_logic_check_router
    app.include_router(formula_logic_check_router, tags=["formula-logic-check"])

    # ═══ §101. formula-management-library：全局一键刷新统一入口（合伙人专属） ═══
    from app.routers.draft_refresh import router as draft_refresh_router
    app.include_router(draft_refresh_router, tags=["draft-refresh"])

    # ═══ §102. formula-management-library：公式模块导入导出 + 编报说明单一源 ═══
    from app.routers.formula_import_export import router as formula_ie_router
    app.include_router(formula_ie_router, tags=["formula-import-export"])

    # ═══ §103. formula-management-library：全局刷新范围动态发现（合伙人专属，Req 20） ═══
    from app.routers.refresh_scopes import router as refresh_scopes_router
    app.include_router(refresh_scopes_router, tags=["refresh-scopes"])

    # ═══ §104. disclosure-payload-authority-source：披露同步覆盖率只读查询 ═══
    from app.routers.disclosure_sync_coverage import router as disclosure_coverage_router
    app.include_router(disclosure_coverage_router, tags=["disclosure-sync-coverage"])

    # ═══ §105. chain-closure-phase2-formula-push-engine：公式推送（规则 / 立即推送 / 采用 / 锁定） ═══
    from app.routers.formula_push import router as formula_push_router
    app.include_router(formula_push_router, tags=["formula-push"])
    # formula-management-ux-improvements B1：全局覆盖率端点（无需项目权限）
    from app.routers.formula_push import global_router as formula_push_global_router
    app.include_router(formula_push_global_router, tags=["formula-push"])

    # ═══ formula-hub-data-chain-closure：公式管理数据中枢（链路状态 / 来源 / 统一刷新 / 表间关联） ═══
    from app.routers.formula_hub import router as formula_hub_router
    app.include_router(formula_hub_router, tags=["formula-hub"])

    # ═══ §106. disclosure-note-doc-upload-and-batch-fill：附注内容模板与正文批量导入 ═══
    from app.routers.note_content_templates import router as note_ct_router
    app.include_router(note_ct_router, tags=["note-content-templates"])

    from app.routers.note_text_batch import router as note_tb_router
    app.include_router(note_tb_router, tags=["note-text-batch"])

    # ═══ §108. partner-manager-edit-permission：附注编辑权限判定查询 ═══
    from app.routers.note_edit_permission import router as note_edit_perm_router
    app.include_router(note_edit_perm_router, tags=["note-edit-permission"])

    # ═══ §107. formula-global-settings-sync：公式全局设置 / 本项目适配 / 待确认 / 应用到其他 ═══
    from app.routers.formula_settings import project_router as fs_project_router
    from app.routers.formula_settings import router as fs_router
    app.include_router(fs_router, tags=["formula-settings"])
    app.include_router(fs_project_router, tags=["formula-settings"])

    # 公式模板：保存 / 共享 / 订阅 / 发布新版本 / 退订 / 设为全局（R13）
    from app.routers.formula_templates import project_router as ft_project_router
    from app.routers.formula_templates import router as ft_router
    app.include_router(ft_router, tags=["formula-templates"])
    app.include_router(ft_project_router, tags=["formula-templates"])

    # ═══ §108. unified-formula-registry：公式目录 + 函数清单 ═══
    from app.routers.formula_catalog import router as fc_router
    app.include_router(fc_router, tags=["formula-catalog"])

    # ═══ §109. note-disclosure-pull-regression-and-headless-backend：离屏披露手工触发（Node 执行器） ═══
    from app.routers.note_headless_refresh import router as note_headless_router
    app.include_router(note_headless_router, tags=["note-headless-refresh"])
