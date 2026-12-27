/**
 * K 循环接线缺陷守卫（frontend-type-debt-zero B12-wp-k 批次顺带修复）。
 *
 * 类型检查暴露的四处真缺陷，修后用源码守卫 + 行为断言锁住：
 * 1. GtK2 宿主把子 Tab 传来的 sectionId 字符串直接交给 ctx.openReviewDialog（要的是完整激活参数），
 *    对话框拿不到 wpId / sectionId ⇒ 改走 runtime.review.openReview（补齐 wpId / 当前用户）。
 * 2. K12 附注两页「从审定表取数」按钮写成 `@click="applyAutoFill"`，点击时 MouseEvent 落进
 *    `silent` 形参（真值）⇒ 手动点击也不弹成功 / 缺数提示。
 * 3. K8 / K9 / K11 审定表把行直接交给 useAdjudicationBringIn，但行名字段是 projectName 不是 name
 *    ⇒ 带入弹窗目标行名全空、按名称猜目标失效。
 * 4. K4 审定表发布 substantive:adjudicated 时 accountCode 传的是 computed 本身而不是字符串。
 */
import { describe, it, expect, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineComponent, ref } from 'vue'
import { mount } from '@vue/test-utils'

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ user: { id: 'u-1', full_name: '张三', role: 'manager' } }),
}))

import { useWorkpaperReviewProvide } from '../useWorkpaperReviewProvide'

const WP_ROOT = resolve(__dirname, '../..')

function read(rel: string): string {
  return readFileSync(resolve(WP_ROOT, rel), 'utf-8')
}

describe('GtK2 复核入口：sectionId 字符串须经 openReview 归一', () => {
  it('openReview(字符串) 产出含 wpId / sectionId / 当前用户的完整激活参数', () => {
    const holder: { review?: ReturnType<typeof useWorkpaperReviewProvide> } = {}
    mount(defineComponent({
      setup() {
        holder.review = useWorkpaperReviewProvide({ wpId: ref('wp-1') })
        return () => null
      },
    }))
    const review = holder.review
    if (!review) throw new Error('useWorkpaperReviewProvide 未在 setup 内执行')
    review.openReview('K2-1')
    expect(review.activationParams.value).toEqual({
      wpId: 'wp-1',
      sectionId: 'K2-1',
      sectionLabel: 'K2-1',
      currentUser: { id: 'u-1', name: '张三', role: '现场经理', readOnly: false },
      relatedData: undefined,
    })
  })

  it('宿主转发调用 openReview，不再把字符串直接交给 openReviewDialog', () => {
    const src = read('GtK2OtherCurrentAssets.vue')
    expect(src).toContain('runtime?.review?.openReview?.(sectionId)')
    expect(src).not.toMatch(/review\?\.openReviewDialog\?\.\(/)
  })
})

describe('K12 附注「从审定表取数」按钮不得把点击事件当 silent 传入', () => {
  for (const file of ['k12/core/K12TabDisclosureListed.vue', 'k12/core/K12TabDisclosureSoe.vue']) {
    it(file, () => {
      const src = read(file)
      expect(src).toContain('@click="applyAutoFill()"')
      expect(src).not.toMatch(/@click="applyAutoFill"/)
    })
  }
})

describe('K8 / K9 / K11 带入调整行须带 name（取 projectName）', () => {
  for (const file of [
    'k8/core/K8TabAdjudication.vue',
    'k9/core/K9TabAdjudication.vue',
    'k11/core/K11TabAdjudication.vue',
  ]) {
    it(file, () => {
      const src = read(file)
      expect(src).toMatch(/name: r\.projectName/)
      expect(src).toMatch(/rows: bringInRows,/)
    })
  }
})

describe('K4 发布 substantive:adjudicated 的 accountCode 是字符串', () => {
  it('取 k4Code.value 而不是 computed 本身', () => {
    const src = read('k4/core/K4TabAdjudication.vue')
    const emitBlock = src.slice(src.indexOf("eventBus.emit('substantive:adjudicated'"))
    expect(emitBlock).toMatch(/accountCode: k4Code\.value,/)
    expect(emitBlock).not.toMatch(/accountCode: k4Code,/)
  })
})
