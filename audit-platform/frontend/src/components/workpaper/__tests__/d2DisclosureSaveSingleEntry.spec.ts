/**
 * D2 附注披露页保存单一入口守卫（承接 spec d1-formula-management-and-save-integrity-closure R3 的范式）
 *
 * 🔴 收口前 `D2DisclosureNoteBody.vue` 是 D2 唯一的裸写入口：本页私有 2 秒防抖 + `http.put`
 *    （不带 CAS 版本）+ `catch {}` 静默吞错。后果与 D1 当年抓到的 F8/F9 同型：
 *    后台（已审批调整带入 / 公式推送）改过条目后，本页再保存就整表 LWW 覆盖，
 *    用户既看不到失败、也不知道值被冲掉了。
 *
 * 本守卫钉住四件事（改回去就红）：
 * 1. D2 的披露页与 composable 不再自己发 checklist-responses 写请求（唯一出口是宿主的
 *    `D2_SAVE_ITEMS_KEY` → `useD2FormData` → `useChecklistPersistence` 的 strict CAS）；
 * 2. 私有防抖登记进切「在线编辑」前的屏障（`registerPendingFlusher`）且卸载时落库；
 * 3. 保存失败不静默：宿写入层给提示（网络类 ElMessage / 确定性拒绝进冲突横幅）；
 * 4. 导入成功后走宿主 reload（换数据 + 重挂），不再自己 GET + 部分 set 让页面停在旧值。
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const WP = resolve(__dirname, '..')
const read = (rel: string) => readFileSync(join(WP, rel), 'utf-8')

/**
 * 剔掉注释后的源码：判据一律在**代码**上断言。
 * 🔴 不剔注释会假绿 —— 把 `registerPendingFlusher(...)` / `provide('reloadWorkpaperData', ...)`
 * 整行注释掉，`toContain` 照样在注释里命中（本轮变异实测 3 条这样存活）。
 */
const stripComments = (src: string): string =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^[ \t]*\/\/[^\n]*/gm, '')

const BODY = 'd2/D2DisclosureNoteBody.vue'
const HOST = 'GtD2AccountsReceivable.vue'
const FORM_DATA = 'composables/useD2FormData.ts'
const PERSISTENCE = 'composables/useD2DisclosureNote.ts'

/** 直连 checklist-responses 的写请求：模板串 / 字符串拼接 / fetch / axios 实例都算 */
const DIRECT_WRITE = [
  /\.(put|patch|post)\(\s*[`'"]\/api\/workpapers\//,
  /\bfetch\s*\(\s*[`'"][^`'"]*checklist-responses/,
  /method:\s*'(PUT|PATCH|POST)'/i,
]

describe('D2 附注披露页保存单一入口', () => {
  it('披露页与 composable 不再自己发 checklist-responses 写请求', () => {
    for (const rel of [BODY, PERSISTENCE]) {
      const code = stripComments(read(rel))
      for (const pattern of DIRECT_WRITE) {
        expect(code, `${rel} 命中 ${pattern}`).not.toMatch(pattern)
      }
    }
  })

  it('披露页整页不出现任何网络调用（写只能经宿主注入的写入口）', () => {
    // 正向判据：本页连读都不该自己做（导入后走宿主 reload）。出现 http/fetch/axios 就是缺陷。
    const code = stripComments(read(BODY))
    const offenders = [...code.matchAll(/\b(?:http|fetch|axios)\s*[.(]/g)].map((m) => m[0])
    expect(offenders, '披露页不得直连网络：写走宿主 D2_SAVE_ITEMS_KEY，导入后走宿主 reloadWorkpaperData')
      .toEqual([])
  })

  it('披露页的写出口是宿主 provide 的 D2_SAVE_ITEMS_KEY', () => {
    const code = stripComments(read(BODY))
    expect(code).toContain('D2_SAVE_ITEMS_KEY')
    expect(code).toMatch(/inject<D2SaveItemsFn \| undefined>\(D2_SAVE_ITEMS_KEY/)
    expect(code).toContain('await hostSave(items)')
    // 宿主的写入口内部走 strict CAS
    expect(stripComments(read(HOST))).toContain('provide(D2_SAVE_ITEMS_KEY, d2SaveItems)')
    expect(read(FORM_DATA)).toContain('useChecklistPersistence')
  })

  it('私有防抖登记进屏障且卸载时落库（2 秒内切表 / 切在线编辑不丢改动）', () => {
    const code = stripComments(read(BODY))
    expect(code).toContain('registerPendingFlusher(flushPendingDisclosureSave)')
    expect(code).toContain('onBeforeUnmount(flushPendingDisclosureSave)')
    // flusher 有「无待存即返回」守卫，且真的调了保存
    const flusher = code.slice(
      code.indexOf('function flushPendingDisclosureSave'),
      code.indexOf('registerPendingFlusher('),
    )
    expect(flusher).toMatch(/if \(!pending\.value\.length\) return/)
    expect(flusher).toContain('debouncedSave()')
  })

  it('保存失败不静默：宿主写入层给可见提示', () => {
    const body = read(BODY)
    // 本页 catch 里不得再是空实现（原先是「静默：数据已写入…下次编辑会重试」）
    const catchBlock = body.slice(body.indexOf('await hostSave(items)'))
    expect(catchBlock.slice(0, 400)).not.toMatch(/catch\s*\{\s*\}/)
    const formData = read(FORM_DATA)
    expect(formData).toMatch(/status === 409 \|\| status === 428/)
    expect(formData).toContain('ElMessage.warning')
    expect(formData).toContain('ElMessage.error')
  })

  it('导入成功后走宿主 reload（换数据 + 重挂），不再自己 GET + 部分 set', () => {
    const code = stripComments(read(BODY))
    expect(code).toMatch(/inject<\(\(\) => Promise<void> \| void\) \| null>\('reloadWorkpaperData'/)
    expect(code).toContain('await reloadHost()')
    // 宿主要真的 provide 它（注释掉不算），否则子页只会静默走 rehydrate 分支
    expect(stripComments(read(HOST))).toContain("provide('reloadWorkpaperData'")
  })

  it('分母自检：扫描到了披露页源码（防路径写错导致守卫空转）', () => {
    expect(read(BODY)).toContain('useD2DisclosureNote')
    expect(read(BODY)).toContain('D2-disc-')
  })
})