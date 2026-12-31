"""底稿管理路由注册 — 按 6 大聚合组 + 辅助组循环注册

分组方案（design §7.1）：
  模板管理: wp_template / wp_template_metadata / wp_template_files / wp_template_xlsx / wp_template_docx / wp_template_download / wp_template_version
  生命周期: working_paper / workpaper_batch_status / wp_batch_ops / wp_progress / wp_prerequisite_status / wp_procedure_status
  复核:     wp_review / wp_review_status / wp_cell_annotations / review_records_global / wp_eqcr_evaluation
  渲染:     wp_render_config / wp_classification / wp_html_save / wp_program_row_access / wp_xlsx_export / wp_index_resolve / wp_workpaper_index_resolve / wp_trace / wp_disclosure_sync
  数据:     formula / wp_mapping / wp_data_rules / wp_prefill_context / wp_prefill_preview / wp_user_formulas / wp_cross_check / wp_dependencies / sampling / sampling_enhanced / cutoff_sampling / voucher_sampling / aging_analysis / data_fetch_custom
  搜索:     wp_search / wp_version_search / global_search / wp_health_dashboard
  程序管理: wp_procedures / wp_procedure_trim / wp_step_mapping / wp_evidence
  AI与辅助: wp_ai / wp_ai_confirm / wp_chat / wp_explanation
  其他:     qc / wp_storage / wp_download / workpaper_summary / process_record / review_conversations / annotations / background_jobs / wp_data_rules / excel_html / wp_structure / wp_manuals / wp_fine_rules
"""
from fastapi import FastAPI


