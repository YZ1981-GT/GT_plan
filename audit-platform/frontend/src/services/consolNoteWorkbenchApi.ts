/**
 * 合并附注明细映射工作台 API（spec consol-note-mapping-workbench）。
 * 后端：routers/consol_note_mapping_workbench.py、routers/consol_note_workbench_templates.py
 */
import { api } from '@/services/apiProxy'
import http, { downloadFile } from '@/utils/http'

export type MappingAction = 'map' | 'map_merge' | 'ignore'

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
  /** 章节映射文件的匹配类型（continuation 等），工作台预设用 */
  match_type?: string
  standalone_note_section: string
  standalone_section_title: string
  standalone_table_name: string
  headers: string[]
  template_version_id: string | null
  template_rows: WbTemplateRow[]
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

export interface WbDraftPayload {
  table_mappings: WbTableMapping[]
  row_mappings: WbRowMapping[]
}

export interface WorkbenchData {
  consol_parent: string
  template_type: string
  node_key: string | null
  targets: WbTarget[]
  entities: WbEntity[]
  table_mappings: WbTableMapping[]
  row_mappings: WbRowMapping[]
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

export function saveWorkbenchDraft(projectId: string, scope: WbScope, payload: WbDraftPayload,
  expectedVersion: number | null): Promise<{ version: number; updated_at: string }> {
  return api.put(`${base(projectId)}/draft`, { ...scope, payload, expected_version: expectedVersion })
}

export function confirmWorkbench(projectId: string, scope: WbScope, payload: WbDraftPayload, apply: boolean):
  Promise<{ table_mapping_count: number; sections: string[]; bound_count: number;
    applied?: Array<{ section_id: string; status: string; code?: string; message?: string }> }> {
  return api.post(`${base(projectId)}/confirm`, { ...scope, ...payload, apply })
}

export function exportWorkbench(projectId: string, scope: WbScope, kind: 'blank' | 'prefilled') {
  return downloadFile(`${base(projectId)}/export`, {
    params: { ...scopeParams(scope), kind },
    fileName: `合并附注明细对应_${scope.consol_parent}_${kind === 'blank' ? '空模板' : '半成品'}.xlsx`,
  })
}

export async function importWorkbench(projectId: string, scope: WbScope, file: File): Promise<WbImportResult> {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await http.post(`${base(projectId)}/import`, formData, { params: scopeParams(scope) })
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
