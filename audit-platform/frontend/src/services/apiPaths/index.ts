/**
 * API 路径集中管理 — 按业务域拆分后的统一入口
 *
 * 所有子模块按域分组，此文件统一 re-export 并组装 API 聚合对象。
 */

export { projects, projectMgmt, projectConfig, projectIssues } from './project'

export {
  trialBalance, adjustments, materiality, misstatements,
  sampling, aging, ledger, accountChart, accountMapping,
  reportLineMapping, columnMappings, dataLifecycle, importIntelligence,
  ledgerImportValidationRules, tAccounts, formula, formulaAuditLog, dataValidation, fineChecks, auditChecks,
} from './accounting'

export {
  reports, reportConfig, reportMapping, noteTemplates, noteCustomTemplate, consolNoteSections, consolNoteFormulas,
  cfsWorksheet, disclosureNotes, auditReport, exportTask, reportFormatTemplates,
  reportReview, noteLocks, noteGroupTemplate, noteCustomSections,
  consolidation, consolWorksheetData,
} from './report'

export {
  workpapers, wpReviews, wpMapping, wpAI, wpFineRules, wpManuals,
  wpDependencies, workpaperSummary, templates, procedures, procedureRowTasks, reviews,
  templateLibrary, templateLibraryMgmt, customTemplates, sharedConfig,
  excelHtml, jobs, workpaperLeads,
} from './workpaper'

export {
  staff, workHours, workHourEntries, notifications, pbc, confirmations,
  annotations, reviewConversations, forum, events, presence,
  sync, independenceDeclarations, my,
} from './collaboration'

// 公式管理域（spec formula-management-runtime-closure Task 14）
export {
  wpFormula, wpUserFormula, projectFormula, formulaScope,
  formulaPresets, reportConfigFormula, draftRefresh, noteFormula, formulaPush, formulaApi,
  formulaHealth, formulaDebug, formulaPushVerify, formulaTimeline, formulaPanels, formulaHub,
  formulaCustomFunctions, formulaDiffSelfcheck, formulaSnippets,
} from './formula'

// 公式全局设置 / 本项目适配 / 公式模板（spec formula-global-settings-sync）
export {
  formulaSettings, projectFormulaSettings, formulaTemplates, projectFormulaTemplates,
} from './formulaSettings'

export {
  auth, users, system, recycleBin, knowledge, knowledgeLibrary,
  dashboard, auditLogs, ai, aiModels, aiProject, admin,
  aiPlugins, gtCoding, regulatory, processRecord, attachments,
  partner, qcDashboard, qcRules, qcInspections, qcCases,
  qcAnnualReports, qcAuditLogCompliance, qcArchiveReadiness,
  governance, eqcr, signatures, rotation, archive, subsequentEvents,
  goingConcern, riskAssessments, auditPrograms, findings, managementLetter,
  linkage, linkageBus, conflictGuard, chainWorkflow, dataLock,
  addressRegistry, acnr, customQuery, queryBuilder, systemDicts, adminLogs,
  officePreview,
  departments, sysRoles, sysUserRoles, userProjectRoleTree,
} from './system'

// ─── 聚合导出（便于 import { API } from '@/services/apiPaths'） ─────────────

import {
  projects, projectMgmt, projectConfig, projectIssues,
} from './project'
import {
  trialBalance, adjustments, materiality, misstatements,
  sampling, aging, ledger, accountChart, accountMapping,
  reportLineMapping, columnMappings, dataLifecycle, importIntelligence,
  ledgerImportValidationRules, tAccounts, formula, formulaAuditLog, dataValidation, fineChecks, auditChecks,
} from './accounting'
import {
  reports, reportConfig, reportMapping, noteTemplates, noteCustomTemplate, consolNoteSections, consolNoteFormulas,
  cfsWorksheet, disclosureNotes, auditReport, exportTask, reportFormatTemplates,
  reportReview, noteLocks, noteGroupTemplate, noteCustomSections,
  consolidation, consolWorksheetData,
} from './report'
import {
  workpapers, wpReviews, wpMapping, wpAI, wpFineRules, wpManuals,
  wpDependencies, workpaperSummary, templates, procedures, reviews,
  templateLibrary, templateLibraryMgmt, customTemplates, sharedConfig,
  excelHtml, jobs, workpaperLeads,
} from './workpaper'
import {
  staff, workHours, workHourEntries, notifications, pbc, confirmations,
  annotations, reviewConversations, forum, events, presence,
  sync, independenceDeclarations, my,
} from './collaboration'
import {
  formulaSettings, projectFormulaSettings, formulaTemplates, projectFormulaTemplates,
} from './formulaSettings'
import {
  auth, users, system, recycleBin, knowledge, knowledgeLibrary,
  dashboard, auditLogs, ai, aiModels, aiProject, admin,
  aiPlugins, gtCoding, regulatory, processRecord, attachments,
  partner, qcDashboard, qcRules, qcInspections, qcCases,
  qcAnnualReports, qcAuditLogCompliance, qcArchiveReadiness,
  governance, eqcr, signatures, rotation, archive, subsequentEvents,
  goingConcern, riskAssessments, auditPrograms, findings, managementLetter,
  linkage, linkageBus, conflictGuard, chainWorkflow, dataLock,
  addressRegistry, acnr, customQuery, queryBuilder, systemDicts, adminLogs,
  officePreview,
  departments, sysRoles, sysUserRoles, userProjectRoleTree,
} from './system'

export const API = {
  projects, trialBalance, adjustments, materiality, misstatements,
  reports, reportConfig, reportMapping, noteTemplates, noteCustomTemplate, consolNoteSections, consolNoteFormulas,
  cfsWorksheet, disclosureNotes, auditReport, exportTask,
  workpaperSummary, events, consolidation, consolWorksheetData,
  workpapers, wpReviews, wpMapping, wpAI, wpFineRules, wpManuals,
  wpDependencies, templates, formula, formulaAuditLog, sampling, staff, users, auth,
  notifications, system, recycleBin, knowledge, knowledgeLibrary, dashboard, annotations,
  procedures, reviews, sync, auditLogs, projectMgmt, archive,
  subsequentEvents, pbc, confirmations, goingConcern, riskAssessments,
  auditPrograms, findings, managementLetter, reviewConversations,
  forum, reportReview, ai, aiModels, aiProject, processRecord,
  attachments, ledger, tAccounts, sharedConfig, customTemplates,
  templateLibrary, reportFormatTemplates, excelHtml, importIntelligence,
  addressRegistry, workHours, workHourEntries, aging, regulatory, aiPlugins, gtCoding,
  dataValidation, fineChecks, auditChecks, projectIssues, ledgerImportValidationRules,
  accountChart, accountMapping, reportLineMapping, columnMappings, dataLifecycle, independenceDeclarations,
  admin, my, partner, qcDashboard, qcRules, qcInspections, qcCases,
  qcAnnualReports, qcAuditLogCompliance, qcArchiveReadiness,
  jobs, governance, eqcr, signatures, rotation,
  presence, linkage, linkageBus, conflictGuard, chainWorkflow, projectConfig,
  noteLocks, dataLock, noteGroupTemplate, noteCustomSections,
  templateLibraryMgmt,
  customQuery, queryBuilder, systemDicts, adminLogs,
  officePreview, acnr, workpaperLeads,
  departments, sysRoles, sysUserRoles, userProjectRoleTree,
  formulaSettings, projectFormulaSettings, formulaTemplates, projectFormulaTemplates,
} as const

export default API
