/**
 * H3-12 产权核对：打开时从项目带入被审计单位名称（及各行空白权属方）只进内存，不写库；
 * 用户点「带入被审计单位」或改行时照常保存。
 *
 * spec: .kiro/specs/page-4xx-and-open-without-write/
 */
import { describe, it, expect, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { ref } from 'vue'

vi.mock('@/utils/http', () => ({ default: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }))
vi.mock('@/services/apiProxy', () => ({ api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))

import { useH3TitleCheck } from '../useH3TitleCheck'

function setup() {
  const stored: Record<string, unknown> = {
    'H3-12-title-rows': [{ assetName: '一号楼', bookOwner: '', certOwner: '' }],
  }
  const setValue = vi.fn((id: string, v: unknown) => { stored[id] = v })
  const api = useH3TitleCheck({
    allResponses: ref(new Map()) as any,
    projectId: ref('p') as any,
    getValue: (id: string) => stored[id],
    setValue,
    saveImmediate: vi.fn(async () => {}),
    auditeeName: ref('甲公司'),
  } as any)
  return { api, setValue }
}

describe('H3-12 被审计单位带入', () => {
  it('persist=false：只改内存里的行，不保存', () => {
    const { api, setValue } = setup()
    expect(api.applyAuditee({ persist: false })).toBeGreaterThan(0)
    expect(api.rows.value[0].bookOwner).toBe('甲公司')
    expect(setValue).not.toHaveBeenCalled()
  })

  it('之后用户改行时，带入的值随行一起保存', () => {
    const { api, setValue } = setup()
    api.applyAuditee({ persist: false })
    api.updateRow(0)
    expect(setValue).toHaveBeenCalledTimes(1)
    expect((setValue.mock.calls[0][1] as any[])[0].certOwner).toBe('甲公司')
  })

  it('用户点「带入被审计单位」（默认）照常保存', () => {
    const { api, setValue } = setup()
    api.applyAuditee()
    expect(setValue).toHaveBeenCalledTimes(1)
  })
})

describe('H3TabTitleCheck：打开时带入不写库（结构守卫）', () => {
  const src = readFileSync(resolve(__dirname, '../../h3/inspection/H3TabTitleCheck.vue'), 'utf-8')
  const start = src.indexOf('function initAuditeeName(')
  const body = src.slice(start, src.indexOf('\n}', start))

  it('initAuditeeName 不保存名称，行带入走 persist: false', () => {
    expect(start).toBeGreaterThan(-1)
    expect(body).not.toContain('onAuditeeChange(')
    expect(body).not.toContain('persistKey(')
    expect(body).toContain('applyAuditee({ persist: false })')
  })
})
