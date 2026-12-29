/**
/**
 * 抽凭台账：选中的电子凭证文件与凭证的对应关系（spec voucher-sampling-ledger-evidence R4）。
 *
 * 后端先只按文件名匹配（不上传字节）；这里把结果整理成可编辑的行，用户给没对上的文件选凭证，
 * 选好的才上传。同名文件只保留第一个（后端按「同一凭证同名附件」跳过，留着只会白传一次）。
 */

export interface VoucherOption {
  key: string
  label: string
}

export interface MatchItem {
  file_name: string
  status: 'matched' | 'suggested' | 'ambiguous' | 'unmatched'
  voucher_key: string | null
  reason: string
  candidates: VoucherOption[]
}

export interface FileRow {
  file: File
  status: MatchItem['status'] | 'duplicate'
  voucherKey: string
  candidates: VoucherOption[]
  reason: string
  result: string
  attachmentId?: string
  plan?: PlanGroup[]
}

export interface PlanGroup {
  voucher_no: string
  voucher_date: string
  pages: number[]
  confirmed: boolean
  voucherKey: string
}

export interface StageItem extends MatchItem {
  attachment_id?: string | null
  plan?: Array<Omit<PlanGroup, 'voucherKey'> & { confirmed?: boolean }> | null
  mounted?: boolean
}

export const MATCH_STATUS_LABELS: Record<FileRow['status'], string> = {
  matched: '已匹配',
  suggested: '建议挂载',
  ambiguous: '多张候选',
  unmatched: '未匹配',
  duplicate: '同名文件',
}

/** 按顺序把匹配结果贴回文件；同名的第二个起标「同名文件」不上传。 */
export function buildFileRows(files: File[], items: MatchItem[]): FileRow[] {
  const seen = new Set<string>()
  return files.map((file, i) => {
    const item = items[i]
    if (seen.has(file.name)) {
      return { file, status: 'duplicate', voucherKey: '', candidates: [], reason: '与前面的文件同名，不重复上传', result: '' }
    }
    seen.add(file.name)
    return {
      file,
      status: item?.status ?? 'unmatched',
      voucherKey: item?.status === 'matched' ? item.voucher_key ?? '' : '',
      candidates: item?.candidates ?? [],
      reason: item?.reason ?? '',
      result: '',
    }
  })
}

/** 下拉选项：有候选先列候选，其余凭证排在后面（未匹配的文件可以挂到任意一张）。 */
export function optionsFor(row: FileRow, all: VoucherOption[]): VoucherOption[] {
  if (!row.candidates.length) return all
  const keys = new Set(row.candidates.map((c) => c.key))
  return [...row.candidates, ...all.filter((v) => !keys.has(v.key))]
}

/** 选了凭证、且不是同名重复的行才上传。多页拆分要每一组都选了凭证，建议挂载不会自己带上凭证。 */
export function uploadableRows(rows: FileRow[]): FileRow[] {
  return rows.filter((row) => {
    if (row.status === 'duplicate') return false
    if (row.plan && row.plan.length > 1) {
      return !!row.attachmentId && row.plan.every((group) => !!group.voucherKey)
    }
    if (!row.voucherKey) return false
    return !!row.attachmentId || row.file.size > 0
  })
}

/** 暂存识别结果。建议和多候选不填凭证；拆分方案的 confirmed 保持 false，等用户按页选。 */
export function rowsFromStage(items: StageItem[]): FileRow[] {
  return items.map((item) => {
    const status = item.status === 'matched' || item.status === 'suggested' || item.status === 'ambiguous'
      ? item.status
      : 'unmatched'
    const plan = (item.plan ?? []).map((group) => ({
      voucher_no: group.voucher_no,
      voucher_date: group.voucher_date,
      pages: group.pages,
      confirmed: false,
      voucherKey: '',
    }))
    const planText = plan.length > 1
      ? `拆分方案未确认：${plan.map((group) => `第${group.pages.join('、')}页${group.voucher_no ? ` ${group.voucher_no}` : ''}`).join('；')}`
      : ''
    return {
      file: new File([], item.file_name || '电子凭证'),
      status,
      voucherKey: status === 'matched' ? item.voucher_key ?? '' : '',
      candidates: item.candidates ?? [],
      reason: [item.reason, planText].filter(Boolean).join('；'),
      result: '',
      attachmentId: item.attachment_id || undefined,
      plan,
    }
  })
}

export function matchSummary(rows: FileRow[]): string {
  const count = (s: FileRow['status']) => rows.filter((r) => r.status === s).length
  const parts = [`已匹配 ${count('matched')}`, `建议挂载 ${count('suggested')}`, `多张候选 ${count('ambiguous')}`, `未匹配 ${count('unmatched')}`]
  if (count('duplicate')) parts.push(`同名文件 ${count('duplicate')}`)
  return `${rows.length} 个文件：${parts.join('，')}；将上传 ${uploadableRows(rows).length} 个`
}