def register_workpaper_routers(app: FastAPI) -> None:
    """注册底稿管理相关路由（6 大聚合组 + 辅助组，循环注册）"""
    from app.routers.wp_template import router as wp_template
    from app.routers.wp_template_metadata import router as wp_template_metadata
    from app.routers.wp_template_files import router as wp_template_files
    from app.routers.wp_template_xlsx import router as wp_template_xlsx
    from app.routers.wp_template_docx import router as wp_template_docx
    from app.routers.wp_template_download import router as wp_template_download
    from app.routers.wp_template_version import router as wp_template_version
    from app.routers.wp_template_list import router as wp_template_list
    # spec excel-template-override-layer-and-onlyoffice-template-editor Task 16：
    # 模板覆盖层（解析来源 / 版本 / OO 编辑会话 / 上传替换 / 回滚）。
    from app.routers.wp_template_override_router import router as wp_template_override
    from app.routers.working_paper import router as working_paper
    from app.routers.wp_editor_router import router as wp_editor
    from app.routers.wp_batch_router import router as wp_batch_domain
    from app.routers.wp_relation_router import router as wp_relation_domain
    from app.routers.wp_review_router import router as wp_review_domain
    from app.routers.workpaper_batch_status import router as workpaper_batch_status
    from app.routers.wp_batch_ops import router as wp_batch_ops
    from app.routers.wp_progress import router as wp_progress
    from app.routers.wp_prerequisite_status import router as wp_prerequisite_status
    from app.routers.wp_procedure_status import router as wp_procedure_status
    from app.routers.wp_procedure_status import categories_router as wp_procedure_categories
    from app.routers.wp_review import router as wp_review
    from app.routers.wp_review_status import router as wp_review_status
    from app.routers.wp_cell_annotations import router as wp_cell_annotations
    from app.routers.review_records_global import router as review_records_global
    from app.routers.wp_eqcr_evaluation import router as wp_eqcr_evaluation
    from app.routers.wp_render_config import router as wp_render_config
    from app.routers.wp_account_host import router as wp_account_host
    from app.routers.row_name_alignment_router import router as row_name_alignment_router
    from app.routers.wp_classification import router as wp_classification
    from app.routers.wp_html_save import router as wp_html_save
    from app.routers.wp_client_booked_adjustments import router as wp_client_booked_adjustments
    from app.routers.wp_program_row_access import router as wp_program_row_access
    from app.routers.wp_xlsx_export import router as wp_xlsx_export
    from app.routers.wp_index_resolve import router as wp_index_resolve
    from app.routers.wp_workpaper_index_resolve import router as wp_workpaper_index_resolve
    from app.routers.wp_trace import router as wp_trace
    from app.routers.wp_disclosure_sync import router as wp_disclosure_sync
    from app.routers.wp_disclosure_sync import html_sync_router as wp_disclosure_sync_html
    from app.routers.formula import router as formula
    from app.routers.wp_mapping import router as wp_mapping
    from app.routers.wp_data_rules import router as wp_data_rules
    from app.routers.wp_prefill_context import router as wp_prefill_context
    from app.routers.wp_prefill_preview import router as wp_prefill_preview
    from app.routers.wp_user_formulas import router as wp_user_formulas
    from app.routers.wp_user_formulas_v2 import router as wp_user_formulas_v2
    from app.routers.wp_cross_check import router as wp_cross_check
    from app.routers.wp_dependencies import router as wp_dependencies
    from app.routers.sampling import router as sampling
    from app.routers.sampling_enhanced import router as sampling_enhanced
    from app.routers.aging_analysis import router as aging_analysis
    from app.routers.data_fetch_custom import router as data_fetch_custom
    from app.routers.wp_search import router as wp_search
    from app.routers.wp_version_search import router as wp_version_search
    from app.routers.global_search import router as global_search
    from app.routers.wp_health_dashboard import router as wp_health_dashboard
    from app.routers.wp_procedures import router as wp_procedures
    from app.routers.wp_procedure_trim import router as wp_procedure_trim
    from app.routers.wp_step_mapping import router as wp_step_mapping
    from app.routers.wp_evidence import router as wp_evidence
    from app.routers.wp_ai import router as wp_ai
    from app.routers.wp_ai_confirm import router as wp_ai_confirm
    from app.routers.wp_chat import router as wp_chat
    from app.routers.wp_explanation import router as wp_explanation
    from app.routers.qc import router as qc
    from app.routers.wp_storage import router as wp_storage
    from app.routers.wp_download import router as wp_download
    from app.routers.workpaper_summary import router as workpaper_summary
    from app.routers.process_record import router as process_record
    from app.routers.review_conversations import router as review_conversations
    from app.routers.annotations import router as annotations
    from app.routers.background_jobs import router as background_jobs
    from app.routers.excel_html import router as excel_html
    from app.routers.wp_structure import router as wp_structure
    from app.routers.wp_manuals import router as wp_manuals
    from app.routers.wp_fine_rules import router as wp_fine_rules
    from app.routers.audit_check import router as audit_check
    from app.routers.wp_offline import router as wp_offline
    from app.routers.wp_audit_flow_graph import router as wp_audit_flow_graph
    from app.routers.wp_sheet_lock import router as wp_sheet_lock
    from app.routers.standard_conversion import router as standard_conversion
    from app.routers.attachment_lineage import router as attachment_lineage
    from app.routers.wp_functional_actions import router as wp_functional_actions
    from app.routers.wp_formula import router as wp_formula
    # 自定义底稿（componentType=custom）单元格编辑 + 投影刷新
    # spec: custom-workpaper-dual-mode-formula-and-batch Wave 2 Task 6
    from app.routers.custom_workpaper_cells import router as custom_workpaper_cells
    # spec custom-workpaper-template-ingestion-and-sync-closure Task 4：
    # 新链 /api/custom-template-ingestion/* 必须 include_router，否则启动 WARNING
    # 且前端上传 404（service 单测绿、路由表空）。无 {wp_id}，自带 capability 校验。
    from app.routers.custom_template_ingestion import router as custom_template_ingestion
    # publication registry 端点（list / instantiate / commit-visibility）——
    # 从 custom_template_ingestion 抽出以守 800 行门禁，前缀相同。
    from app.routers.custom_template_publications import router as custom_template_publications
    # spec workpaper-page-formula-toolbar-closure Task 3：
    # GET/POST /api/workpapers/{wp_id}/capability-snapshot|capability-assert
    from app.routers.wp_capability_snapshot import router as wp_capability_snapshot
    from app.routers.bad_debt_rows import router as bad_debt_rows
    from app.routers.account_packages import router as account_packages
    from app.routers.wp_export_import_router import router as wp_export_import
    from app.routers.wp_template_copy_router import router as wp_template_copy
    from app.routers.cf_verification import router as cf_verification
    from app.routers.review_workflow import router as review_workflow_router, signing_router, my_signing_router
    from app.routers.wp_procedure_tables import router as wp_procedure_tables
    from app.routers.wp_field_overrides import router as wp_field_overrides
    from app.routers.wp_report_analysis import router as wp_report_analysis
    from app.routers.wp_misstatement import router as wp_misstatement
    from app.routers.checklist_responses import router as checklist_responses
    from app.routers.completion_phase import router as completion_phase
    from app.routers.a17_summary import router as a17_summary
    from app.routers.a18_regulatory import router as a18_regulatory
    from app.routers.b14_ai_generate import router as b14_ai_generate
    from app.routers.a171_ai_generate import router as a171_ai_generate
    from app.routers.a177_ai_generate import router as a177_ai_generate
    from app.routers.a176_docx_sync import router as a176_docx_sync
    from app.routers.a21_review import router as a21_review
    from app.routers.wp_export_word import router as wp_export_word
    from app.routers.b5_version import router as b5_version
    from app.routers.analytical_review_save import router as analytical_review_save
    from app.routers.wp_render_strategies._d1_import_export import router as d1_import_export
    from app.routers.wp_render_strategies._d1_ai_generate import router as d1_ai_generate
    from app.routers.wp_render_strategies._d2_import_export import router as d2_import_export
    from app.routers.wp_render_strategies._d2_vc_import_export import router as d2_vc_import_export
    from app.routers.wp_render_strategies._d2_ai_generate import router as d2_ai_generate
    from app.routers.wp_render_strategies._d2_derecognition import router as d2_derecognition
    from app.routers.wp_render_strategies._d1_disclosure_export import router as d1_disclosure_export
    from app.routers.wp_render_strategies._d3_import_export import router as d3_import_export
    from app.routers.wp_render_strategies._d3_ai_generate import router as d3_ai_generate
    from app.routers.wp_render_strategies._d4_import_export import router as d4_import_export
    from app.routers.wp_render_strategies._d4_ai_generate import router as d4_ai_generate
    from app.routers.wp_render_strategies._d4_contract_ocr import router as d4_contract_ocr
    from app.routers.wp_render_strategies._d5_import_export import router as d5_import_export
    from app.routers.wp_render_strategies._d5_ai_generate import router as d5_ai_generate
    from app.routers.wp_render_strategies._d6_import_export import router as d6_import_export
    from app.routers.wp_render_strategies._d6_ai_generate import router as d6_ai_generate
    from app.routers.wp_render_strategies._d7_import_export import router as d7_import_export
    from app.routers.wp_render_strategies._d7_ai_generate import router as d7_ai_generate
    from app.routers.wp_render_strategies._e1_import_export import router as e1_import_export
    from app.routers.wp_render_strategies._e1_statement_ocr import router as e1_statement_ocr
    from app.routers.wp_render_strategies._e1_cutoff_ocr import router as e1_cutoff_ocr
    from app.routers.wp_render_strategies._e1_large_check_ocr import router as e1_large_check_ocr
    # E1-10 账户清单 / E1-11 账户承诺书 / E1-18 征信报告识别：2026-07 建好后一直没挂上（前端恒 404，
    # attachment-inline-preview 走查发现）；守卫 test_router_modules_mounted.py
    from app.routers.wp_render_strategies._e1_account_list_ocr import router as e1_account_list_ocr
    from app.routers.wp_render_strategies._e1_commit_ocr import router as e1_commit_ocr
    from app.routers.wp_render_strategies._e1_credit_ocr import router as e1_credit_ocr
    from app.routers.wp_render_strategies._f1_import_export import router as f1_import_export
    from app.routers.wp_render_strategies._f1_ai_generate import router as f1_ai_generate
    from app.routers.wp_render_strategies._f2_import_export import router as f2_import_export
    from app.routers.wp_render_strategies._f2_inventory_main_ai import router as f2_ai_generate
    from app.routers.wp_render_strategies._f2_contract_ocr import router as f2_contract_ocr
    from app.routers.wp_render_strategies._f2_valuation_import_export import router as f2_val_import_export
    from app.routers.wp_render_strategies._f2_valuation_ai import router as f2_val_ai_generate
    from app.routers.wp_render_strategies._f2_special_import_export import router as f2_spe_import_export
    from app.routers.wp_render_strategies._f2_stocktake_import_export import router as f2_st_import_export
    from app.routers.wp_render_strategies._f2_stocktake_contract_ocr import router as f2_st_contract_ocr
    from app.routers.wp_render_strategies._f2_stocktake_ai import router as f2_st_ai_generate
    from app.routers.wp_render_strategies._f2_stocktake_plan_sync import router as f2_st_plan_sync
    from app.routers.wp_render_strategies._f2_stocktake_summary_sync import router as f2_st_summary_sync
    from app.routers.wp_render_strategies._f2_special_ai import router as f2_spe_ai_generate
    from app.routers.wp_render_strategies._f2_special_contract_ocr import router as f2_spe_contract_ocr
    from app.routers.wp_render_strategies._f2_valuation_contract_ocr import router as f2_val_contract_ocr
    from app.routers.wp_render_strategies._f3_import_export import router as f3_import_export
    from app.routers.wp_render_strategies._f3_notes_payable_ai import router as f3_ai_generate
    from app.routers.wp_render_strategies._f3_contract_ocr import router as f3_contract_ocr
    from app.routers.wp_render_strategies._f4_import_export import router as f4_import_export
    from app.routers.wp_render_strategies._f4_accounts_payable_ai import router as f4_ai_generate
    from app.routers.wp_render_strategies._f4_contract_ocr import router as f4_contract_ocr
    # spec attachment-confirmation-evidence-loop 需求 3：函证替代程序按单据类型识别（9 个替代程序页共用）
    from app.routers.wp_render_strategies._confirmation_alt_doc_ocr import router as confirmation_alt_doc_ocr
    from app.routers.wp_render_strategies._f5_import_export import router as f5_import_export
    from app.routers.wp_render_strategies._f5_cost_of_sales_ai import router as f5_ai_generate
    from app.routers.wp_render_strategies._f5_contract_ocr import router as f5_contract_ocr
    from app.routers.wp_render_strategies._f0_import_export import router as f0_import_export
    from app.routers.wp_render_strategies._g0_confirmation_import_export import router as g0_import_export
    from app.routers.wp_render_strategies._g0_confirmation_ai import router as g0_ai_generate
    from app.routers.wp_render_strategies._h0_confirmation_import_export import router as h0_import_export
    from app.routers.wp_render_strategies._h0_confirmation_ai import router as h0_ai_generate
    from app.routers.wp_render_strategies._k0_confirmation_import_export import router as k0_import_export
    from app.routers.wp_render_strategies._k0_confirmation_ai import router as k0_ai_generate
    from app.routers.wp_render_strategies._l0_confirmation_import_export import router as l0_import_export
    from app.routers.wp_render_strategies._l0_confirmation_ai import router as l0_ai_generate
    from app.routers.wp_render_strategies._g1_trading_financial_assets_import_export import router as g1_import_export
    from app.routers.wp_render_strategies._g1_trading_financial_assets_ai import router as g1_ai_generate
    from app.routers.wp_render_strategies._g1_contract_ocr import router as g1_contract_ocr
    from app.routers.wp_render_strategies._g2_interest_receivable_import_export import router as g2_import_export
    from app.routers.wp_render_strategies._g2_interest_receivable_ai import router as g2_ai_generate
    from app.routers.wp_render_strategies._g3_dividend_receivable_import_export import router as g3_import_export
    from app.routers.wp_render_strategies._g3_dividend_receivable_ai import router as g3_ai_generate
    from app.routers.wp_render_strategies._g4_bond_investment_main_import_export import router as g4_main_import_export
    from app.routers.wp_render_strategies._g4_bond_investment_main_ai import router as g4_main_ai_generate
    from app.routers.wp_render_strategies._g4_bond_investment_sppi_import_export import router as g4_sppi_import_export
    from app.routers.wp_render_strategies._g4_bond_investment_sppi_ai import router as g4_sppi_ai_generate
    from app.routers.wp_render_strategies._g4_bond_investment_ecl_import_export import router as g4_ecl_import_export
    from app.routers.wp_render_strategies._g4_bond_investment_ecl_ai import router as g4_ecl_ai_generate
    from app.routers.wp_render_strategies._g6_other_bond_investment_main_import_export import router as g6_main_import_export
    from app.routers.wp_render_strategies._g6_other_bond_investment_main_ai import router as g6_main_ai_generate
    from app.routers.wp_render_strategies._g6_other_bond_investment_sppi_import_export import router as g6_sppi_import_export
    from app.routers.wp_render_strategies._g6_other_bond_investment_sppi_ai import router as g6_sppi_ai_generate
    from app.routers.wp_render_strategies._g6_other_bond_investment_ecl_import_export import router as g6_ecl_import_export
    from app.routers.wp_render_strategies._g6_other_bond_investment_ecl_ai import router as g6_ecl_ai_generate
    from app.routers.wp_render_strategies._g7_long_term_equity_main_import_export import router as g7_main_import_export
    from app.routers.wp_render_strategies._g7_long_term_equity_main_ai import router as g7_main_ai_generate
    from app.routers.wp_render_strategies._g7_long_term_equity_method_import_export import router as g7_method_import_export
    from app.routers.wp_render_strategies._g7_long_term_equity_method_ai import router as g7_method_ai_generate
    from app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_import_export import router as g7_sub_import_export
    from app.routers.wp_render_strategies._g7_long_term_equity_subsidiary_ai import router as g7_sub_ai_generate
    from app.routers.wp_render_strategies._g12_net_hedge_gains_import_export import router as g12_import_export
    from app.routers.wp_render_strategies._g12_net_hedge_gains_ai import router as g12_ai_generate
    from app.routers.wp_render_strategies._g13_fair_value_changes_import_export import router as g13_import_export
    from app.routers.wp_render_strategies._g13_fair_value_changes_ai import router as g13_ai_generate
    from app.routers.wp_render_strategies._g14_credit_impairment_loss_import_export import router as g14_import_export
    from app.routers.wp_render_strategies._g14_credit_impairment_loss_ai import router as g14_ai_generate
    from app.routers.wp_render_strategies._g8_other_equity_instruments_import_export import router as g8_import_export
    from app.routers.wp_render_strategies._g8_other_equity_instruments_validate import router as g8_validate
    from app.routers.wp_render_strategies._g8_other_equity_instruments_ai import router as g8_ai_generate
    from app.routers.wp_render_strategies._g8_contract_ocr import router as g8_contract_ocr
    from app.routers.wp_render_strategies._g9_other_noncurrent_financial_import_export import router as g9_import_export
    from app.routers.wp_render_strategies._g9_other_noncurrent_financial_validate import router as g9_validate
    from app.routers.wp_render_strategies._g9_other_noncurrent_financial_ai import router as g9_ai_generate
    from app.routers.wp_render_strategies._g9_contract_ocr import router as g9_contract_ocr
    from app.routers.wp_render_strategies._g10_trading_financial_liabilities_import_export import router as g10_import_export
    from app.routers.wp_render_strategies._g10_trading_financial_liabilities_ai import router as g10_ai_generate
    from app.routers.wp_render_strategies._g10_trading_financial_liabilities_validate import router as g10_validate
    from app.routers.wp_render_strategies._g10_contract_ocr import router as g10_contract_ocr
    from app.routers.wp_render_strategies._g11_investment_income_import_export import router as g11_import_export
    from app.routers.wp_render_strategies._g11_investment_income_ai import router as g11_ai_generate
    from app.routers.wp_render_strategies._g11_contract_ocr import router as g11_contract_ocr
    from app.routers.wp_render_strategies._g11_investment_income_validate import router as g11_validate
    from app.routers.wp_render_strategies._h10_asset_disposal_income_import_export import router as h10_import_export
    from app.routers.wp_render_strategies._h10_asset_disposal_income_validate import router as h10_validate
    from app.routers.wp_render_strategies._h10_asset_disposal_income_ai import router as h10_ai_generate
    from app.routers.wp_render_strategies._i1_amortization_engine import router as i1_amortization
    from app.routers.wp_render_strategies._h1_import_export import router as h1_import_export
    from app.routers.wp_render_strategies._h1_ai_generate import router as h1_ai_generate
    from app.routers.wp_render_strategies._h1_depreciation_engine import router as h1_depreciation
    from app.routers.wp_render_strategies._h1_property_ocr import router as h1_property_ocr
    from app.routers.wp_render_strategies._h1_stocktake_summary_ocr import router as h1_stocktake_summary_ocr
    from app.routers.wp_render_strategies._h1_stocktake_plan_export import router as h1_stocktake_plan_export
    from app.routers.wp_render_strategies._i1_ai_generate import router as i1_ai_generate
    from app.routers.wp_render_strategies._i2_import_export import router as i2_import_export
    from app.routers.wp_render_strategies._i2_ai_generate import router as i2_ai_generate
    from app.routers.wp_render_strategies._i2_capitalization_engine import router as i2_capitalization
    from app.routers.wp_render_strategies._i3_import_export import router as i3_import_export
    from app.routers.wp_render_strategies._i3_ai_generate import router as i3_ai_generate
    from app.routers.wp_render_strategies._i3_dcf_engine import router as i3_dcf_engine
    from app.routers.wp_render_strategies._i4_import_export import router as i4_import_export
    from app.routers.wp_render_strategies._i4_ai_generate import router as i4_ai_generate
    from app.routers.wp_render_strategies._i4_peer_policies import router as i4_peer_policies
    from app.routers.wp_render_strategies._i5_import_export import router as i5_import_export
    from app.routers.wp_render_strategies._i5_ai_generate import router as i5_ai_generate
    from app.routers.wp_render_strategies._i6_import_export import router as i6_import_export
    from app.routers.wp_render_strategies._i6_ai_generate import router as i6_ai_generate
    from app.routers.wp_render_strategies._h2_import_export import router as h2_import_export
    from app.routers.wp_render_strategies._h2_ai_generate import router as h2_ai_generate
    from app.routers.wp_render_strategies._h2_interest_cap_engine import router as h2_interest_cap
    from app.routers.wp_render_strategies._h3_import_export import router as h3_import_export
    from app.routers.wp_render_strategies._h3_ai_generate import router as h3_ai_generate
    from app.routers.wp_render_strategies._h3_transfer_engine import router as h3_transfer_engine
    from app.routers.wp_render_strategies._h3_property_ocr import router as h3_property_ocr
    from app.routers.wp_render_strategies._h3_contract_ocr import router as h3_contract_ocr
    from app.routers.wp_render_strategies._h4_import_export import router as h4_import_export
    from app.routers.h5_oil_gas_assets import router as h5_oil_gas_assets
    from app.routers.h7_biological_assets import router as h7_biological_assets
    from app.routers.wp_render_strategies._h6_import_export import router as h6_import_export
    from app.routers.wp_render_strategies._h8_import_export import router as h8_import_export
    from app.routers.wp_render_strategies._i1_import_export import router as i1_import_export
    from app.routers.wp_render_strategies._g5_long_term_receivable_import_export import router as g5_import_export
    from app.routers.wp_render_strategies._g5_long_term_receivable_ai import router as g5_ai_generate
    from app.routers.l1_short_term_loans import router as l1_import_export
    from app.routers.wp_render_strategies._c24_import_export import router as c24_import_export
    from app.routers.l2_interest_payable import router as l2_interest_payable
    from app.routers.l3_long_term_loans import router as l3_long_term_loans
    from app.routers.l4_bonds_payable import router as l4_bonds_payable
    from app.routers.l5_long_term_payables import router as l5_long_term_payables
    from app.routers.l6_special_payables import router as l6_special_payables
    from app.routers.l7_other_noncurrent_liabilities import router as l7_other_noncurrent_liabilities
    from app.routers.l8_financial_expenses import router as l8_financial_expenses
    from app.routers.m1_dividends_payable import router as m1_dividends_payable
    from app.routers.m2_paid_in_capital import router as m2_paid_in_capital
    from app.routers.m3_treasury_stock import router as m3_treasury_stock
    from app.routers.m4_capital_reserve import router as m4_capital_reserve
    from app.routers.m5_surplus_reserve import router as m5_surplus_reserve
    from app.routers.m6_retained_earnings import router as m6_retained_earnings
    from app.routers.m7_special_reserve import router as m7_special_reserve
    from app.routers.m8_general_risk_reserve import router as m8_general_risk_reserve
    from app.routers.m9_other_comprehensive_income import router as m9_other_comprehensive_income
    from app.routers.m10_other_equity_instruments import router as m10_other_equity_instruments
    from app.routers.n1_deferred_tax_assets import router as n1_deferred_tax_assets
    from app.routers.n2_taxes_payable import router as n2_taxes_payable
    from app.routers.n3_deferred_tax_liabilities import router as n3_deferred_tax_liabilities
    from app.routers.n4_taxes_and_surcharges import router as n4_taxes_and_surcharges
    from app.routers.n5_income_tax_expense import router as n5_income_tax_expense
    from app.routers.s_estimate_calculation import router as s_estimate_calculation
    from app.routers.s_transaction_calculation import router as s_transaction_calculation
    from app.routers.s34_checklist_router import router as s34_checklist
    from app.routers.wp_render_strategies._k1_import_export import router as k1_import_export
    from app.routers.wp_render_strategies._k1_ai_generate import router as k1_ai_generate
    from app.routers.wp_render_strategies._k2_import_export import router as k2_import_export
    from app.routers.wp_render_strategies._k2_ai_generate import router as k2_ai_generate
    from app.routers.wp_render_strategies._k3_import_export import router as k3_import_export
    from app.routers.wp_render_strategies._k3_ai_generate import router as k3_ai_generate
    from app.routers.wp_render_strategies._k4_import_export import router as k4_import_export
    from app.routers.wp_render_strategies._k4_ai_generate import router as k4_ai_generate
    from app.routers.wp_render_strategies._k5_import_export import router as k5_import_export
    from app.routers.wp_render_strategies._k5_ai_generate import router as k5_ai_generate
    from app.routers.wp_render_strategies._k6_import_export import router as k6_import_export
    from app.routers.wp_render_strategies._k6_ai_generate import router as k6_ai_generate
    from app.routers.wp_render_strategies._k7_import_export import router as k7_import_export
    from app.routers.wp_render_strategies._k7_ai_generate import router as k7_ai_generate
    from app.routers.wp_render_strategies._k8_import_export import router as k8_import_export
    from app.routers.wp_render_strategies._k8_ai_generate import router as k8_ai_generate
    from app.routers.wp_render_strategies._k9_import_export import router as k9_import_export
    from app.routers.wp_render_strategies._k9_ai_generate import router as k9_ai_generate
    from app.routers.wp_render_strategies._k10_import_export import router as k10_import_export
    from app.routers.wp_render_strategies._k10_ai_generate import router as k10_ai_generate
    from app.routers.wp_render_strategies._k11_import_export import router as k11_import_export
    from app.routers.wp_render_strategies._k11_ai_generate import router as k11_ai_generate
    from app.routers.wp_render_strategies._k12_import_export import router as k12_import_export
    from app.routers.wp_render_strategies._k12_ai_generate import router as k12_ai_generate
    from app.routers.wp_render_strategies._k13_ai_generate import router as k13_ai_generate
    from app.routers.wp_render_strategies._k13_import_export import router as k13_import_export
    from app.routers.h9_lease_liabilities import router as h9_import_export
    from app.routers.wp_render_strategies._j1_import_export import router as j1_import_export
    from app.routers.wp_render_strategies._j1_ai_generate import router as j1_ai_generate
    from app.routers.wp_render_strategies._j2_import_export import router as j2_import_export
    from app.routers.wp_render_strategies._j2_ai_generate import router as j2_ai_generate
    from app.routers.wp_render_strategies._j3_import_export import router as j3_import_export
    from app.routers.wp_render_strategies._j3_ai_generate import router as j3_ai_generate
    from app.routers.issue_hints import router as issue_hints
    from app.routers.workpaper_summaries import router as workpaper_summaries
    from app.routers.wp_render_registry import router as wp_render_registry
    from app.routers.wp_onlyoffice_router import router as wp_onlyoffice
    from app.routers.wp_onlyoffice_router import public_router as wp_onlyoffice_public
    from app.routers.wp_sync_router import router as wp_sync
    from app.routers.wp_sync_router import public_router as wp_sync_public
    from app.routers.d2_sync_router import router as d2_sync
    from app.routers.cutoff_sampling import router as cutoff_sampling
    from app.routers.voucher_sampling import router as voucher_sampling
    from app.routers.voucher_sampling_batch import router as voucher_sampling_batch
    # 项目抽凭台账、导出、电子凭证附件（spec voucher-sampling-ledger-evidence）
    from app.routers.voucher_sampling_ledger import router as voucher_sampling_ledger
    # 抽凭的审计阶段上下文（年审口径弹窗，凭证身份 spec 任务 15）
    from app.routers.sampling_phase import router as sampling_phase
    from app.routers.formula_scope_query import router as formula_scope_query
    from app.routers.wp_bulk_router import router as wp_bulk_tab
    from app.routers.b60_chapters import router as b60_chapters
    from app.routers.b60_data_pull import router as b60_data_pull
    # B60-1 工时表 Excel 导出导入（spec b60-hour-budget-excel-roundtrip）
    from app.routers.b60_hour_budget_io import router as b60_hour_budget_io

    groups = {
        # ── 6 大聚合组（design §7.1）──
        "模板管理": [wp_template, wp_template_metadata, wp_template_files, wp_template_xlsx, wp_template_docx, wp_template_download, wp_template_version, wp_template_list, wp_template_override],
        "生命周期": [working_paper, wp_editor, wp_batch_domain, wp_relation_domain, workpaper_batch_status, wp_batch_ops, wp_progress, wp_prerequisite_status, wp_procedure_status, wp_procedure_categories, wp_capability_snapshot],
        "复核": [wp_review_domain, wp_review, wp_review_status, wp_cell_annotations, review_records_global, wp_eqcr_evaluation, review_workflow_router, signing_router, my_signing_router],
        "渲染": [wp_render_config, wp_account_host, row_name_alignment_router, wp_classification, wp_html_save, wp_client_booked_adjustments, wp_program_row_access, wp_xlsx_export, wp_index_resolve, wp_workpaper_index_resolve, wp_trace, wp_disclosure_sync, wp_disclosure_sync_html, wp_onlyoffice, d2_sync, custom_workpaper_cells],
        "数据": [formula, wp_mapping, wp_data_rules, wp_prefill_context, wp_prefill_preview, wp_user_formulas, wp_user_formulas_v2, wp_formula, bad_debt_rows, wp_cross_check, wp_dependencies, sampling, sampling_enhanced, cutoff_sampling, voucher_sampling, voucher_sampling_batch, voucher_sampling_ledger, sampling_phase, aging_analysis, data_fetch_custom, cf_verification, wp_procedure_tables, wp_field_overrides, wp_report_analysis, wp_misstatement, checklist_responses, completion_phase, a17_summary, a18_regulatory, a21_review, wp_export_word, b5_version, analytical_review_save, d1_disclosure_export, d1_import_export, d2_import_export, d2_vc_import_export, d3_import_export, d4_import_export, d5_import_export, d6_import_export, d7_import_export, e1_import_export, f1_import_export, f2_import_export, f2_val_import_export, f2_spe_import_export, f2_st_import_export, f3_import_export, f4_import_export, f5_import_export, f0_import_export, g0_import_export, h0_import_export, g1_import_export, g2_import_export, g3_import_export, g4_main_import_export, g4_sppi_import_export, g4_ecl_import_export, g5_import_export, g6_main_import_export, g6_sppi_import_export, g6_ecl_import_export, g7_main_import_export, g7_method_import_export, g7_sub_import_export, g8_import_export, g8_validate, g9_import_export, g9_validate, g10_import_export, g10_validate, g11_import_export, g11_validate, g12_import_export, g13_import_export, g14_import_export, h10_import_export, h10_validate, l1_import_export, c24_import_export, l2_interest_payable, l3_long_term_loans, l4_bonds_payable, l5_long_term_payables, l6_special_payables, l7_other_noncurrent_liabilities, l8_financial_expenses, m1_dividends_payable, m2_paid_in_capital, m3_treasury_stock, m4_capital_reserve, m5_surplus_reserve, m6_retained_earnings, m7_special_reserve, m8_general_risk_reserve, m9_other_comprehensive_income, m10_other_equity_instruments, n1_deferred_tax_assets, n2_taxes_payable, n3_deferred_tax_liabilities, n4_taxes_and_surcharges, n5_income_tax_expense, s_estimate_calculation, s_transaction_calculation, s34_checklist, k0_import_export, l0_import_export, h1_import_export, h2_import_export, h3_import_export, h4_import_export, h5_oil_gas_assets, h7_biological_assets, h6_import_export, h8_import_export, h9_import_export, i1_import_export, i2_import_export, i3_import_export, i4_import_export, i4_peer_policies, i5_import_export, i6_import_export, k1_import_export, k2_import_export, k3_import_export, k4_import_export, k5_import_export, k6_import_export, k7_import_export, k8_import_export, k9_import_export, k10_import_export, k11_import_export, k12_import_export, k13_import_export, j1_import_export, j2_import_export, j3_import_export, formula_scope_query, b60_chapters, b60_data_pull, b60_hour_budget_io],
        "批量导入导出": [wp_bulk_tab],
        "搜索": [wp_search, wp_version_search, global_search, wp_health_dashboard],
        # ── 辅助组 ──
        "程序管理": [wp_procedures, wp_procedure_trim, wp_step_mapping, wp_evidence],
        "AI与辅助": [wp_ai, wp_ai_confirm, wp_chat, wp_explanation, confirmation_alt_doc_ocr, b14_ai_generate, a171_ai_generate, a177_ai_generate, a176_docx_sync, d1_ai_generate, d2_ai_generate, d2_derecognition, d3_ai_generate, d4_ai_generate, d4_contract_ocr, d5_ai_generate, d6_ai_generate, d7_ai_generate, e1_statement_ocr, e1_cutoff_ocr, e1_large_check_ocr, e1_account_list_ocr, e1_commit_ocr, e1_credit_ocr, f1_ai_generate, f2_ai_generate, f2_contract_ocr, f2_val_ai_generate, f2_val_contract_ocr, f2_spe_ai_generate, f2_spe_contract_ocr, f2_st_ai_generate, f2_st_plan_sync, f2_st_summary_sync, f2_st_contract_ocr, f3_ai_generate, f3_contract_ocr, f4_ai_generate, f4_contract_ocr, f5_ai_generate, f5_contract_ocr, g0_ai_generate, h0_ai_generate, k0_ai_generate, l0_ai_generate, g1_ai_generate, g1_contract_ocr, g2_ai_generate, g3_ai_generate, g4_main_ai_generate, g4_sppi_ai_generate, g4_ecl_ai_generate, g5_ai_generate, g6_main_ai_generate, g6_sppi_ai_generate, g6_ecl_ai_generate, g7_main_ai_generate, g7_method_ai_generate, g7_sub_ai_generate, g8_ai_generate, g8_contract_ocr, g9_ai_generate, g9_contract_ocr, g10_ai_generate, g10_contract_ocr, g11_ai_generate, g11_contract_ocr, g12_ai_generate, g13_ai_generate, g14_ai_generate, h10_ai_generate, h1_ai_generate, h1_depreciation, h1_property_ocr, h1_stocktake_summary_ocr, h1_stocktake_plan_export, h2_ai_generate, h2_interest_cap, h3_ai_generate, h3_transfer_engine, h3_property_ocr, h3_contract_ocr, i1_ai_generate, i1_amortization, i2_ai_generate, i2_capitalization, i3_ai_generate, i3_dcf_engine, i4_ai_generate, i5_ai_generate, i6_ai_generate, k1_ai_generate, k2_ai_generate, k3_ai_generate, k4_ai_generate, k5_ai_generate, k6_ai_generate, k7_ai_generate, k8_ai_generate, k9_ai_generate, k10_ai_generate, k11_ai_generate, k12_ai_generate, k13_ai_generate, j1_ai_generate, j2_ai_generate, j3_ai_generate],
        "其他": [qc, wp_storage, wp_download, wp_export_import, wp_template_copy, workpaper_summary, process_record, review_conversations, annotations, background_jobs, excel_html, wp_structure, wp_manuals, wp_fine_rules, audit_check, wp_offline, wp_audit_flow_graph, wp_sheet_lock, standard_conversion, attachment_lineage, wp_functional_actions, issue_hints, workpaper_summaries, wp_render_registry, custom_template_ingestion, custom_template_publications],
        "科目工作包": [account_packages],
    }

    # 专属组件 /{wp_id}/... 子路由统一接入 Wp_Bound_Gate（Task 9 DEDICATED-SUB-ROUTE / 组件 C10）：
    # 对「专属科目组件」router（其路由全部 wp_id 绑定）附加 router-level ``dedicated_wp_gate`` 依赖，
    # 一处机制覆盖数百 per-component 子路由（额外的服务端可见性隔离，defense in depth；不移除原生授权）。
    from fastapi import Depends as _Depends

    from app.routers._wp_gate import dedicated_wp_gate
    from app.security.dedicated_component_routers import (
        router_has_dedicated_module,
        router_has_wp_id_route,
    )

    # Task 16 CROSS-CUTTING-WP-GATE：把 router-level ``dedicated_wp_gate`` 从「专属科目组件」扩展到
    # 全部含 ``{wp_id}``/``{wp_index_id}`` 路径参数的横切 router（wp_ai/wp_editor/wp_review/
    # wp_structure/working_paper/version/download/... 等）。该依赖对无 wp_id 路径段的路由是安全
    # no-op，故对混合 router 只影响其 wp_id 绑定子路由。一处机制统一覆盖，避免逐路由手工接线。
    def _self_gated(r) -> bool:
        """路由自己已声明 ``dedicated_wp_gate``（如 wp_program_row_access）⇒ 不重复挂（否则判两次、拒绝记两条）。"""
        return any(getattr(d, "dependency", None) is dedicated_wp_gate for d in (r.dependencies or []))

    for tag, routers in groups.items():
        for r in routers:
            if (router_has_dedicated_module(r) or router_has_wp_id_route(r)) and not _self_gated(r):
                app.include_router(r, tags=[tag], dependencies=[_Depends(dedicated_wp_gate)])
            else:
                app.include_router(r, tags=[tag])

    # 🔴 OnlyOffice 公共/机对机端点（health + wopi/contents + onlyoffice-callback）显式脱离
    # 上面的自动加 gate 循环：这些端点或无鉴权（health），或由 DocServer 用自带签名 token 自校验
    # （wopi/contents 的 ?token= editor_read JWT、callback 的 OnlyOffice JWT），DocServer 不发用户
    # Bearer。若经 dedicated_wp_gate 的 get_current_user 会恒 401 → 文档下载/保存失败（-4）。
    # 虽含 {wp_id} 路由（router_has_wp_id_route=True），也必须无 gate 注册。端点自身 JWT 校验完整。
    app.include_router(wp_onlyoffice_public, tags=["渲染"])

    # 🔴 spec workpaper-html-onlyoffice-bidirectional-writeback-closure · Task 28
    #
    # 显式 scope sync router 同样**必须**脱离上面的自动加 gate 循环，理由与
    # `wp_onlyoffice_public` 不同、更硬：
    #
    # AC 10.6 规定的 guard 顺序是「认证 → 显式 route scope → **只查 scope index** →
    # visibility → action」。`dedicated_wp_gate` 是 router-level 依赖，会在 handler
    # **之前**跑完 visibility —— 那就把 scope index 与 visibility 的先后调换了，
    # 而这条顺序是不可交换的（`SyncEndpointGuard` 的阶段链与它的 AST/时序判据都锁着它）。
    # 本 router 内部通过 `WpGateVisibilityProbe` 调用**同一个** `enforce_wp_gate`，
    # 因此可见性判据一份不少，只是被放在协议要求的位置上。
    app.include_router(wp_sync, tags=["渲染"])
    # DocServer 回调：不发用户 Bearer，自带 room/generation/doc_key 服务凭证。
    app.include_router(wp_sync_public, tags=["渲染"])
