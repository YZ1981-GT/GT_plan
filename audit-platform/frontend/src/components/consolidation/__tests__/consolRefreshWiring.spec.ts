/**
 * 合并附注节点级刷新编排源码守卫（spec consol-note-node-refresh-and-formula-orchestration §六）。
 *
 * 不挂载 Vue 组件：直接读源码断言关键模式。
 * 刷新追踪逻辑已抽到 useConsolRefreshTracking composable，此处同时读两个文件。
 */
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

const ROOT = path.resolve(__dirname, '../../../')
const read = (rel: string) => fs.readFileSync(path.join(ROOT, rel), 'utf-8')

const index = read('views/ConsolidationIndex.vue')
const noteTab = read('components/consolidation/ConsolNoteTab.vue')
const tracking = read('components/consolidation/composables/useConsolRefreshTracking.ts')
const contentLoaders = read('components/consolidation/composables/useConsolContentLoaders.ts')

// ─── 一键刷新上下文冻结与校验 ──────────────────────────────────────────────

describe('一键刷新上下文冻结与校验（需求 6.1 / 设计 §六）', () => {
  it('项目看板带 autoRefresh=1 进入时自动触发一次刷新并清掉参数', () => {
    expect(index).toContain("route.query.autoRefresh === '1'")
    expect(index).toContain('void onRefreshAll()')
    expect(index).toContain('void router.replace({ path: route.path, query: rest })')
  })

  it('onRefreshAll 在 POST 前调用 captureRefreshContext', () => {
    const fn = index.slice(index.indexOf('async function onRefreshAll()'), index.indexOf('async function onRefreshAll()') + 2000)
    const capturePos = fn.indexOf('captureRefreshContext()')
    const postPos = fn.indexOf('api.post(P_consol.refreshAll(')
    expect(capturePos).toBeGreaterThan(-1)
    expect(postPos).toBeGreaterThan(-1)
    expect(capturePos).toBeLessThan(postPos)
  })

  it('onRefreshAll 将入队回执状态传给刷新追踪', () => {
    expect(index).toContain('refreshTracking.start(jobId, context, res.status)')
  })

  it('composable start 初始化 tree 和 note 状态为 pending', () => {
    const fn = tracking.slice(tracking.indexOf('function start('), tracking.indexOf('function start(') + 500)
    expect(fn).toContain("state.tree = 'pending'")
    expect(fn).toContain("state.note = 'pending'")
  })

  it('onRefreshAll 校验后端返回的 project_id/year', () => {
    const fn = index.slice(index.indexOf('async function onRefreshAll()'), index.indexOf('async function onRefreshAll()') + 2500)
    expect(fn).toContain('resPid')
    expect(fn).toContain('resYear')
  })
})

// ─── SSE/轮询严格过滤 ──────────────────────────────────────────────────────

describe('SSE/轮询严格过滤（需求决策）', () => {
  it('SSE handler 严格匹配 job_id、project_id、year', () => {
    expect(tracking).toContain('!data.job_id || data.job_id !== jobId')
    expect(tracking).toContain('String(data.project_id) !== context.projectId')
    expect(tracking).toContain('Number(data.year) !== context.year')
  })

  it('轮询使用冻结上下文', () => {
    expect(tracking).toContain('P_consol.refreshStatus(context.projectId, context.year, jobId)')
  })

  it('SSE 完成事件提取 steps_completed', () => {
    expect(tracking).toContain('data.steps_completed')
  })
})

// ─── 附注完成以持久化 GET 为证据 ────────────────────────────────────────────

describe('附注完成以持久化 GET 为证据（ADR-CNFO-002）', () => {
  it('finish 内调用 reloadNoteForRefresh 而非只刷新目录', () => {
    expect(tracking).toContain('reloadNoteForRefresh(noteContext)')
    expect(tracking).not.toContain('loadConsolNoteTree(true)')
  })

  it('notes 不在 steps_completed 时标记 note failed', () => {
    expect(tracking).toContain("!steps.includes('notes')")
    expect(tracking).toContain("state.note = 'failed'")
    expect(tracking).toContain("state.noteReason = '附注步骤未完成'")
  })

  it('附注重读 done 才标 note.done；failed 保留原因', () => {
    expect(tracking).toContain("noteResult?.status === 'done'")
    expect(tracking).toContain("state.note = 'done'")
    expect(tracking).toContain("state.note = 'failed'")
    expect(tracking).toContain('state.noteReason')
  })

  it('tree 完成独立于 note 完成', () => {
    expect(tracking).toContain("steps.includes('tree')")
  })
})

