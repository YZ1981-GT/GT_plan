/**
 * reviewSenderRole.spec.ts — 系统角色 → 复核对话角色的唯一映射
 *
 * 缺陷（frontend-type-debt-zero 任务 26）：S3/S4/S5/S6/S12/S13/S14/S15/S20/S21 十个宿主把系统角色
 * （`auditor` / `admin` …）原样强转当复核角色传给 GtReviewDialog；对话框只认中文角色，
 * 可写判断恒假 ⇒ 输入框永不显示。另有 6 份各写各的映射，admin 与后端不一致（前端审计助理、后端业务合伙人）。
 */
import { describe, it, expect } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import { SYSTEM_ROLE_TO_SENDER_ROLE, senderRoleOf, getRolePermissions, reviewUserOf, canWriteReview } from '../useReviewDialog'

const SRC = path.resolve(__dirname, '../..')

function findRepoRoot(from: string): string {
  let dir = from
  for (let i = 0; i < 12; i++) {
    if (fs.existsSync(path.join(dir, 'backend', 'app', 'routers', 'review_dialog.py'))) return dir
    const parent = path.dirname(dir)
    if (parent === dir) break
    dir = parent
  }
  throw new Error(`未能定位仓库根（从 ${from}）`)
}

/** 后端 `_ROLE_MAP = { ... }` 的键值对 */
function backendRoleMap(): Record<string, string> {
  const py = fs.readFileSync(path.join(findRepoRoot(__dirname), 'backend/app/routers/review_dialog.py'), 'utf-8')
  const m = /^_ROLE_MAP\s*=\s*\{([\s\S]*?)\n\}/m.exec(py)
  expect(m, '未解析出 review_dialog._ROLE_MAP').toBeTruthy()
  const pairs = [...m![1].matchAll(/"([^"]+)"\s*:\s*"([^"]+)"/g)].map((x) => [x[1], x[2]] as const)
  expect(pairs.length, '_ROLE_MAP 抽取为空').toBeGreaterThan(3)
  return Object.fromEntries(pairs)
}

function productionFiles(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) {
      if (e.name !== '__tests__' && e.name !== 'node_modules') productionFiles(p, out)
    } else if (/\.(ts|vue)$/.test(e.name) && !/\.(spec|test)\.ts$/.test(e.name)) out.push(p)
  }
  return out
}

describe('senderRoleOf', () => {
  it('与后端 _ROLE_MAP 同一张表（消息 sender_role 由后端按它写入）', () => {
    expect({ ...SYSTEM_ROLE_TO_SENDER_ROLE }).toEqual(backendRoleMap())
  })

  it('认不出的角色（含原型上的键）按审计助理，与后端回退一致', () => {
    for (const r of ['readonly', 'unknown', '', null, undefined, 'valueOf', 'constructor']) {
      expect(senderRoleOf(r), String(r)).toBe('审计助理')
    }
  })

  it('平台真实存在的系统角色：编制 / 管理类可写，质控与 EQCR 只读', () => {
    for (const r of ['auditor', 'admin', 'manager', 'partner']) {
      expect(getRolePermissions(senderRoleOf(r)).canWrite, r).toBe(true)
    }
    for (const r of ['qc', 'eqcr']) {
      expect(getRolePermissions(senderRoleOf(r))).toEqual({ canWrite: false, canRead: true })
    }
  })
})

describe('reviewUserOf / canWriteReview', () => {
  it('登录用户 → 复核当前用户：姓名优先全名，系统只读账号带 readOnly 且不能发消息', () => {
    const auditor = reviewUserOf({ id: 'u1', full_name: '张三', username: 'zs', role: 'auditor' })
    expect(auditor).toEqual({ id: 'u1', name: '张三', role: '审计助理', readOnly: false })
    expect(canWriteReview(auditor)).toBe(true)

    const ro = reviewUserOf({ id: 'u2', username: 'viewer', role: 'readonly' })
    expect(ro).toMatchObject({ name: 'viewer', role: '审计助理', readOnly: true })
    expect(canWriteReview(ro), '只读账号不能发复核消息（后端同样 403）').toBe(false)

    expect(canWriteReview(reviewUserOf({ id: 'u3', role: 'eqcr' }))).toBe(false)
    expect(reviewUserOf(null)).toEqual({ id: '', name: '当前用户', role: '审计助理', readOnly: false })
  })
})

describe('复核角色只经 senderRoleOf 得到', () => {
  const files = productionFiles(SRC)

  it('扫描面非空（防扫描失效假绿）', () => {
    expect(files.length).toBeGreaterThan(1000)
  })

  it('没有把系统角色原样塞进 currentUser.role 的写法', () => {
    const bad = files.filter((f) => /\brole:\s*\(?\s*(?:authStore\.|auth\.)?user\?\.role\b/.test(fs.readFileSync(f, 'utf-8')))
    expect(bad.map((f) => path.relative(SRC, f))).toEqual([])
  })

  it('不再有各写各的 mapUserRole 拷贝', () => {
    const copies = files.filter((f) => /function\s+mapUserRole\b/.test(fs.readFileSync(f, 'utf-8')))
    expect(copies.map((f) => path.relative(SRC, f))).toEqual([])
  })
})
