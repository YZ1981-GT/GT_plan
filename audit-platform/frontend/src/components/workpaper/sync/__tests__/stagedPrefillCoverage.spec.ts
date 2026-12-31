/**
 * 「自动带入但还没保存」登记的结构守卫（spec page-4xx-and-open-without-write R4.4）。
 *
 * 打开底稿不写库之后，预填 / 回填 / 迁移只放内存。凡是这样暂存的宿主都要登记 `useStagedPrefill`，
 * 否则标题栏不提示、「保存带入的数据」也存不到它。判据：
 * ①清单里每个文件都调 `useStagedPrefill(`，且出现 `.mark()` 与 `.clear()`（暂存点登记、补存点清除）；
 * ②生产代码里登记 `useStagedPrefill(` 的文件必须在清单里（新增要有意识地加进来并写测试）。
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = resolve(__dirname, '../../../..')

const STAGED_HOSTS: readonly string[] = [
  'components/workpaper/GtF1Prepayment.vue',
  'components/workpaper/GtH1FixedAssets.vue',
  'components/workpaper/GtK1OtherReceivables.vue',
  'components/workpaper/composables/useB22AFormData.ts',
  'components/workpaper/composables/useB22BControlMatrix.ts',
  'components/workpaper/composables/useB50FormData.ts',
  'components/workpaper/composables/useD1EclCalc.ts',
  'components/workpaper/composables/useD4Adjudication.ts',
  'components/workpaper/composables/useF1Analysis.ts',
  'components/workpaper/composables/useG10Adjudication.ts',
  'components/workpaper/composables/useG11Adjudication.ts',
  'components/workpaper/composables/useG12Adjudication.ts',
  'components/workpaper/composables/useG12Disclosure.ts',
  'components/workpaper/composables/useG13Adjudication.ts',
  'components/workpaper/composables/useG13Disclosure.ts',
  'components/workpaper/composables/useG14Adjudication.ts',
  'components/workpaper/composables/useG14Disclosure.ts',
  'components/workpaper/composables/useG1DisclosureSoe.ts',
  'components/workpaper/composables/useG2DisclosureListed.ts',
  'components/workpaper/composables/useG2DisclosureSoe.ts',
  'components/workpaper/composables/useG8Adjudication.ts',
  'components/workpaper/composables/useG9Adjudication.ts',
  'components/workpaper/composables/useH10Adjudication.ts',
  'components/workpaper/composables/useH10Adjustment.ts',
  'components/workpaper/composables/useH1Adjudication.ts',
  'components/workpaper/composables/useH1DepreciationAlloc.ts',
  'components/workpaper/composables/useH8DepreciationAlloc.ts',
  'components/workpaper/composables/useI1AmortizationAlloc.ts',
  'components/workpaper/composables/useI3Disclosure.ts',
  'components/workpaper/composables/useK10Adjudication.ts',
  'components/workpaper/composables/useK11Adjudication.ts',
  'components/workpaper/composables/useK12Adjudication.ts',
  'components/workpaper/composables/useK13Adjudication.ts',
  'components/workpaper/composables/useK1Adjudication.ts',
  'components/workpaper/composables/useK1DisclosureListed.ts',
  'components/workpaper/composables/useK1DisclosureSoe.ts',
  'components/workpaper/composables/useK2Adjudication.ts',
  'components/workpaper/composables/useK7Adjudication.ts',
  'components/workpaper/composables/useK8Adjudication.ts',
  'components/workpaper/composables/useK9Adjudication.ts',
  'components/workpaper/composables/useN4Adjudication.ts',
  'components/workpaper/g6-other-bond-investment-main/core/G6TabDisclosureSOE.vue',
  'components/workpaper/k1/impairment/K1TabBadDebtCalc.vue',
  'components/workpaper/k12/core/K12TabDisclosureListed.vue',
  'components/workpaper/k12/core/K12TabDisclosureSoe.vue',
  'components/workpaper/k13/core/K13TabDisclosureListed.vue',
  'components/workpaper/k13/core/K13TabDisclosureSoe.vue',
  'components/workpaper/k3/core/K3TabAdjudication.vue',
  'composables/useCControlTestData.ts',
]

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry)
    if (statSync(p).isDirectory()) {
      if (entry === '__tests__' || entry === 'node_modules') continue
      walk(p, out)
    } else if (/\.(ts|vue)$/.test(entry) && !/\.spec\.ts$/.test(entry)) {
      out.push(p)
    }
  }
  return out
}

/** 去掉注释，免得注释里写的 `.mark()` 冒充调用 */
function code(rel: string): string {
  return readFileSync(join(SRC, rel), 'utf-8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
}

describe('stagedPrefill 登记覆盖', () => {
  it('清单无重复、文件都存在', () => {
    expect(new Set(STAGED_HOSTS).size).toBe(STAGED_HOSTS.length)
    expect(STAGED_HOSTS.length).toBeGreaterThan(40)
  })

  it('清单里每个宿主都登记，并在暂存点 mark、补存点 clear', () => {
    const bad = STAGED_HOSTS.filter((rel) => {
      const text = code(rel)
      return !text.includes('useStagedPrefill(') || !/\.mark\(\)/.test(text) || !/\.clear\(\)/.test(text)
    })
    expect(bad, `以下宿主登记不完整：${bad.join(', ')}`).toEqual([])
  })

  it('生产代码里登记 useStagedPrefill 的文件都在清单里', () => {
    const found = walk(SRC)
      .map((p) => relative(SRC, p).split('\\').join('/'))
      .filter((rel) => rel !== 'components/workpaper/sync/stagedPrefill.ts')
      .filter((rel) => code(rel).includes('useStagedPrefill('))
      .sort()
    expect(found).toEqual([...STAGED_HOSTS].sort())
  })

  it('自检：注释里的 mark / clear 不算', () => {
    const fake = '/* staged.mark() */\n// staged.clear()\nconst x = 1'
    const stripped = fake.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1')
    expect(/\.mark\(\)/.test(stripped) || /\.clear\(\)/.test(stripped)).toBe(false)
  })
})