// ─── stale 快捷入口 ────────────────────────────────────────────────────────

describe('stale 快捷入口真正调用 API（需求 6.5）', () => {
  it('onReaggregateNow 是 async 并调用 onReaggregateNotes', () => {
    expect(index).toContain('async function onReaggregateNow()')
    const fn = index.slice(index.indexOf('async function onReaggregateNow()'), index.indexOf('async function onReaggregateNow()') + 500)
    expect(fn).toContain('await onReaggregateNotes()')
  })

  it('onReaggregateNotes 传完整 body 并等待附注重读', () => {
    const fn = index.slice(index.indexOf('async function onReaggregateNotes()'), index.indexOf('async function onReaggregateNotes()') + 3000)
    expect(fn).toContain('captureRefreshContext()')
    expect(fn).toContain('section_ids:')
    expect(fn).toContain('node_key: context.nodeKey')
    expect(fn).toContain('standard: consolNoteTemplateType.value')
    expect(fn).toContain('reloadNoteForRefresh(context)')
    expect(fn).toContain("noteResult?.status === 'done'")
    expect(fn).toContain('consolStale.value = false')
  })

  it('consolStale 只在 done 之后清', () => {
    const fn = index.slice(index.indexOf('async function onReaggregateNotes()'), index.indexOf('async function onReaggregateNotes()') + 3000)
    const stalePos = fn.indexOf('consolStale.value = false')
    const doneCheck = fn.indexOf("noteResult?.status === 'done'")
    expect(stalePos).toBeGreaterThan(doneCheck)
  })
})

// ─── 导航路径 ──────────────────────────────────────────────────────────────

describe('导航路径重读当前章节', () => {
  it('树节点点击经 setCurrentNode 统一切换，附注页重读当前章节（spec consol-autotree-linkage-closure R7）', () => {
    const click = index.slice(index.indexOf('function onTreeNodeClick(data: ConsolTreeNode)'), index.indexOf('function onTreeNodeClick(data: ConsolTreeNode)') + 400)
    expect(click).toContain('setCurrentNode(data)')
    // 差额户不再自动弹出分录抽屉（R7.2）
    expect(click).not.toContain('openElimPanel(')
    const start = index.indexOf('async function reloadCurrentNodeContent(')
    const fn = index.slice(start, index.indexOf('\n}', start))
    expect(fn).toContain('await nextTick()')
    expect(fn).toContain('await consolNoteTabRef.value?.onNoteNodeClick?.(noteSection)')
  })

  it('onConsolRefreshEntity notes 类型重读当前章节', () => {
    const fn = index.slice(index.indexOf('function onConsolRefreshEntity('), index.indexOf('function onConsolRefreshEntity(') + 2000)
    expect(fn).toContain("types.includes('notes')")
    expect(fn).toContain('await consolNoteTabRef.value?.onNoteNodeClick?.(noteSection)')
  })

  it('onConsolCatalogSelect refresh-note 使用 sectionId 重读', () => {
    const fn = index.slice(index.indexOf("data.type === 'refresh-note'"), index.indexOf("data.type === 'refresh-note'") + 400)
    expect(fn).toContain('onNoteNodeClick({ section_id: data.sectionId')
  })

  it('refresh-all 刷新目录后也重读当前章节', () => {
    const fn = index.slice(index.indexOf("data.type === 'refresh-all'"), index.indexOf("data.type === 'refresh-all'") + 500)
    expect(fn).toContain('await loadConsolNoteTree()')
    expect(fn).toContain('consolNoteTabRef.value?.onNoteNodeClick({ section_id: section.section_id')
  })
})

// ─── ConsolNoteTab 持久化重读错误判定 ──────────────────────────────────────

