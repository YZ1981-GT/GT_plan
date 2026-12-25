/** 交付件导出提醒弹窗（交付中心与附注编辑页共用，spec note-word-export-entry-unification R3）。 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { alert } = vi.hoisted(() => ({ alert: vi.fn(() => Promise.resolve()) }))
vi.mock('element-plus', () => ({ ElMessageBox: { alert: (...args: unknown[]) => alert(...(args as [])) } }))

import { showDeliveryWarnings } from '@/utils/deliveryWarnings'

describe('showDeliveryWarnings', () => {
  beforeEach(() => {
    alert.mockClear()
  })

  it('没有提醒时不弹窗', () => {
    showDeliveryWarnings([], '附注导出提醒')
    showDeliveryWarnings(undefined, '附注导出提醒')
    expect(alert).not.toHaveBeenCalled()
  })

  it('逐条转义后列出（提醒按纯文本显示，不当 HTML 执行）', () => {
    showDeliveryWarnings(['<b>甲</b>', '乙&丙'], '附注导出提醒（不影响本次导出）')
    expect(alert).toHaveBeenCalledWith(
      '• &lt;b&gt;甲&lt;/b&gt;<br/>• 乙&amp;丙',
      '附注导出提醒（不影响本次导出）',
      expect.objectContaining({ confirmButtonText: '我知道了', type: 'warning', dangerouslyUseHTMLString: true }),
    )
  })
})
