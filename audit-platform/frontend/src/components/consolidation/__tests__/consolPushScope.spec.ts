/**
 * 合并推送动作范围反馈（spec consolidation-autotree-formula-chain-integrity-closure 任务 3）。
 * 仅附注刷新（后端 is_full_run=false）不能冒充完整推送：不清“合并推送失败”横幅、提示文案单独说明。
 */
import { describe, expect, it } from 'vitest'
import type { ConsolPushRun, ConsolPushStatus } from '@/services/consolidationApi'
import { pushStatusText } from '../composables/consolTrialView'
import {
  FULL_PUSH_FAILED_HINT,
  isNotesOnlyPush,
  nextPushFailureMessage,
  pushDoneFeedback,
  pushFailedFeedback,
} from '../composables/consolPushEvents'

function run(overrides: Partial<ConsolPushRun> = {}): ConsolPushRun {
  return {
    id: 'r1', project_id: 'p1', year: 2025, trigger_source: 'manual', trigger_label: '手工推送',
    triggered_by: 'u1', status: 'succeeded', requested_actions: [], is_full_run: true, steps: [], warnings: [],
    started_at: '2026-10-01T01:00:00Z', finished_at: '2026-10-01T01:00:05Z', ...overrides,
  }
}
const FULL_FAILED = run({ id: 'full', status: 'failed' })
const FULL_OK = run({ id: 'full-ok' })
const NOTES_OK = run({ id: 'notes', requested_actions: ['notes'], is_full_run: false })
const NOTES_FAILED = run({ id: 'notes-bad', status: 'failed', requested_actions: ['notes'], is_full_run: false })

function status(last_run: ConsolPushRun | null, last_full_run?: ConsolPushRun | null): ConsolPushStatus {
  const base: ConsolPushStatus = { last_run, is_stale: false, stale_rows: 0 }
  return last_full_run === undefined ? base : { ...base, last_full_run }
}

describe('isNotesOnlyPush', () => {
  it('只有后端明确 is_full_run=false 才算仅附注刷新；缺字段按完整推送', () => {
    expect(isNotesOnlyPush({ is_full_run: false })).toBe(true)
    expect(isNotesOnlyPush({ is_full_run: true })).toBe(false)
    expect(isNotesOnlyPush({})).toBe(false)
    expect(isNotesOnlyPush(null)).toBe(false)
    expect(isNotesOnlyPush(undefined)).toBe(false)
  })
})

describe('nextPushFailureMessage：横幅只看最近一次完整推送', () => {
  it('完整推送失败：保留 SSE 给出的具体原因，没有时用兜底提示', () => {
    expect(nextPushFailureMessage(status(FULL_FAILED, FULL_FAILED), '')).toBe(FULL_PUSH_FAILED_HINT)
    expect(nextPushFailureMessage(status(FULL_FAILED, FULL_FAILED), '报表公式错误')).toBe('报表公式错误')
  })

  it('完整推送失败后仅附注刷新成功：横幅保留', () => {
    expect(nextPushFailureMessage(status(NOTES_OK, FULL_FAILED), '报表公式错误')).toBe('报表公式错误')
    expect(nextPushFailureMessage(status(NOTES_OK, FULL_FAILED), '')).toBe(FULL_PUSH_FAILED_HINT)
  })

  it('完整推送成功：仅附注刷新失败不拉起横幅，已有横幅清除', () => {
    expect(nextPushFailureMessage(status(NOTES_FAILED, FULL_OK), '')).toBe('')
    expect(nextPushFailureMessage(status(FULL_OK, FULL_OK), '旧的失败')).toBe('')
  })

  it('从未完整推送过（last_full_run=null）不显示横幅', () => {
    expect(nextPushFailureMessage(status(NOTES_FAILED, null), '')).toBe('')
    expect(nextPushFailureMessage(status(null, null), '旧的失败')).toBe('')
  })

  it('旧后端不返回 last_full_run：按最近一次运行判断，仅附注刷新不改横幅', () => {
    expect(nextPushFailureMessage(status(FULL_FAILED), '')).toBe(FULL_PUSH_FAILED_HINT)
    expect(nextPushFailureMessage(status(FULL_OK), '旧的失败')).toBe('')
    expect(nextPushFailureMessage(status(NOTES_OK), '旧的失败')).toBe('旧的失败')
    expect(nextPushFailureMessage(null, '旧的失败')).toBe('')
  })
})

describe('推送事件提示文案按动作范围区分', () => {
  it('失败通知：仅附注刷新与完整推送标题不同，具体原因优先', () => {
    expect(pushFailedFeedback({ is_full_run: false })).toEqual({
      title: '合并附注刷新失败',
      message: '合并附注刷新失败，请在公式管理的“合并推送”页查看步骤与警告',
    })
    expect(pushFailedFeedback({ is_full_run: false, warnings: ['附注公式错误'] }).message).toBe('附注公式错误')
    expect(pushFailedFeedback({ is_full_run: true }).title).toBe('合并推送失败')
    expect(pushFailedFeedback({}).title).toBe('合并推送失败')
  })

  it('完成提示：部分成功给警告，仅附注刷新不说成合并推送', () => {
    expect(pushDoneFeedback({ status: 'succeeded', is_full_run: false }))
      .toEqual({ partial: false, message: '合并附注刷新完成，当前视图已刷新' })
    expect(pushDoneFeedback({ status: 'succeeded', is_full_run: true }))
      .toEqual({ partial: false, message: '合并推送完成，当前视图已刷新' })
    expect(pushDoneFeedback({ status: 'partial', is_full_run: false }))
      .toEqual({ partial: true, message: '合并附注刷新部分成功，请在“合并推送”页查看警告' })
    expect(pushDoneFeedback({ status: 'partial' }))
      .toEqual({ partial: true, message: '合并推送部分成功，请在“合并推送”页查看警告' })
    expect(pushDoneFeedback({ status: 'partial', is_full_run: false, warnings: ['一节未取到数'] }).message)
      .toBe('一节未取到数')
  })
})

describe('pushStatusText：最近一次只是附注刷新时补充最近完整推送', () => {
  it('完整推送只显示最近一次', () => {
    const text = pushStatusText(status(FULL_FAILED, FULL_FAILED))
    expect(text).toContain('手工推送，失败）')
    expect(text).not.toContain('仅附注刷新')
    expect(text).not.toContain('最近完整推送')
  })

  it('仅附注刷新：标明范围，并带出最近完整推送或说明尚无完整推送', () => {
    const withFull = pushStatusText(status(NOTES_OK, FULL_FAILED))
    expect(withFull).toContain('成功，仅附注刷新）')
    expect(withFull).toContain('；最近完整推送：')
    expect(withFull.split('；最近完整推送：')[1]).toContain('手工推送，失败）')
    expect(pushStatusText(status(NOTES_OK, null))).toContain('；尚无完整合并推送')
  })

  it('旧后端不返回 last_full_run 时不编造完整推送信息', () => {
    const text = pushStatusText(status(NOTES_OK))
    expect(text).toContain('仅附注刷新')
    expect(text).not.toContain('完整')
    expect(pushStatusText(status(null))).toBe('尚未推送过：合并报表与附注还没有按当前分录生成')
  })
})
