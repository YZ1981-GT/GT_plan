/**
 * 公式表达式编辑器共享组件（spec formula-ux-improvement-batch R2 / D2）。
 *
 * 验收点：
 * 1. 渲染快捷按钮组（取数/比较/函数/审计四组）。
 * 2. 点击非选源按钮插入模板到 modelValue（比较符号拼接 / 函数拼接）。
 * 3. showQuickButtons=false 不渲染按钮组。
 * 4. quickButtonGroups 裁剪按组显隐。
 */
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import FormulaExpressionEditor from '@/components/formula/FormulaExpressionEditor.vue'

function factory(props: Record<string, unknown> = {}) {
  return mount(FormulaExpressionEditor, {
    props: { modelValue: '', ...props },
    global: { plugins: [ElementPlus] },
  })
}

describe('FormulaExpressionEditor', () => {
  it('默认渲染四组快捷按钮（取数/比较/函数/审计）', () => {
    const w = factory()
    const labels = w.findAll('.gt-fe-btn-label').map((n) => n.text())
    expect(labels).toEqual(['取数:', '比较:', '函数:', '审计:'])
    // 抽查各组代表按钮存在
    const texts = w.findAll('.gt-fe-quick-btns .el-button').map((n) => n.text())
    for (const t of ['TB', 'ROW', 'SUM_ROW', 'AUX', 'PREV', 'ADJ', '=', '≠', 'IF', 'ROUND', '非空', '容差', '同比', '占比']) {
      expect(texts).toContain(t)
    }
    w.unmount()
  })

  it('点击比较按钮在现有表达式后拼接比较符（不改语义，与原 insertRef 一致）', async () => {
    const w = factory({ modelValue: "ROW('BS-002')" })
    const eqBtn = w.findAll('.gt-fe-quick-btns .el-button').find((b) => b.text() === '=')
    await eqBtn!.trigger('click')
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual(["ROW('BS-002') = "])
    w.unmount()
  })

  it('点击函数按钮在空表达式后插入模板；有值时以 + 连接', async () => {
    const w1 = factory({ modelValue: '' })
    const ifBtn = w1.findAll('.el-button').find((b) => b.text() === 'IF')
    await ifBtn!.trigger('click')
    expect(w1.emitted('update:modelValue')?.at(-1)).toEqual(['IF(条件, 真值, 假值)'])
    w1.unmount()

    const w2 = factory({ modelValue: 'ABS()' })
    await w2.findAll('.el-button').find((b) => b.text() === 'ROUND')!.trigger('click')
    expect(w2.emitted('update:modelValue')?.at(-1)).toEqual(['ABS() + ROUND(, 2)'])
    w2.unmount()
  })

  it('选源类按钮（TB/ROW/NOTE 等）emit quick 但不改 modelValue（宿主弹选择器）', async () => {
    const w = factory({ modelValue: '' })
    await w.findAll('.el-button').find((b) => b.text() === 'TB')!.trigger('click')
    expect(w.emitted('update:modelValue')).toBeUndefined()
    expect(w.emitted('quick')?.at(-1)).toEqual(['TB', 'fetch'])
    w.unmount()
  })

  it('showQuickButtons=false 只渲染输入框，不渲染任何按钮组', () => {
    const w = factory({ showQuickButtons: false })
    expect(w.findAll('.gt-fe-quick-btns')).toHaveLength(0)
    expect(w.find('.gt-formula-input').exists()).toBe(true)
    w.unmount()
  })

  it('quickButtonGroups 裁剪：只给 compare 组时仅比较组渲染', () => {
    const w = factory({ quickButtonGroups: ['compare'] })
    const labels = w.findAll('.gt-fe-btn-label').map((n) => n.text())
    expect(labels).toEqual(['比较:'])
    w.unmount()
  })
})