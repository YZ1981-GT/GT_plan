/**
 * 「应收集证据」要求行的显示判定（spec attachment-evidence-policy-closure 任务 4，design §2.3 / §5）
 *
 * 级别缺省按必传；是否阻断认后端 blocking（旧响应现算）；同组提供方文案；放行文案；顶部说明；
 * 后端中文原因提取；撤销放行（二次确认 + DELETE）。谁能放行由后端 can_waive_evidence 下发，见抽屉用例。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const state = vi.hoisted(() => ({
  del: vi.fn(),
  confirm: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  handleApiError: vi.fn(),
}))
vi.mock('@/services/apiProxy', () => ({ api: { delete: state.del } }))
vi.mock('@/utils/errorHandler', () => ({ handleApiError: state.handleApiError }))
vi.mock('element-plus', () => ({
  ElMessage: { success: state.success, error: state.error },
  ElMessageBox: { confirm: state.confirm },
}))

import {
  backendErrorMessage,
  isBlockingRequirement,
  isRecommendedPending,
  isRequiredLevel,
  notifyWaiverError,
  providedElsewhereText,
  requirementSummary,
  revokeEvidenceWaiver,
  waiverReasonLength,
  waiverText,
  type EvidenceRequirementBase,
} from '../evidenceRequirementView'

const req = (over: Partial<EvidenceRequirementBase> = {}): EvidenceRequirementBase => ({
  type: 'stocktake', label: '存货盘点记录', satisfied: false, ...over,
})
const waiver = { kind: 'offline', kind_label: '线下留存', reason: '盘点记录原件存放于客户档案室', waived_role: 'partner' }
const forbidden = () => Object.assign(new Error('403'), {
  response: { status: 403, data: { detail: { error_code: 'EVIDENCE_WAIVER_PARTNER_REQUIRED', message: '证据放行只允许项目合伙人、签字合伙人或管理员操作' } } },
})

beforeEach(() => {
  vi.clearAllMocks()
})

describe('级别与阻断判定', () => {
  it('不写级别按必传；只有 recommended 是建议', () => {
    expect(isRequiredLevel({})).toBe(true)
    expect(isRequiredLevel({ level: 'required' })).toBe(true)
    expect(isRequiredLevel({ level: 'recommended' })).toBe(false)
  })

  it('有 blocking 字段就认后端；没有时按「必传、未满足、未放行」现算', () => {
    expect(isBlockingRequirement(req({ level: 'required', blocking: false }))).toBe(false)
    expect(isBlockingRequirement(req({ level: 'recommended', blocking: true }))).toBe(true)
    expect(isBlockingRequirement(req())).toBe(true)
    expect(isBlockingRequirement(req({ satisfied: true }))).toBe(false)
    expect(isBlockingRequirement(req({ waiver }))).toBe(false)
    expect(isBlockingRequirement(req({ level: 'recommended' }))).toBe(false)
  })

  it('建议项未满足且未放行才算「只提示」', () => {
    expect(isRecommendedPending(req({ level: 'recommended' }))).toBe(true)
    expect(isRecommendedPending(req({ level: 'recommended', satisfied: true }))).toBe(false)
    expect(isRecommendedPending(req({ level: 'recommended', waiver }))).toBe(false)
    expect(isRecommendedPending(req({ level: 'required' }))).toBe(false)
  })
})

describe('providedElsewhereText（同组共用证据）', () => {
  it('提供方不含本底稿时写「已在 X 提供」，多张用顿号，超过 3 张写「等 N 张」', () => {
    expect(providedElsewhereText(req({ satisfied: true, provided_by: ['F2-1'] }), 'F2-3')).toBe('已在 F2-1 提供')
    expect(providedElsewhereText(req({ satisfied: true, provided_by: ['F2-1', 'F2-5', 'F2-9'] }), 'F2-3'))
      .toBe('已在 F2-1、F2-5、F2-9 提供')
    expect(providedElsewhereText(req({ satisfied: true, provided_by: ['F2-1', 'F2-10', 'F2-11', 'F2-5', 'F2-9'] }), 'F2-3'))
      .toBe('已在 F2-1、F2-10、F2-11 等 5 张提供')
  })

  it('本底稿自己提供、未满足、没有提供方时都不写', () => {
    expect(providedElsewhereText(req({ satisfied: true, provided_by: ['F2-1', 'F2-3'] }), 'F2-3')).toBe('')
    expect(providedElsewhereText(req({ satisfied: false, provided_by: ['F2-1'] }), 'F2-3')).toBe('')
    expect(providedElsewhereText(req({ satisfied: true, provided_by: [] }), 'F2-3')).toBe('')
    expect(providedElsewhereText(req({ satisfied: true }), 'F2-3')).toBe('')
  })
})

describe('waiverText（放行状态）', () => {
  it('放行方式 · 理由 · 角色 · 时间', () => {
    const at = '2026-12-22T10:30:00+08:00'
    const text = waiverText({ ...waiver, waived_at: at })
    const parts = text.split(' · ')
    expect(parts.slice(0, 3)).toEqual(['线下留存', '盘点记录原件存放于客户档案室', '合伙人'])
    expect(parts).toHaveLength(4)
    expect(parts[3]).toBe(new Date(at).toLocaleString('zh-CN'))
  })

  it('没有中文标签按方式补；签字合伙人 / 管理员有中文名；没有时间就省略', () => {
    expect(waiverText({ kind: 'not_applicable', reason: '本期无存货', waived_role: 'signing_partner' }))
      .toBe('不适用 · 本期无存货 · 签字合伙人')
    expect(waiverText({ kind: 'offline', reason: '原件留存', waived_role: 'admin', waived_at: null }))
      .toBe('线下留存 · 原件留存 · 管理员')
    expect(waiverText(null)).toBe('')
  })
})

describe('requirementSummary（顶部说明）', () => {
  it('必传缺 N 类阻断签字、导出、归档；建议项另起一句只提示', () => {
    const summary = requirementSummary([
      req({ type: 'stocktake', level: 'required', blocking: true }),
      req({ type: 'signed', level: 'required', blocking: true }),
      req({ type: 'confirmation', level: 'required', waiver, blocking: false }),
      req({ type: 'contract', level: 'recommended', blocking: false }),
      req({ type: 'voucher', level: 'recommended', satisfied: true, blocking: false }),
    ])
    expect(summary).toEqual({
      blocking: 2,
      suggested: 1,
      text: '必传证据缺 2 类：签字、导出和归档前必须补齐或由合伙人标记；建议补充 1 类，只提示',
    })
  })

  it('只有建议项未满足：只提示；全部已处理：不提示', () => {
    expect(requirementSummary([req({ level: 'recommended' }), req({ satisfied: true })]).text).toBe('建议补充 1 类，只提示')
    expect(requirementSummary([req({ satisfied: true }), req({ level: 'recommended', waiver })]).text).toBe('')
  })
})

describe('后端原因与失败提示', () => {
  it('detail 为 {error_code, message} / 字符串 / 只有 message 时取中文原因；数组或没有时为空', () => {
    expect(backendErrorMessage(forbidden())).toBe('证据放行只允许项目合伙人、签字合伙人或管理员操作')
    expect(backendErrorMessage({ response: { data: { detail: ' 项目已归档 ' } } })).toBe('项目已归档')
    expect(backendErrorMessage({ response: { data: { message: { error_code: 'X', message: '底稿不存在' } } } })).toBe('底稿不存在')
    expect(backendErrorMessage({ response: { data: { detail: [{ msg: 'field required' }] } } })).toBe('')
    expect(backendErrorMessage(new Error('offline'))).toBe('')
    expect(backendErrorMessage(null)).toBe('')
  })

  it('有原因就显示原因；没有就交给统一错误提示', () => {
    notifyWaiverError(forbidden(), '标记')
    expect(state.error).toHaveBeenCalledWith('标记失败：证据放行只允许项目合伙人、签字合伙人或管理员操作')
    const offline = new Error('offline')
    notifyWaiverError(offline, '标记')
    expect(state.handleApiError).toHaveBeenCalledWith(offline, '标记')
  })

  it('理由字数按去掉首尾空白计', () => {
    expect(waiverReasonLength('  一二三  ')).toBe(3)
    expect(waiverReasonLength('')).toBe(0)
    expect(waiverReasonLength(undefined)).toBe(0)
  })
})

describe('revokeEvidenceWaiver（撤销放行）', () => {
  const target = { type: 'signed', label: '签字件', level: 'required' as const }

  it('确认后 DELETE 放行端点（query 带底稿与证据类型），成功返回 true', async () => {
    state.confirm.mockResolvedValueOnce('confirm')
    state.del.mockResolvedValueOnce({ requirement_key: 'F2', evidence_type: 'signed', revoked: true })
    await expect(revokeEvidenceWaiver('p-1', 'wp-1', target)).resolves.toBe(true)
    expect(state.confirm).toHaveBeenCalledTimes(1)
    expect(state.confirm.mock.calls[0][0]).toContain('撤销后「签字件」恢复原判定')
    expect(state.del).toHaveBeenCalledWith('/api/projects/p-1/evidence-waivers', {
      params: { wp_id: 'wp-1', evidence_type: 'signed' }, _silent: true,
    })
    expect(state.success).toHaveBeenCalledWith('已撤销放行')
  })

  it('放行已不存在（revoked=false）也算成功并如实提示', async () => {
    state.confirm.mockResolvedValueOnce('confirm')
    state.del.mockResolvedValueOnce({ requirement_key: 'F2', evidence_type: 'signed', revoked: false })
    await expect(revokeEvidenceWaiver('p-1', 'wp-1', target)).resolves.toBe(true)
    expect(state.success).toHaveBeenCalledWith('这条放行已不存在，已刷新')
  })

  it('取消确认不发请求；失败显示后端原因并返回 false', async () => {
    state.confirm.mockRejectedValueOnce('cancel')
    await expect(revokeEvidenceWaiver('p-1', 'wp-1', target)).resolves.toBe(false)
    expect(state.del).not.toHaveBeenCalled()

    state.confirm.mockResolvedValueOnce('confirm')
    state.del.mockRejectedValueOnce(forbidden())
    await expect(revokeEvidenceWaiver('p-1', 'wp-1', target)).resolves.toBe(false)
    expect(state.error).toHaveBeenCalledWith('撤销放行失败：证据放行只允许项目合伙人、签字合伙人或管理员操作')
    expect(state.success).not.toHaveBeenCalled()
  })

  it('缺项目或底稿直接返回 false，不弹确认', async () => {
    await expect(revokeEvidenceWaiver('', 'wp-1', target)).resolves.toBe(false)
    expect(state.confirm).not.toHaveBeenCalled()
  })
})
