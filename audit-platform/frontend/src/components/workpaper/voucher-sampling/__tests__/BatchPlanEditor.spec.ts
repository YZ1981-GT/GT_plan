import { shallowMount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import BatchPlanEditor from '../BatchPlanEditor.vue'
import BatchPreviewSamples from '../BatchPreviewSamples.vue'
import { buildPlan, draftFromTarget } from '../batchPlanModel'
import { sampleReasonLabel } from '../samplingReasons'

const global = { stubs: { ElInputNumber: true, ElSelect: true, ElOption: true, ElDatePicker: true, ElSwitch: true } }

const cutoffTarget = (item_id: string) => ({
  item_id, rule: { kind: 'cutoff', label: '截止测试' },
  defaults: { cutoff: { days_before: 5, days_after: 5, exclude_closing: true, amount_min: 0, window_side: 'pre' } },
  cutoff_params: { cutoff_date: '2025-12-31', days_before: 3, days_after: 7, window_side: 'pre', exclude_closing: false, amount_min: '100' },
})

it('截止表显示截止参数并回显保存值；L8-5 取侧固定不可改', () => {
  const t = cutoffTarget('L8-5-pre-period')
  const draft = draftFromTarget(t)
  expect(draft.cutoff).toEqual({ cutoff_date: '2025-12-31', days_before: 3, days_after: 7, window_side: 'pre',
    exclude_closing: false, amount_min: 100 })
  const w = shallowMount(BatchPlanEditor, { props: { target: t, modelValue: draft }, global })
  expect(w.find('[data-testid="batch-plan-cutoff"]').exists()).toBe(true)
  expect(w.find('[data-testid="batch-plan-side-fixed"]').text()).toContain('截止日前（本表固定）')
  const free = shallowMount(BatchPlanEditor, { props: { target: cutoffTarget('I2-13-rows'), modelValue: draft }, global })
  expect(free.find('[data-testid="batch-plan-side-fixed"]').exists()).toBe(false)
})

it('穿行测试只填笔数，默认 2 笔', () => {
  const t = { item_id: 'D4-14-transactions', rule: { kind: 'walkthrough', label: '穿行测试' }, defaults: { sample_size: 2 } }
  const draft = draftFromTarget(t)
  expect(draft.sample_size).toBe(2)
  expect(draft.exclude_closing).toBeNull()
  const w = shallowMount(BatchPlanEditor, { props: { target: t, modelValue: draft }, global })
  expect(w.text()).toContain('穿行笔数')
  expect(w.text()).not.toContain('关键项目阈值系数')
  expect(w.find('[data-testid="batch-plan-closing"]').exists()).toBe(false)
})

it('损益类非截止表有排除结转开关，关掉后请求带 exclude_closing=false', () => {
  const t = {
    item_id: 'K8-5',
    rule: { kind: 'detail', label: '细节测试', closing_default: true },
    defaults: { exclude_closing: true },
  }
  const draft = draftFromTarget(t)
  expect(draft.exclude_closing).toBe(true)
  expect(draft.cutoff).toBeNull()
  const w = shallowMount(BatchPlanEditor, { props: { target: t, modelValue: draft }, global })
  expect(w.find('[data-testid="batch-plan-closing"]').exists()).toBe(true)
  const off = { ...draft, exclude_closing: false }
  const plan = buildPlan('rule', t, off, draft, '1')
  expect(plan?.exclude_closing).toBe(false)
  expect(buildPlan('rule', t, draft, draft, '1')?.exclude_closing).toBeUndefined()
})

it('样本表显示中文选取原因、他稿已抽与阈值依据', () => {
  expect(sampleReasonLabel('mus')).toBe('MUS 命中')
  const w = shallowMount(BatchPreviewSamples, { props: { row: {
    seed: 42,
    plan_resolved: { threshold: '1000.00', threshold_source: 'pm', threshold_raised_from: '500.00', key_hits: 30, key_taken: 20,
      key_unchecked: 10, risk: 'medium', size_basis: { rest_rows: 80, rest_amount: '5000', bucket: 250 }, sample_size_used: 12,
      notes: ['阈值由 500.00 抬到 1000.00，另有 10 笔超过原阈值未全查'] },
    samples: [{ voucher_date: '2025-03-01', voucher_no: '记-8', account_code: '1122', side: 'credit', amount: '1200',
      reason: 'key', other_wp_codes: ['D2'] }],
  } } })
  const text = w.text()
  expect(text).toContain('随机种子 42')
  expect(text).toContain('实际执行的重要性 × 阈值系数')
  expect(text).toContain('另有 10 笔超过原阈值未全查')
  expect(text).toContain('关键项目')
  expect(text).toContain('贷')
  expect(text).toContain('D2')
})
