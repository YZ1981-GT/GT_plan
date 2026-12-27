/**
 * 版本链接线守卫。
 *
 * 缺陷（B22A / B22B 控制矩阵 / B22B 缺陷评价 / B22C）：
 * - `useWorkpaperVersionToolbar(wpIdRef)` 直接传了 Ref，函数按 `{ wpId, projectId }` 解构，两个字段都是 undefined，
 *   保存后的自动快照每次都在 try 里静默失败；
 * - `<GtWpVersionTrail :wp-id>` 传了不存在的 prop，版本抽屉的 workpaperId / projectId 都是 undefined，
 *   请求地址成了 /api/projects/undefined/workpapers/undefined/versions。
 * 这里扫全部 src 下的 .vue，钉住调用形态。
 */
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = path.resolve(__dirname, '..', '..', '..')

function vueFiles(dir: string): string[] {
  const out: string[] = []
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    if (ent.name === 'node_modules' || ent.name.startsWith('.')) continue
    const p = path.join(dir, ent.name)
    if (ent.isDirectory()) out.push(...vueFiles(p))
    else if (ent.name.endsWith('.vue')) out.push(p)
  }
  return out
}

const FILES = vueFiles(SRC).map((f) => ({ rel: path.relative(SRC, f).replace(/\\/g, '/'), src: fs.readFileSync(f, 'utf-8') }))

describe('版本链接线', () => {
  it('能扫到 B22 四个组件（防止路径算错后空跑）', () => {
    const names = FILES.map((f) => f.rel)
    for (const n of ['GtB22AControlMatrix.vue', 'GtB22BControlMatrix.vue', 'GtB22BDeficiencyEvaluation.vue', 'GtB22CDesignEffectiveness.vue']) {
      expect(names).toContain(`components/workpaper/${n}`)
    }
  })

  it('useWorkpaperVersionToolbar 一律传 { wpId, projectId } 对象', () => {
    const bad: string[] = []
    for (const { rel, src } of FILES) {
      // 只认赋值处的真实调用（文件头注释里有「useWorkpaperVersionToolbar(autoSnapshot)」这类说明文字）
      for (const m of src.matchAll(/=\s*useWorkpaperVersionToolbar\(\s*([^\s)])/g)) {
        if (m[1] !== '{') bad.push(rel)
      }
    }
    expect(bad).toEqual([])
  })

  it('GtWpVersionTrail 一律传 workpaper-id 与 project-id，不传不存在的 wp-id', () => {
    const bad: string[] = []
    for (const { rel, src } of FILES) {
      for (const m of src.replace(/<!--[\s\S]*?-->/g, '').matchAll(/<GtWpVersionTrail\b([\s\S]*?)\/?>/g)) {
        const attrs = m[1]
        if (/(^|\s):?wp-id=/.test(attrs) || !/:?workpaper-id=/.test(attrs) || !/:?project-id=/.test(attrs)) {
          bad.push(rel)
        }
      }
    }
    expect(bad).toEqual([])
  })
})