describe('ConsolNoteTab 持久化重读错误判定（需求 6.4）', () => {
  it('reloadCurrentSectionAfterRefresh 检查 hasApiFailure', () => {
    const fn = noteTab.slice(noteTab.indexOf('async function reloadCurrentSectionAfterRefresh'), noteTab.indexOf('async function reloadCurrentSectionAfterRefresh') + 2000)
    expect(fn).toContain('hasApiFailure(saved)')
  })

  it('PersistedNotePayload 已删除', () => {
    expect(noteTab).not.toContain('interface PersistedNotePayload')
  })

  it('onNoteNodeClick 对持久化 GET 也检查 hasApiFailure', () => {
    // 取整个 onNoteNodeClick 函数体（到下一个 `function switchToFourCol` 边界），而非固定 3000 字窗口：
    // CP-05 在函数顶部新增了脏状态确认门控与身份校验，函数体变长，固定窗口会漏掉第二个检查。
    const start = noteTab.indexOf('async function onNoteNodeClick')
    const end = noteTab.indexOf('function switchToFourCol', start)
    const fn = noteTab.slice(start, end > start ? end : start + 8000)
    const checks = fn.match(/hasApiFailure\(/g) || []
    expect(checks.length).toBeGreaterThanOrEqual(2)
  })
})

// ─── isRefreshBaseContextCurrent ────────────────────────────────────────────

describe('isRefreshBaseContextCurrent 比较完整上下文', () => {
  it('包含项目、年度、节点与用户导航代际', () => {
    const fn = index.slice(index.indexOf('function isRefreshBaseContextCurrent('), index.indexOf('function isRefreshBaseContextCurrent(') + 500)
    expect(fn).toContain('isRefreshScopeCurrent(context)')
    expect(fn).toContain('currentEntityNodeKey.value === context.nodeKey')
    expect(fn).toContain('context.navigationEpoch === userNavigationEpoch')
  })
})

// ─── SSE async handler 防 unhandled rejection ──────────────────────────────

describe('SSE async handler 防 unhandled rejection', () => {
  it('composable SSE completed/error 的 finish 调用带 .catch', () => {
    const startFn = tracking.slice(tracking.indexOf('function start('))
    expect(startFn).toContain('.catch(() => {})')
  })
})

// ─── loadGroupTree 返回 Promise<boolean> ─────────────────────────────────

describe('loadGroupTree 返回 Promise<boolean>', () => {
  it('成功返回 true、失败返回 false', () => {
    const fn = index.slice(index.indexOf('async function loadGroupTree('), index.indexOf('async function loadGroupTree(') + 3200)
    expect(fn).toContain('Promise<boolean>')
    expect(fn).toContain('return true')
    expect(fn).toContain('return false')
  })

  it('composable finish 用 loadGroupTree 返回值判定树状态', () => {
    expect(tracking).toContain('treeOk = await deps.loadGroupTree()')
    expect(tracking).toContain("state.treeReason = '企业树加载或切换未完成'")
  })
})

// ─── 补重读当前章节 ────────────────────────────────────────────────────────

describe('fresh 节点上的章节恢复', () => {
  it('finish 用当前 fresh nodeKey 与原章节组合重读', () => {
    expect(tracking).toContain('captureRefreshContext()')
    expect(tracking).toContain('sectionId: context.sectionId || currentCtx.sectionId')
    expect(tracking).toContain('reloadNoteForRefresh(noteContext)')
  })

  it('用户导航代际变化时不把旧章节套到新导航', () => {
    expect(tracking).toContain('currentCtx?.navigationEpoch === context.navigationEpoch')
    expect(tracking).toContain('navigationEpoch: context.navigationEpoch')
  })
})

// ─── steps_skipped 精确区分 ────────────────────────────────────────────────

describe('steps_skipped 精确区分跳过与成功', () => {
  it('finish 接收 stepsSkipped 参数', () => {
    expect(tracking).toContain('stepsSkipped: string[] | undefined')
  })

  it('notes 在 skipped 里时标 skipped', () => {
    expect(tracking).toContain("skipped.includes('notes')")
    expect(tracking).toContain('V2 未启用')
  })

  it('notes 既不在 completed 也不在 skipped 时标 failed', () => {
    expect(tracking).toContain("!steps.includes('notes')")
    expect(tracking).toContain("state.note = 'failed'")
    expect(tracking).toContain("state.noteReason = '附注步骤未完成'")
  })
})

// ─── SSE 总线 async handler 感知 ────────────────────────────────────────────

describe('SSE 总线 async handler 感知', () => {
  const sseSource = read('services/sse/projectEventStream.ts')

  it('_fanout 对 async handler 的 Promise 做 .catch', () => {
    const fanout = sseSource.slice(sseSource.indexOf('function _fanout('), sseSource.indexOf('function _fanout(') + 800)
    expect(fanout).toContain('.catch')
    expect(fanout).toContain('async handler error')
  })

  it('同步 handler 抛错仍被 try/catch 捕获', () => {
    const fanout = sseSource.slice(sseSource.indexOf('function _fanout('), sseSource.indexOf('function _fanout(') + 800)
    expect(fanout).toContain('try {')
    expect(fanout).toContain('} catch (e) {')
  })
})

// ─── composable 架构守卫 ────────────────────────────────────────────────────

describe('刷新追踪已抽成 composable', () => {
  it('ConsolidationIndex 导入 useConsolRefreshTracking', () => {
    expect(index).toContain('useConsolRefreshTracking')
    expect(index).toContain('refreshTracking.start(')
    expect(index).toContain('refreshTracking.stop')
  })

  it('合并页展示本次刷新摘要和执行明细', () => {
    expect(index).toContain('receipt: refreshReceipt')
    expect(index).toContain('refreshReceipt.summary')
    expect(index).toContain('refreshReceipt.details')
  })

  it('ConsolidationIndex 不再内联 _startRefreshTracking', () => {
    expect(index).not.toContain('function _startRefreshTracking(')
    expect(index).not.toContain('function _stopRefreshTracking(')
  })
})


describe('重新汇总完成摘要接线', () => {
  it('合并总览只消费 reaggregateSummary，不读取旧 result.errors', () => {
    const start = index.indexOf('async function onReaggregateCompleted')
    const end = index.indexOf('\n}', start)
    const fn = index.slice(start, end > start ? end : start + 1800)
    expect(fn).toContain('reaggregateSummary(result)')
    expect(fn).not.toContain('result.errors')
  })
})


describe('树与内容刷新顺序及 scope 隔离（CAFC 2.4）', () => {
  it('完成编排先提交企业树，再按 fresh nodeKey 等待报表重读', () => {
    const finish = tracking.slice(tracking.indexOf('async function finish('), tracking.indexOf('/** 启动追踪', tracking.indexOf('async function finish(')))
    expect(finish.indexOf('treeOk = await deps.loadGroupTree()')).toBeLessThan(finish.indexOf('await deps.reloadReportView()'))
    expect(finish).toContain('deps.isContextCurrent(context)')
  })

  it('stop 使已在 finish / poll 中的旧 scope 失效', () => {
    const stop = tracking.slice(tracking.indexOf('function stop()'), tracking.indexOf('/**', tracking.indexOf('function stop()')))
    expect(stop).toContain('settled = true')
  })

  it('缓存命中接管 loading，并取消旧报表 / 附注目录请求', () => {
    expect(contentLoaders).toContain('reportGuard.abort()')
    expect(contentLoaders).toContain('options.report.loading.value = false')
    expect(contentLoaders).toContain('noteGuard.abort()')
    expect(contentLoaders).toContain('options.note.loading.value = false')
  })

  it('项目 scope 重置停止旧刷新和重汇总回调，并使旧 push-status 响应失效', () => {
    const reset = index.slice(index.indexOf('async function reloadRouteScope()'), index.indexOf("watch(() => [projectId.value, year.value]"))
    expect(reset).toContain('refreshTracking.stop()')
    expect(reset).toContain("reaggregateJobId.value = ''")
    expect(reset).toContain('pushStatusSequence += 1')
    expect(index).toContain('sequence !== pushStatusSequence')
  })
})


describe('refresh-all generation 与超时终态', () => {
  it('每次 start 生成独立 token，SSE / poll / finish 全部校验 generation', () => {
    expect(tracking).toContain('const token = ++generation')
    expect(tracking).toContain('token !== generation')
    expect(tracking).toContain('context, token')
  })

  it('轮询耗尽走失败 finish 并触发 onSettled，不永久锁住按钮', () => {
    expect(tracking).toContain('一键刷新状态查询超时，请稍后重试')
    expect(tracking).toContain('deps.onSettled?.()')
  })
})