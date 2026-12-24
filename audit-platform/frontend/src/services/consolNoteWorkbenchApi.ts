/**
 * 合并附注明细映射工作台 API（spec consol-note-mapping-workbench）。
 * 后端：routers/consol_note_mapping_workbench.py、routers/consol_note_workbench_templates.py
 */
import { api } from '@/services/apiProxy'
import http, { downloadFile } from '@/utils/http'

export type MappingAction = 'map' | 'map_merge' | 'ignore' | 'float'

export interface WbTemplateRow {
  target_row_id: string
  canonical_name: string
  row_type: string
  aliases: string[]
  group: string
  group_label: string
  group_occurrence: number
}

export interface WbTarget {
  consol_section_id: string
  title: string
  seq: number
  consol_parent?: string
  consol_parent_key?: string
  heading_path?: string[]
  /** 章节映射文件的匹配类型（continuation 等），工作台预设用 */
  match_type?: string
  standalone_note_section: string
  standalone_section_title: string
  standalone_table_name: string
  headers: string[]
  template_version_id: string | null
  template_rows: WbTemplateRow[]
  /** 三档档位（固定/浮动/混合，spec consol-note-agg-rules-three-tiers R1.2）；判定失败缺省 fixed */
  agg_kind?: 'fixed' | 'floating' | 'mixed'
  /** 档位降级标记（复盘④）：来源侧有行但本章节匹配 0 行 / 判定异常 ⇒ 档位可能不准 */
  agg_kind_degraded?: boolean
  /** 归并列两档建议（后端 suggest_merge_columns 现算，复盘①单一来源）；缺省按无候选处理 */
  suggested_merge_columns?: { unit: { header: string; index: number } | null
    type: { header: string; index: number } | null } | null
}

export interface WbSourceRow {
  label: string
  row_type: string
  group: string
  group_label: string
  group_occurrence: number
  occurrence: number
  amount: number | null
  pushed_row_id?: string
}

export interface WbSourceTable {
  table_key: string
  ordinal: number
  name: string
  index: number
  headers: string[]
  column_paths?: string[][]
  heading_path?: string[]
  /** 树形显示用的标题层级（无编号附表挂在前一个编号标题下）；缺省回退 heading_path */
  display_path?: string[]
  rows: WbSourceRow[]
}

/** 左栏来源条目：表前标题行（多表章节，R1.2 各级标题层级）与表混合的有序序列。 */
export type WbSourceItem =
  | { _kind: 'heading'; title: string; level: number }
  | ({ _kind: 'table' } & WbSourceTable)

export interface WbEntity {
  node_key: string
  project_id: string
  company_name: string
  template_variant: string
  status: 'found' | 'missing' | 'not_applicable' | 'stale' | 'unreadable'
  reason: string | null
  sections: Array<{
    note_section: string; section_title: string; tables: WbSourceTable[]
    /** 标题行 + 表的有序序列（老载荷可能没有，回退 tables） */
    items?: WbSourceItem[]
  }>
}

export interface WbTableMapping {
  entity_node_key: string
  consol_section_id: string
  source_table_key: string
  source_table_ordinal: number
  source_table_name?: string
  source_note_section?: string
  reason?: string
  candidate_target_ids?: string[]
  match_type: string
  confidence: number
  auto: boolean
}

export interface WbRowMapping {
  entity_node_key: string
  consol_section_id: string
  source_table_key: string
  source_table_ordinal: number
  source_label: string
  source_group: string
  source_group_occurrence: number
  source_occurrence: number
  row_type: string
  target_row_id: string | null
  mapping_action: MappingAction | null
  match_type: string
  confidence: number
  auto: boolean
  ignore_reason?: string
}

export interface WbStats {
  entity_count: number
  usable_entity_count: number
  target_count: number
  table_pairs: number
  table_mapped: number
  table_confirmed: number
  table_needs_review: number
  table_unmatched?: number
  row_total: number
  row_done: number
  row_pending: number
  row_needs_review: number
}

