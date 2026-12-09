/**
 * D1 保存单一入口守卫（spec d1-formula-management-and-save-integrity-closure R3）
 *
 * 🔴 R3 之前 18 处页面各自 `PUT /checklist-responses`、不带版本：后台把调整带入审定表后，
 * 开着的旧页面再存一次就把它覆盖掉。现在所有写入经宿主写入队列 + 严格版本校验。
 * 本守卫钉住：
 * - D1 的页面 / composable 不再自己 PUT checklist-responses（唯一出口 useD1FormData）；
 * - 每个带私有保存防抖的文件都登记进切在线编辑前的屏障（registerPendingFlusher）；
 * - 页面统一经 `useD1Persistence()` 拿宿主写入口，宿主 provide 它；
 * - 导入 / 回滚后台改写后，宿主 reload（换数据 + 重挂页面）而不是只重读数据；
 * - 推送提示条只认本底稿、非试运行、D1 条目。
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const WP = resolve(__dirname, '../..')
const read = (rel: string) => readFileSync(join(WP, rel), 'utf-8')

const TAB_FILES = readdirSync(join(WP, 'd1')).filter((f) => f.endsWith('.vue')).map((f) => `d1/${f}`)
const COMPOSABLES = readdirSync(join(WP, 'composables'))
  .filter((f) => /^(useD1|d1)\w*\.ts$/.test(f))
  .map((f) => `composables/${f}`)
const HOST = 'GtD1NotesReceivable.vue'
const ALL = [...TAB_FILES, ...COMPOSABLES, HOST]

/** 回调里调了保存函数的私有防抖计时器（排除只清提示样式的计时器）。 */
const SAVE_TIMER = /(\w*[Tt]imer)\s*=\s*setTimeout\(\s*(?:async\s*)?\(\)\s*=>\s*\{?([\s\S]{0,400}?)\}?\s*,\s*\d+\s*\)/g
const SAVE_CALL = /\b(persist\w*|flush\w*|save\w*|saveImmediate)\(/

describe('D1 保存单一入口', () => {
  it('扫描到了 D1 源码（防守卫空转）', () => {
    expect(TAB_FILES.length).toBeGreaterThanOrEqual(18)
    expect(COMPOSABLES.length).toBeGreaterThanOrEqual(20)
  })

  it('只有 useD1FormData 发 checklist-responses 写请求', () => {
    const offenders = ALL.filter((rel) => rel !== 'composables/useD1FormData.ts').filter((rel) =>
      /\.(put|patch|post)\(\s*`\/api\/workpapers\/\$\{[^}]+\}\/checklist-responses/.test(read(rel)))
    expect(offenders).toEqual([])
    expect(read('composables/useD1FormData.ts')).toContain('createChecklistCasClient()')
  })

  it('每个带私有保存防抖的文件都登记了切在线编辑前的屏障', () => {
    const scanned: string[] = []
    const missing: string[] = []
    for (const rel of ALL) {
      const text = read(rel)
      const saving = [...text.matchAll(SAVE_TIMER)].filter((m) => SAVE_CALL.test(m[2]))
      if (saving.length === 0) continue
      scanned.push(rel)
      if (!/registerPendingFlusher\(|createChecklistWriteQueue/.test(text)) missing.push(rel)
    }
    // 分母自检：D1 至少有这些私有防抖（批 3b 盘点 16 处）
    expect(scanned.length).toBeGreaterThanOrEqual(16)
    expect(missing).toEqual([])
  })

  it('每个屏障 flusher 的计时器都有「无待存即返回」守卫并真的调保存', () => {
    for (const rel of COMPOSABLES) {
      const text = read(rel)
      for (const m of text.matchAll(/function (flushPending\w*)\(\): void \{([\s\S]*?)\n {2}\}/g)) {
        if (rel.endsWith('useD1EclCalc.ts')) continue // 两个计时器合在一个 flusher，下一条单独钉
        expect(m[2], `${rel} ${m[1]}`).toMatch(/if \(!\w+Timer\) return/)
        expect(m[2], `${rel} ${m[1]}`).toMatch(SAVE_CALL)
        expect(text, `${rel} ${m[1]}`).toContain(`registerPendingFlusher(${m[1]})`)
      }
    }
    const ecl = read('composables/useD1EclCalc.ts')
    expect(ecl).toContain('registerPendingFlusher(flushPendingSave)')
    expect(ecl).toContain('onScopeDispose(flushPendingSave)')
    // 两个区段在同一防抖窗口内改过都要存（原先只记最后一次的 section）
    expect(ecl).toContain('pendingRowSections.add(')
  })

  it('D1-1 审定表卸载时落库而不是丢弃挂起的修改', () => {
    const text = read('composables/useD1Adjudication.ts')
    const unmount = text.slice(text.indexOf('onBeforeUnmount(() => {'), text.indexOf('// ─── Return'))
    expect(unmount).toContain('flushPendingSave()')
  })

  it('页面经宿主写入口保存，宿主 provide 它', () => {
    const direct = TAB_FILES.filter((rel) => /saveImmediate|debouncedSave|saveWithDebounce/.test(read(rel)))
      .filter((rel) => !read(rel).includes('useD1Persistence()'))
    expect(direct).toEqual([])
    const host = read(HOST)
    expect(host).toContain('provide(D1_PERSISTENCE_KEY')
    expect(host).not.toMatch(/provide\('d1SaveImmediate'|provide\('d1SaveDebouncedText'/)
  })

  it('导入 / 版本回滚后宿主 reload（换数据 + 重挂），导入成功的页面都调它', () => {
    const host = read(HOST)
    expect(host).toMatch(/reloadFn:\s*async \(\) => \{\s*await reload\(\)\s*\}/)
    for (const rel of ['d1/D1TabDisclosure.vue', 'd1/D1TabEclCalc.vue', 'd1/D1TabVoucherCheck.vue',
      'd1/D1TabRelatedPartyCheck.vue', 'd1/D1TabPledgeCheck.vue', 'd1/D1TabInventoryCount.vue']) {
      expect(read(rel), rel).toMatch(/await reloadWorkpaperData(\?\.)?\(\)/)
    }
    expect(read('composables/useD1TabImportExport.ts')).toContain('await reloadWorkpaperData()')
  })

  it('推送提示条只认本底稿、非试运行、D1 条目，且只提示不静默替换', () => {
    const host = read(HOST)
    const sub = host.slice(host.indexOf("subscribeProjectEvent(props.projectId, 'formula.pushed'"), host.indexOf('async function loadLatest'))
    expect(sub).toContain('data.dry_run')
    expect(sub).toContain('data.wp_ids.includes(props.wpId)')
    expect(sub).toContain("startsWith('D1-')")
    expect(sub).not.toMatch(/reload\(|loadAll\(/)
    expect(host).toContain('_pushSub.close()')
  })
})
