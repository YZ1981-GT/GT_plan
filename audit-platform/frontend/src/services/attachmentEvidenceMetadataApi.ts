import http from '@/utils/http'
import { attachments as P_att } from '@/services/apiPaths/system'

/** 附件证据属性与完整状态（后端 ``attachment_evidence_metadata.projection``）。 */
export interface AttachmentEvidenceMetadataItem {
  id: string
  current_version_id: string | null
  file_name: string
  source_type: string | null
  provider: string | null
  obtained_date: string | null
  is_key_evidence: boolean
  metadata_status: 'complete' | 'incomplete' | string
  metadata_missing: string[]
}

export interface AttachmentEvidenceMetadataInput {
  source_type: string | null
  provider: string | null
  obtained_date: string | null
  is_key_evidence: boolean
}

const FIELD_LABELS: Record<string, string> = {
  source_type: '来源',
  obtained_at: '取得日期',
  provider: '提供方',
}

/** 缺失字段名 ⇒ 中文（「来源、取得日期」）。 */
export function missingFieldLabels(fields: string[]): string {
  return fields.map((name) => FIELD_LABELS[name] || name).join('、')
}

export async function listAttachmentEvidenceMetadata(projectId: string): Promise<{
  source_type_options: string[]
  items: AttachmentEvidenceMetadataItem[]
}> {
  const { data } = await http.get(P_att.evidenceMetadataList(projectId))
  return {
    source_type_options: Array.isArray(data?.source_type_options) ? data.source_type_options : [],
    items: Array.isArray(data?.items) ? data.items : [],
  }
}

/** 调用方自管失败提示（422 文案为中文）⇒ 静默，免得全局拦截器先弹一次。 */
export async function updateAttachmentEvidenceMetadata(
  attachmentId: string,
  body: AttachmentEvidenceMetadataInput,
): Promise<AttachmentEvidenceMetadataItem> {
  const { data } = await http.patch(P_att.evidenceMetadata(attachmentId), body, { _silent: true } as any)
  return data
}