/** 三档汇总选项（表粒度，spec consol-note-agg-rules-three-tiers design §2）。缺省 = 现状行为。 */
export interface WbAggOption {
  scope?: { kind: 'direct' | 'all' | 'picked'; node_keys?: string[] }
  /** 浮动行归并方式：平汇（默认，金额照抄逐行铺开）或按列归并（求和态） */
  floating_mode?: 'flatten' | 'by_column'
  /** floating_mode=by_column 时的归并列（header 列文本 + index 列序号） */
  merge_column?: { header: string; index: number } | null
  /** true = 启发式自动识别选中，用户改选后 false */
  merge_column_auto?: boolean
}

export interface WbDraftPayload {
  table_mappings: WbTableMapping[]
  row_mappings: WbRowMapping[]
  /** 表粒度汇总选项（consol_section_id → 选项）；草稿与 confirm 都带，缺省不带 = 现状 */
  agg_options?: Record<string, WbAggOption>
}

export interface WorkbenchData {
  consol_parent: string
  template_type: string
  node_key: string | null
  targets: WbTarget[]
  entities: WbEntity[]
  table_mappings: WbTableMapping[]
  row_mappings: WbRowMapping[]
  confirmed_agg_options?: Record<string, WbAggOption>
  agg_option_conflicts?: Record<string, string[]>
  scope_valid?: boolean
  draft: { payload: WbDraftPayload; version: number; updated_at: string | null } | null
  stats: WbStats
}

export interface WbScope {
  year: number
  consol_parent: string
  node_key?: string | null
}

export interface WbImportResult {
  table_mappings: WbTableMapping[]
  row_mappings: WbRowMapping[]
  invalid: Array<{ sheet: string; row: number; reason: string }>
  warnings: Array<{ entity_node_key: string; consol_section_id: string; reason: string }>
  diff: Record<'tables' | 'rows', { added: number; changed: number; removed: number }>
  draft_version: number | null
  preview_revision: string
}

/** 按来源生成目标行 —— 结构组（任务 13 / R1.6）。 */
export interface WbGenGroup {
  hash: string
  entity_count: number
  is_default: boolean
  companies: string[]
  rows: Array<{ label: string; row_type: string }>
}

export interface WbGenPreview {
  status: 'ok' | 'skipped' | 'already_bound'
  reason?: string
  consol_section_id?: string
  /** skeleton = 合并模板有骨架（档①）；by_source = 按来源生成（档②） */
  mode?: string
  group_count?: number
  groups?: WbGenGroup[]
  default_group_hash?: string
  suggested_rows?: Array<{ canonical_name: string; aliases: string[]; row_type: string; category: string;
    frequency: number; entity_total: number }>
  entity_count?: number
  entity_sources?: Array<{ node_key: string; company_name: string; status: string; reason?: string }>
  template_version_id?: string
}

export interface WbGenApplied {
  status: 'generated'
  consol_section_id: string
  mode: string
  template_action: 'created' | 'versioned'
  template_version_id: string
  row_count: number
  structure_hash: string
  entity_count: number
  group_count: number
}

export interface WbMappingTemplate {
  id: string
  name: string
  description: string | null
  template_type: string
  consol_parent: string
  share_scope: 'personal' | 'team'
  share_scope_label: string
  owner_project_id: string | null
  version: number
  table_mapping_count: number
  row_mapping_count: number
  can_manage: boolean
  updated_at: string | null
}

const base = (projectId: string) => `/api/projects/${projectId}/consol-note-workbench`

function scopeParams(scope: WbScope): Record<string, string | number> {
  return {
    year: scope.year,
    ...(scope.consol_parent ? { consol_parent: scope.consol_parent } : {}),
    ...(scope.node_key ? { node_key: scope.node_key } : {}),
  }
}

/** 科目可直接给，也可只给一张合并表的 ``sectionId``（后端按章节映射换算科目，载荷里回带 ``consol_parent``）。 */
export function loadWorkbench(projectId: string, scope: WbScope, templateId?: string | null,
  sectionId?: string | null): Promise<WorkbenchData> {
  return api.get(base(projectId), { params: {
    ...scopeParams(scope),
    ...(templateId ? { template_id: templateId } : {}),
    ...(!scope.consol_parent && sectionId ? { section_id: sectionId } : {}),
  } })
}

