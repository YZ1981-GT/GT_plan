/**
 * 公式「健康度」两套口径的命名与数据源守卫（spec 收口 P0-2，2026-12-06）。
 *
 * 修的是什么
 * ----------
 * 公式域有两个都叫「健康度」的面板，但**数据源不同、分母不同**：
 *
 * | 面板 | 接口 | 主指标 |
 * |---|---|---|
 * | 工具栏「📈 公式健康度」（`FormulaHealthDashboard.vue`） | `GET /api/projects/{pid}/formula-settings/health` | `overall_health` = **报表公式覆盖率**（标题行 / 叶子取数行不计入分母，合计 / 小计 / 总计行算分母） |
 * | 看板内「📊 项目健康度（六维度）」（`FormulaHealthPanel.vue`） | `GET /api/formula-health/{pid}/{year}` | 六维度综合（推送覆盖率 / 推送成功率 / 报表公式配置率 / 冲突待确认 / 表间审核通过率 / 报表过期率） |
 *
 * 两者都叫「健康度」时，同一个项目会显示两个不同的百分比，用户无从判断谁对。
 * 修法：按口径分别命名（「公式健康度」vs「项目健康度（六维度）」），并在文件头注释
 * 写明各自的数据源与分母。
 *
 * 本守卫的三条判据
 * ----------------
 * 1. **命名区分**：两个面板的标题文案必须不同，且都不得是裸的「健康度」。
 * 2. **数据源区分**：两个面板各自调用的接口路径必须不同（且在注释里写明）。
 * 3. **变异证明**：把标题改回裸「健康度」时本守卫必须失败。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

const SRC = resolve(__dirname, '..')

function read(name: string): string {
  return readFileSync(resolve(SRC, name), 'utf-8')
}

const DASHBOARD = read('FormulaHealthDashboard.vue') // 报表覆盖率口径
const PANEL = read('FormulaHealthPanel.vue')          // 六维度口径
const DASHBOARD_DIALOG = read('FormulaDashboardDialog.vue')
const MANAGER = read('FormulaManagerDialog.vue')

/** 提取 el-dialog 的 title 属性值（只取第一个）。 */
function dialogTitle(source: string): string | null {
  const m = source.match(/<el-dialog[^>]*\btitle="([^"]+)"/s)
  return m ? m[1] : null
}

describe('两套 health 口径的命名必须区分', () => {
  it('仪表盘（报表覆盖率口径）标题不含裸「健康度」，标明是公式健康度', () => {
    const title = dialogTitle(DASHBOARD)
    expect(title).toBeTruthy()
    // 必须是「公式健康度」这类带限定词的写法
    expect(title).toContain('公式健康度')
    // 旧标题「公式健康度仪表盘」也算带限定词，但必须不是裸「健康度」
    expect(title!.trim()).not.toBe('健康度')
    expect(title!).not.toBe('📈 健康度')
  })

  it('六维度面板的总分标签必须与报表覆盖率口径区分开', () => {
    // 旧值：`<span class="gt-fh-score-label">公式健康度</span>`（与仪表盘同名）
    expect(PANEL).toContain('项目健康度')
    // 不得再出现裸的「公式健康度」作为本面板的标签（那会与仪表盘同名）
    const labelMatches = PANEL.match(/gt-fh-score-label">([^<]+)</)
    expect(labelMatches).toBeTruthy()
    expect(labelMatches![1]).not.toBe('公式健康度')
    expect(labelMatches![1]).toContain('项目健康度')
  })

  it('看板内嵌面板的小标题带六维度限定', () => {
    expect(DASHBOARD_DIALOG).toContain('项目健康度（六维度）')
    // 旧标题「项目公式健康度」仍含「项目」+「健康度」，但与面板标签不一致
    expect(DASHBOARD_DIALOG).not.toMatch(/📊 项目公式健康度\s*<\s*\/summary>/)
  })

  it('工具栏按钮不得是裸「健康度」', () => {
    // 旧值：`📈 健康度`
    const m = MANAGER.match(/showHealthDashboard = true">([^<]+)</)
    expect(m).toBeTruthy()
    expect(m![1].trim()).not.toBe('📈 健康度')
    expect(m![1]).toContain('公式健康度')
  })
})

describe('两套口径的数据源必须区分且写明', () => {
  it('仪表盘走 formula-settings/health，并在注释里点名 overall_health = 报表覆盖率', () => {
    expect(DASHBOARD).toContain('projectFormulaSettings as P_pfs')
    expect(DASHBOARD).toMatch(/P_pfs\.health/)
    // 注释必须写明这是报表覆盖率口径
    expect(DASHBOARD).toContain('报表公式覆盖率')
    expect(DASHBOARD).toContain('formula-settings/health')
  })

  it('六维度面板走 /api/formula-health，注释写明六维度', () => {
    expect(PANEL).toContain("formulaHealth")
    expect(PANEL).toMatch(/formulaHealth\.get/)
    expect(PANEL).toContain('/api/formula-health')
    expect(PANEL).toContain('六维度')
  })

  it('两个面板各自文件头互相点名对方口径，防止再次混同', () => {
    // 仪表盘注释里要提到 FormulaHealthPanel 或 六维度
    expect(DASHBOARD).toMatch(/FormulaHealthPanel|六维度/)
    // 六维度面板注释里要提到 formula-settings/health 或 报表覆盖率
    expect(PANEL).toMatch(/formula-settings\/health|报表公式覆盖率/)
  })
})

describe('变异证明：退回裸「健康度」必须打红', () => {
  it('裸标题会被判据一捕获', () => {
    // 🔴 必须精确定位到 title="..." 整串：源文件注释里也提到「📈 公式健康度」，
    //    用 String.replace(文案) 只会替换第一处（注释），变异体实际没改标题 ⇒ 变异证明假绿。
    const original = dialogTitle(DASHBOARD)!
    const mutated = DASHBOARD.replace(`title="${original}"`, 'title="📈 健康度"')
    expect(mutated).not.toBe(DASHBOARD) // 变异真的发生了
    const newTitle = dialogTitle(mutated)
    expect(newTitle).toBe('📈 健康度')
    // 判据一在变异体上应当失败：裸「健康度」不含「公式健康度」限定词
    expect(newTitle).not.toContain('公式健康度')
  })

  it('面板标签退回公式健康度会被判据二捕获', () => {
    // 同上：精确定位带 class 的整段，而不是裸文案
    const mutated = PANEL.replace(
      'gt-fh-score-label">项目健康度（六维度）<',
      'gt-fh-score-label">公式健康度<',
    )
    expect(mutated).not.toBe(PANEL)
    const label = mutated.match(/gt-fh-score-label">([^<]+)</)
    expect(label![1]).toBe('公式健康度')
    expect(label![1]).not.toContain('项目健康度')
  })
})
