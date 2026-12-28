/**
 * 公式写动作的只读禁用 + 公式入口角色守卫
 * （spec formula-explainability-and-operability-closure R6）
 *
 * 两条都是**从源码派生**的判据，不是手写清单 —— 手写清单必漂移：
 *
 * 1. 写动作按钮必须在只读态禁用。「哪个是写动作」不由我列举，而取代码自身的判据：
 *    handler 里调了 `guardFormulaMutation` / `evaluateFormulaMutation` 的就是写动作
 *    （运行时门），它的按钮就必须绑 `formulaReadOnly`。
 *    改造前 8 个按钮一个都没绑：只读账号点下去只弹一句提示 —— 门是有的，可按钮
 *    一直邀请用户去点。
 *
 * 2. 「全局公式」菜单的角色清单只能写**系统角色**（`UserRole` 枚举）。
 *    `signing_partner` 只是 `assignment_service.ROLE_MAP` 里的项目分派角色键，
 *    写进菜单是永远匹配不到的死条目（菜单过滤是 `item.roles.includes(role)`）。
 *
 * 🔴 两条都断言**分母非空**：扫不到按钮 / 扫不到菜单项时必须失败，
 *    否则空集合上的 `every` 恒真 —— 判据会在被测对象改名后静默失效。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const DIALOG = resolve(here, '../FormulaManagerDialog.vue')
const USER_TAB = resolve(here, '../FormulaUserFormulasTab.vue')
const LAYOUT = resolve(here, '../../../layouts/ThreeColumnLayout.vue')

/** 系统角色枚举（后端 `app/models/base.py::UserRole`，2026-12-01 现读） */
const USER_ROLES = ['admin', 'partner', 'manager', 'auditor', 'qc', 'eqcr', 'readonly', 'site_lead']
/** 必须能看到公式入口的角色：会编制或复核公式的全部角色 */
const MUST_SEE = ['admin', 'partner', 'manager', 'auditor', 'qc', 'eqcr']

const dialogSource = readFileSync(DIALOG, 'utf-8')
const dialogLines = dialogSource.split('\n')
const templateEnd = dialogLines.findIndex((ln) => ln.startsWith('</template>'))
const template = dialogLines.slice(0, templateEnd).join('\n')

/** 顶层 `function foo(` / `async function foo(` 的定义位置 */
function functionRanges(lines: string[]): Array<{ name: string; start: number; end: number }> {
  const defs: Array<{ name: string; start: number }> = []
  lines.forEach((ln, i) => {
    const m = /^(?:async\s+)?function\s+(\w+)\s*\(/.exec(ln)
    if (m) defs.push({ name: m[1], start: i })
  })
  return defs.map((d, i) => ({ ...d, end: i + 1 < defs.length ? defs[i + 1].start : lines.length }))
}

/** 过写动作门的 handler 名（排除门本身） */
function writeHandlers(): string[] {
  const gate = /\b(?:guardFormulaMutation|evaluateFormulaMutation)\s*\(/
  return functionRanges(dialogLines)
    .filter((r) => gate.test(dialogLines.slice(r.start, r.end).join('\n')))
    .map((r) => r.name)
    .filter((n) => n !== 'guardFormulaMutation' && n !== 'evaluateFormulaMutation')
}

/** 模板里的按钮标签（整个开标签文本） */
function buttonTags(): string[] {
  return Array.from(template.matchAll(/<(?:el-button|el-dropdown-item)\b[^>]*?>/g)).map((m) => m[0])
}

describe('R6 公式写动作在只读态禁用', () => {
  it('扫描口径自检：既能找到写动作 handler，也能找到模板按钮（分母非空）', () => {
    expect(templateEnd).toBeGreaterThan(0)
    expect(writeHandlers().length).toBeGreaterThanOrEqual(8)
    expect(buttonTags().length).toBeGreaterThanOrEqual(10)
    // 判据本身要能在源码里找到只读标志，否则下面的断言会因为改名而恒绿
    expect(dialogSource).toContain('const formulaReadOnly = computed(')
  })

  it('每个写动作按钮都绑 :disabled 且含 formulaReadOnly', () => {
    const tags = buttonTags()
    const checked: string[] = []
    const violations: string[] = []
    for (const name of writeHandlers()) {
      const own = tags.filter((t) => new RegExp(`@click(?:\\.stop)?="${name}\\b`).test(t))
      for (const tag of own) {
        checked.push(name)
        if (!/:disabled="[^"]*formulaReadOnly/.test(tag)) {
          violations.push(`${name}: ${tag.replace(/\s+/g, ' ').slice(0, 160)}`)
        }
      }
    }
    // 用户自定义页签已拆成独立组件：恢复预设 / 删除两个写按钮改扫子组件模板
    const userTab = readFileSync(USER_TAB, 'utf-8')
    const userButtons = Array.from(userTab.matchAll(/<el-button\b[^>]*?>/g)).map((m) => m[0])
    const userChecked = userButtons.filter((t) => t.includes("@click=\"$emit('restore-preset'") || t.includes("@click=\"$emit('delete'"))
    for (const tag of userChecked) {
      if (!/:disabled="[^"]*readOnly/.test(tag)) {
        violations.push(`FormulaUserFormulasTab: ${tag.replace(/\s+/g, ' ').slice(0, 160)}`)
      }
    }
    // 至少要真的检查到按钮（改造时实测 8 个；含子组件 2 个）
    expect(checked.length + userChecked.length, '一个写动作按钮都没扫到 ⇒ 扫描口径失效').toBeGreaterThanOrEqual(8)
    expect(violations, `以下写动作按钮在只读态仍可点：\n${violations.join('\n')}`).toEqual([])
  })

  it('只读态有文字说明，不是一排无解释的灰按钮', () => {
    expect(template).toContain('data-testid="fm-readonly-hint"')
    expect(template).toMatch(/v-if="formulaReadOnly"[\s\S]{0,200}fm-readonly-hint/)
  })
})

describe('R6 公式入口角色', () => {
  const entry = /\{\s*key:\s*'formula-global'[^}]*\}/.exec(
    readFileSync(LAYOUT, 'utf-8').replace(/\r\n/g, '\n'),
  )?.[0]

  it('菜单项存在且能解析出角色清单（分母非空）', () => {
    expect(entry, '找不到 formula-global 菜单项 ⇒ 判据失效').toBeTruthy()
    expect(entry).toContain('roles:')
  })

  it('会编制或复核公式的角色都能看到入口（含 eqcr）', () => {
    const roles = Array.from((entry || '').matchAll(/'([a-z_]+)'/g)).map((m) => m[1])
    const missing = MUST_SEE.filter((r) => !roles.includes(r))
    expect(missing, `这些角色看不到「全局公式」入口：${missing.join('、')}`).toEqual([])
  })

  it('角色清单里不得出现非系统角色（如 signing_partner 这种项目分派角色键）', () => {
    const roles = Array.from((entry || '').matchAll(/'([a-z_]+)'/g)).map((m) => m[1])
      .filter((r) => r !== 'formula-global' && r !== 'production')
    const unknown = roles.filter((r) => !USER_ROLES.includes(r))
    expect(unknown, `这些不是系统角色，写在菜单里永远匹配不到：${unknown.join('、')}`).toEqual([])
  })
})
