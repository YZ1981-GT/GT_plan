/** 前后端双侧夹具 spec 共用：从 spec 所在目录向上找仓库根（双哨兵：后端关联模块 + 前端 package.json）。 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

export function repoRoot(start: string): string {
  let dir = start
  for (let i = 0; i < 12; i += 1) {
    try {
      readFileSync(resolve(dir, 'backend/app/services/formula_hub/table_linkage.py'))
      readFileSync(resolve(dir, 'audit-platform/frontend/package.json'))
      return dir
    } catch {
      dir = resolve(dir, '..')
    }
  }
  throw new Error('定位不到仓库根（双哨兵均未命中）')
}
