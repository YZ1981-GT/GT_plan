/**
 * 只发不收事件守卫（frontend-type-debt-zero 任务 33）。
 *
 * 扫描口径与 tmp_type_debt/event_scan.py 相同：非测试源码里 `eventBus.emit('名字')` 的名字，
 * 减去生产代码里的订阅（eventBus.on/once、useEventBus 系、['名字', handler] 数组、映射对象键）。
 * emit 无订阅 = 用户动作没有可感知效果或提示误导，复盘一次查出 33 个。只减不增：
 * - 孤儿名单棘轮（现为空 = 0 孤儿）：接通或删除后名单不变；新造死 emit 会打红；
 * - 桥接集合里的 emit 即使 eventBus 侧暂无订阅也算有消费方（window 监听方经 crossWpEventBridge 可达）。
 * 订阅方可能按别的写法存在，误报时把它加进 SUBSCRIPTION_HINTS（写明在哪订阅），不许把事件名加进棘轮掩盖。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { BRIDGED_EVENTS } from '@/utils/crossWpEventBridge'

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), '../..')

/** 12-27 甄别后允许存留的「只发不收」事件（每个都有核实结论，新增须写进结论） */
const ORPHAN_RATCHET: Record<string, string> = {}

/** 名字出现在这些行附近即视为有订阅（覆盖映射对象、间接订阅等扫描盲区） */
const SUBSCRIPTION_HINTS: Array<{ event: string; pattern: RegExp; where: string }> = []

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) {
      if (name !== '__tests__' && name !== 'node_modules') sourceFiles(p, out)
    } else if (/\.(ts|vue)$/.test(name) && !/\.(spec|test)\.ts$/.test(name)) {
      out.push(p)
    }
  }
  return out
}

function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
}

describe('只发不收事件（emit 无订阅即打红）', () => {
  it('孤儿事件名单不超过棘轮', () => {
    const emits: Record<string, Set<string>> = {}
    const subscriptions = new Set<string>()
    const arrayStyle = /\[\s*['"]([\w:.-]+)['"]\s*,\s*(?:\(|[A-Za-z_$][\w$]*\s*[,.)])/g
    for (const file of sourceFiles(SRC)) {
      const t = stripComments(readFileSync(file, 'utf-8'))
      const rel = relative(SRC, file).replace(/\\/g, '/')
      for (const m of t.matchAll(/eventBus\.emit\(\s*['"]([\w:.-]+)['"]/g)) {
        (emits[m[1]] ??= new Set()).add(rel)
      }
      for (const m of t.matchAll(/(?:eventBus\.(?:on|once)|useEventBus\w*|onBusEvent|subscribe\w*)\(\s*['"]([\w:.-]+)['"]/g)) {
        subscriptions.add(m[1])
      }
      if (/eventBus/.test(t)) {
        for (const m of t.matchAll(arrayStyle)) subscriptions.add(m[1])
      }
      // 映射对象键：'事件名': (… 或 '事件名': 函数名 / 箭头
      for (const m of t.matchAll(/['"]([\w:.-]+)['"]\s*:\s*(?:\(\)|\(|[A-Za-z_$][\w$]*\s*(?:[,}=>]))/g)) {
        subscriptions.add(m[1])
      }
    }
    const orphans = Object.keys(emits)
      .filter((e) => !subscriptions.has(e) && !BRIDGED_EVENTS.has(e))
      .filter((e) => !SUBSCRIPTION_HINTS.some((h) => h.event === e))
      .sort()
    const unexpected = orphans.filter((e) => !(e in ORPHAN_RATCHET))
    expect(unexpected, `新出现的只发不收事件：${unexpected.join('、')}（接通订阅或删 emit，别加进棘轮）`).toEqual([])
    const stale = Object.keys(ORPHAN_RATCHET).filter((e) => !orphans.includes(e))
    expect(stale, `棘轮里的事件已接通或已删除，去掉条目：${stale.join('、')}`).toEqual([])
  })
})
