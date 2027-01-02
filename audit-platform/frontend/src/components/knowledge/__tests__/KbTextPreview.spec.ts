import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import KbPassageBanner from '../KbPassageBanner.vue'
import KbTextPreview from '../KbTextPreview.vue'

const scroll = vi.fn()

beforeEach(() => {
  scroll.mockReset()
  HTMLElement.prototype.scrollIntoView = scroll
})

afterEach(() => {
  delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView
})

describe('KbTextPreview', () => {
  it('按起止位置分成三段，挂载后滚到高亮', async () => {
    const wrapper = mount(KbTextPreview, { props: { text: '甲乙丙丁', start: 1, end: 3 } })
    await flushPromises()
    const pre = wrapper.find('pre.gt-kb-preview-text')
    expect(pre.text()).toBe('甲乙丙丁')
    expect(pre.find('mark').text()).toBe('乙丙')
    expect(scroll).toHaveBeenCalled()
  })

  it('没有起止位置时整段显示、不高亮', () => {
    const wrapper = mount(KbTextPreview, { props: { text: '甲乙丙丁', start: null, end: null } })
    expect(wrapper.find('mark').exists()).toBe(false)
    expect(wrapper.find('pre.gt-kb-preview-text').text()).toBe('甲乙丙丁')
    expect(scroll).not.toHaveBeenCalled()
  })
})

describe('KbPassageBanner', () => {
  it('显示引用段落、标题路径和原文', () => {
    const wrapper = mount(KbPassageBanner, {
      props: { headingPath: '第一章 › 第二节', text: '原文一句' },
    })
    expect(wrapper.text()).toContain('引用段落')
    expect(wrapper.text()).toContain('第一章 › 第二节')
    expect(wrapper.find('.gt-kb-passage__text').text()).toBe('原文一句')
  })
})
