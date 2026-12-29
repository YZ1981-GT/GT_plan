/**
 * 签字就绪面板的「凭证影像（提示）」类目（spec voucher-sampling-subject-rules R7.2 / ADR-9）。
 *
 * 后端 readiness_facade 在抽凭样本缺原始凭证影像时追加该类目，finding 恒为 warning、ready 不变。
 * 面板要按提示样式显示：顶部仍是「可通过」，分组与 finding 标签是「警告」（el-tag warning），不是「阻断」。
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const push = vi.fn()
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { projectId: 'p1' }, query: {} }),
  useRouter: () => ({ push }),
}))

import GateReadinessPanel, { type GateReadinessData } from '@/components/gate/GateReadinessPanel.vue'

const DATA: GateReadinessData = {
  ready: true,
  gate_eval_id: 'e1',
  expires_at: new Date(Date.now() + 300_000).toISOString(),
  groups: [
    { id: 'l2_review', name: '所有底稿二级复核通过', status: 'pass', findings: [] },
    {
      id: 'voucher_evidence',
      name: '凭证影像（提示）',
      status: 'warning',
      findings: [
        {
          rule_code: 'EVIDENCE-VOUCHER-IMAGE', error_code: 'EVIDENCE_VOUCHER_SAMPLES_MISSING', severity: 'warning',
          message: '抽凭 5 笔中 2 笔没有原始凭证影像', location: { project_id: 'p1' },
          action_hint: '在底稿附件里按凭证挂上记账凭证或原始单据影像；只提示，不阻断签字、导出、归档',
        },
        {
          rule_code: 'EVIDENCE-VOUCHER-IMAGE', error_code: 'EVIDENCE_VOUCHER_SAMPLES_MISSING', severity: 'warning',
          message: 'K1：抽凭 5 笔中 2 笔没有原始凭证影像', location: { project_id: 'p1', wp_id: 'wp-k1' },
        },
      ],
    },
  ],
}

describe('GateReadinessPanel 凭证影像提示', () => {
  it('提示类目按警告样式显示、不改变可通过状态，底稿提示可跳转', async () => {
    const w = mount(GateReadinessPanel, { props: { data: DATA }, global: { plugins: [ElementPlus] } })
    expect(w.find('.gt-gate-header .el-tag').text()).toBe('可通过')
    expect(w.find('.gt-gate-summary').text()).toContain('0 阻断')

    const item = w.findAll('.el-collapse-item').find(i => i.text().includes('凭证影像（提示）'))
    expect(item, '没有「凭证影像（提示）」分组').toBeTruthy()
    expect(item!.classes(), '提示分组默认展开').toContain('is-active')
    const groupTag = item!.find('.gt-gate-group-title .el-tag')
    expect(groupTag.text()).toBe('警告')
    expect(groupTag.classes()).toContain('el-tag--warning')

    const findings = item!.findAll('.gt-gate-finding')
    expect(findings.map(f => f.find('.gt-gate-finding-msg').text())).toEqual([
      '抽凭 5 笔中 2 笔没有原始凭证影像', 'K1：抽凭 5 笔中 2 笔没有原始凭证影像',
    ])
    for (const f of findings) {
      expect(f.classes()).toContain('sev-warning')
      expect(f.find('.el-tag').classes()).not.toContain('el-tag--danger')
    }
    expect(w.text()).not.toContain('阻断 ·')

    await findings[1].find('.gt-gate-jump-btn').trigger('click')
    expect(push).toHaveBeenCalledWith(expect.objectContaining({
      name: 'WorkpaperEditor', params: { projectId: 'p1', wpId: 'wp-k1' },
    }))
    w.unmount()
  })
})
