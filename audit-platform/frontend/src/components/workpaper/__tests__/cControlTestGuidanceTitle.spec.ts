/**
 * C 控制测试琥珀块标题键（frontend-type-debt-zero 复盘修复，2026-12-27）。
 *
 * 原状：GtCControlTest 的 L1/Cx-2 琥珀块模板读 sec.heading，但数据真源
 * （backend/data/wp_guidance/*.json，经 render-config 原样透传）section 键是
 * title（402 文件 1272 section 全为 title、heading 0 个）⇒ 标题恒空。
 * 修复：前端读 title 兜底 heading（guidanceSectionTitle）。
 * 本守卫钉：模板不再直接读 sec.heading；兜底函数存在且先 title 后 heading。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const HOST = resolve(__dirname, '../GtCControlTest.vue')
const src = readFileSync(HOST, 'utf-8')

describe('C 控制测试琥珀块标题键对齐数据真源', () => {
  it('模板不再直接读 sec.heading（4 处消费点全走 guidanceSectionTitle）', () => {
    // 模板区（<script 之前）不允许出现 sec.heading
    const template = src.slice(0, src.indexOf('<script'))
    expect(template).not.toMatch(/sec\.heading/)
    expect(template.match(/guidanceSectionTitle\(sec\)/g)?.length).toBeGreaterThanOrEqual(3)
  })

  it('guidanceSectionTitle 先 title 后 heading（title 是数据真源键）', () => {
    const m = src.match(/function guidanceSectionTitle\(sec[^)]*\)[^{]*\{([\s\S]*?)\}/)
    expect(m).not.toBeNull()
    const body = m![1]
    const titleIdx = body.indexOf('sec.title')
    const headingIdx = body.indexOf('sec.heading')
    expect(titleIdx).toBeGreaterThanOrEqual(0)
    expect(headingIdx).toBeGreaterThan(titleIdx)
  })

  it('RenderConfigGuidanceSection 声明 title 可选键', () => {
    expect(src).toMatch(/title\?:\s*string/)
  })
})
