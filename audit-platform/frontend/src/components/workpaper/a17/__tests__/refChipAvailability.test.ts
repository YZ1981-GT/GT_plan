/**
 * Property 5: Ref_Chip 可用性由 wp_index 决定
 *
 * Feature: a17-summary-enhancement
 * **Validates: Requirements 2.3, 6.3, 6.4**
 *
 * For any parsed wp_code and any project wp_index set, the Ref_Chip SHALL be
 * in disabled state if and only if the wp_code is NOT present in the project's
 * wp_index. Conversely, if the wp_code IS in the wp_index, the chip SHALL be
 * enabled with navigation capability.
 */

import { describe, it, expect } from 'vitest'
import fc from 'fast-check'
import { resolveWpCodeState } from '@/composables/useA17Navigation'
import type { WpIndexItem } from '@/services/workpaperApi'

// ─── Generators ───

/** 生成有效的 wp_code (A-S + 1~2位数字 + 可选-数字 + 可选大写字母) */
const wpCodeArb = fc.tuple(
  fc.constantFrom(...'ABCDEFGHIJKLMNOPQRS'.split('')),
  fc.integer({ min: 1, max: 50 }),
  fc.option(fc.integer({ min: 1, max: 9 }), { nil: undefined }),
  fc.option(fc.constantFrom(...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('')), { nil: undefined }),
).map(([letter, num, sub, suffix]) => {
  let code = `${letter}${num}`
  if (sub !== undefined) code += `-${sub}`
  if (suffix !== undefined) code += suffix
  return code
})

/** 生成一个 WpIndexItem */
const wpIndexItemArb = (wpCode: string): fc.Arbitrary<WpIndexItem> =>
  fc.record({
    id: fc.uuid(),
    // 与 /wp-index 实际返回一致：id 是索引 id，wp_id 才是底稿 id（索引在但底稿没生成时为 null）
    wp_id: fc.option(fc.uuid(), { nil: null }),
    wp_code: fc.constant(wpCode),
    wp_name: fc.string({ minLength: 1, maxLength: 20 }),
    audit_cycle: fc.constantFrom('A', 'B', 'C', 'D', null),
    status: fc.constantFrom('draft', 'reviewed', null),
    assigned_to: fc.option(fc.uuid(), { nil: null }),
    reviewer: fc.option(fc.uuid(), { nil: null }),
  })

/** 生成 wp_index 列表（包含若干随机 wp_code 项） */
const wpIndexArb = fc.array(wpCodeArb, { minLength: 0, maxLength: 10 })
  .chain((codes) => {
    const uniqueCodes = [...new Set(codes)]
    return fc.tuple(
      ...uniqueCodes.map((code) => wpIndexItemArb(code))
    ).map((items) => items as WpIndexItem[])
  })

// ─── Property Test ───

/**
 * 目标编码一半取自索引本身：原先目标与索引独立随机，目标几乎从不在索引里，
 * 「在索引中」分支等于没测（把 wpId 改成索引 id 的变异测试照样全绿）。
 */
const targetAndIndexArb = wpIndexArb.chain((wpIndex) =>
  fc.tuple(
    wpIndex.length
      ? fc.oneof(wpCodeArb, fc.constantFrom(...wpIndex.map((i) => i.wp_code)))
      : wpCodeArb,
    fc.constant(wpIndex),
  ),
)

describe('Property 5: Ref_Chip 可用性由 wp_index 决定', () => {
  it('wp_code 在 wp_index 中 → enabled; 不在 → disabled', () => {
    fc.assert(
      fc.property(
        targetAndIndexArb,
        ([targetCode, wpIndex]) => {
          const state = resolveWpCodeState(targetCode, wpIndex)
          const existsInIndex = wpIndex.some((item) => item.wp_code === targetCode)

          const item = wpIndex.find((i) => i.wp_code === targetCode)
          if (item) {
            // wp_code 在 wp_index：跳转目标是底稿 id（wp_id），不是索引 id；底稿没生成则不可点
            expect(state.exists).toBe(true)
            expect(state.wpId).toBe(item.wp_id ?? null)
            expect(state.wpId).not.toBe(item.id)
            expect(state.disabled).toBe(!item.wp_id)
            if (!item.wp_id) expect(state.tooltip).toBe('该底稿尚未生成')
          } else {
            // wp_code 不存在 → disabled
            expect(state.exists).toBe(false)
            expect(state.disabled).toBe(true)
            expect(state.wpId).toBeNull()
            expect(state.tooltip).toBe('该底稿在当前项目中不存在')
          }
        }
      ),
      { numRuns: 100 }
    )
  })
})
