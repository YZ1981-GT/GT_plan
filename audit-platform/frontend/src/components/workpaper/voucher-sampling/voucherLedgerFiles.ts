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
  status: 'matched' | 'ambiguous' | 'unmatched'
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
}

export const MATCH_STATUS_LABELS: Record<FileRow['status'], string> = {
  matched: '已匹配',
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

/** 选了凭证、且不是同名重复的行才上传。 */
export function uploadableRows(rows: FileRow[]): FileRow[] {
  return rows.filter((r) => r.status !== 'duplicate' && !!r.voucherKey)
}

export function matchSummary(rows: FileRow[]): string {
  const count = (s: FileRow['status']) => rows.filter((r) => r.status === s).length
  const parts = [`已匹配 ${count('matched')}`, `多张候选 ${count('ambiguous')}`, `未匹配 ${count('unmatched')}`]
  if (count('duplicate')) parts.push(`同名文件 ${count('duplicate')}`)
  return `${rows.length} 个文件：${parts.join('，')}；将上传 ${uploadableRows(rows).length} 个`
}
