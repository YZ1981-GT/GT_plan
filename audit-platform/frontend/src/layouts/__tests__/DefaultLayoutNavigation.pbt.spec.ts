/**
 * Property-Based Tests for DefaultLayout navigation logic
 * Feature: four-panel-note-linkage
 * numRuns: 20
 *
 * 测的是 `layouts/defaultLayoutNavigation.ts`（DefaultLayout.vue 实际调用的同一份实现）。
 * 原先本文件各抄了一份函数：抄的 `tabToRoute` 带着原型键缺陷（`valueOf` 返回 Object.prototype 上的函数，
 * 属性测试按 `["valueOf"]` 反例打红），抄的项目切换还停在「回退当前项目年度」的旧口径（生产早已改掉）。
 */
import { describe, it, expect } from 'vitest'
import * as fc from 'fast-check'
import { noteNavigationAction, projectSwitchTarget, tabToRoute } from '../defaultLayoutNavigation'

const VALID_ROUTES = ['financial-reports', 'disclosure-notes', 'workpapers', 'trial-balance']

const arbTab = fc.constantFrom('reports', 'notes', 'workpapers', 'trial_balance')
const arbYear = fc.integer({ min: 2020, max: 2030 })
const arbProjectId = fc.uuid()
const arbNoteSection = fc.array(
  fc.constantFrom('一', '二', '三', '四', '五', '六', '七', '八', '九', '十', '、', '1', '2', '3', '4', '5'),
  { minLength: 2, maxLength: 8 },
).map(arr => arr.join(''))
/** 任意字符串 + Object.prototype 上的键（原缺陷的反例来源） */
const arbAnyTab = fc.oneof(
  fc.string({ minLength: 0, maxLength: 30 }),
  fc.constantFrom('valueOf', 'toString', 'constructor', '__proto__', 'hasOwnProperty', 'isPrototypeOf'),
)

describe('DefaultLayout Navigation Property-Based Tests', () => {
  // Feature: four-panel-note-linkage, Property 1: 项目切换生成正确路由路径
  it('Property 1: project switch generates correct route path（年度只认目录项自带的）', () => {
    fc.assert(
      fc.property(arbProjectId, fc.option(arbYear, { nil: undefined }), arbTab, (projectId, year, activeTab) => {
        const result = projectSwitchTarget({ project_id: projectId, year }, 'different-id', activeTab)
        expect(result).not.toBeNull()
        expect(result!.path).toBe(`/projects/${projectId}/${tabToRoute(activeTab)}`)
        expect(result!.query).toEqual(year === undefined ? {} : { year: String(year) })
      }),
      { numRuns: 20 },
    )
  })

  it('Property 1b: 切到当前项目不导航', () => {
    fc.assert(
      fc.property(arbProjectId, arbTab, (projectId, activeTab) => {
        expect(projectSwitchTarget({ project_id: projectId, year: 2025 }, projectId, activeTab)).toBeNull()
      }),
      { numRuns: 20 },
    )
  })

  // Feature: four-panel-note-linkage, Property 4: 非附注页面章节点击生成正确导航路由
  it('Property 4: note section click on non-notes page generates correct router push', () => {
    fc.assert(
      fc.property(
        arbNoteSection,
        arbProjectId,
        fc.constantFrom('FinancialReports', 'Workpapers', 'TrialBalance', 'Dashboard'),
        (noteCode, projectId, routeName) => {
          const action = noteNavigationAction(noteCode, { params: { projectId }, name: routeName, query: { year: '2025' } })
          expect(action.type).toBe('routerPush')
          if (action.type === 'routerPush') {
            expect(action.path).toBe(`/projects/${projectId}/disclosure-notes`)
            expect(action.query).toEqual({ year: '2025', section: noteCode })
          }
        },
      ),
      { numRuns: 20 },
    )
  })

  // Feature: four-panel-note-linkage, Property 3: 同页附注章节点击触发 eventBus
  it('Property 3: note section click on DisclosureNotes page triggers eventBus emit', () => {
    fc.assert(
      fc.property(arbNoteSection, arbProjectId, (noteCode, projectId) => {
        const action = noteNavigationAction(noteCode, { params: { projectId }, name: 'DisclosureNotes', query: {} })
        expect(action).toEqual({ type: 'eventBus', payload: { noteSection: noteCode } })
      }),
      { numRuns: 20 },
    )
  })

  it('tabToRoute maps known tabs correctly and defaults to disclosure-notes（含原型键）', () => {
    fc.assert(
      fc.property(arbAnyTab, (tab) => {
        expect(VALID_ROUTES).toContain(tabToRoute(tab))
      }),
      { numRuns: 20 },
    )
    expect(tabToRoute('valueOf')).toBe('disclosure-notes')
    expect(tabToRoute('trial_balance')).toBe('trial-balance')
  })
})