export function suggestRowMappings(projectId: string, scope: WbScope, tableMappings: WbTableMapping[],
  templateId?: string | null): Promise<{ row_mappings: WbRowMapping[] }> {
  return api.post(`${base(projectId)}/row-presets`, { ...scope, table_mappings: tableMappings, template_id: templateId || null })
}

/** 未绑定明细模板的合并表：按来源生成目标行 —— 预览（不落库）或采用（建模板并绑定）。 */
export function generateTargetRows(projectId: string, params: { year: number; consol_section_id: string;
  structure_hash?: string | null; apply?: boolean }): Promise<WbGenPreview & Partial<WbGenApplied>> {
  return api.post(`${base(projectId)}/generate-target`, {
    year: params.year, consol_section_id: params.consol_section_id,
    structure_hash: params.structure_hash || null, apply: Boolean(params.apply),
  })
}

export function saveWorkbenchDraft(projectId: string, scope: WbScope, payload: WbDraftPayload,
  expectedVersion: number | null): Promise<{ version: number; updated_at: string }> {
  return api.put(`${base(projectId)}/draft`, { ...scope, payload, expected_version: expectedVersion })
}

/** 三档汇总（spec consol-note-agg-rules-three-tiers 任务 5）：confirm 逐表回报的中文口径摘要条目。 */
export interface WbApplyEntry {
  section_id: string
  title?: string
  status: string
  /** 汇总成功时该表的中文口径摘要（R7.3）：「货币资金：范围 3 家企业，浮动行平汇 12 行」 */
  agg_report?: string
  applied_entity_count?: number
  code?: string
  message?: string
}

/** 确认时跳过的合并表：未绑定明细模板且没有行处理，只保存了表对应。 */
export interface WbSkippedSection {
  section_id: string
  title: string
  reason: string
}

export function confirmWorkbench(projectId: string, scope: WbScope, payload: WbDraftPayload, apply: boolean):
  Promise<{ table_mapping_count: number; sections: string[]; bound_count: number;
    applied?: WbApplyEntry[]; skipped?: WbSkippedSection[] }> {
  return api.post(`${base(projectId)}/confirm`, { ...scope, ...payload, apply })
}

export function exportWorkbench(projectId: string, scope: WbScope, kind: 'blank' | 'prefilled', templateId?: string | null) {
  return downloadFile(`${base(projectId)}/export`, {
    params: { ...scopeParams(scope), kind, ...(templateId ? { template_id: templateId } : {}) },
    fileName: `合并附注明细对应_${scope.consol_parent}_${kind === 'blank' ? '空模板' : '半成品'}.xlsx`,
  })
}

export async function importWorkbench(projectId: string, scope: WbScope, file: File,
  templateId?: string | null): Promise<WbImportResult> {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await http.post(`${base(projectId)}/import`, formData, {
    params: { ...scopeParams(scope), ...(templateId ? { template_id: templateId } : {}) },
  })
  return data
}

export async function listMappingTemplates(params: { template_type?: string; consol_parent?: string }):
  Promise<WbMappingTemplate[]> {
  const res: { items: WbMappingTemplate[] } = await api.get('/api/consol-note-workbench-templates', { params })
  return res.items || []
}

export function saveMappingTemplate(projectId: string, scope: WbScope, body: { name: string; description?: string;
  share_scope: 'personal' | 'team' } & WbDraftPayload): Promise<WbMappingTemplate> {
  return api.post(`/api/projects/${projectId}/consol-note-workbench-templates`, { ...scope, ...body })
}

export function updateMappingTemplate(templateId: string, changes: { name?: string; description?: string;
  share_scope?: 'personal' | 'team' }): Promise<WbMappingTemplate> {
  return api.patch(`/api/consol-note-workbench-templates/${templateId}`, changes)
}

export function deleteMappingTemplate(templateId: string): Promise<{ deleted: boolean }> {
  return api.delete(`/api/consol-note-workbench-templates/${templateId}`)
}
