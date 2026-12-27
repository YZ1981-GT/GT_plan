/**
 * useAdjudicationBringIn — 审定表(X-1)「从集中登记带入调整」通用装配（损益/科目类审定表复用）
 *
 * spec: adjustment-collaboration-and-propagation（审定表带入增强，K12 试点 → 全循环铺开）
 *
 * 封装:按科目拉取集中调整(useAdjudicationAdjustmentPull) + 弹窗可见态 + 目标行选项 +
 * 带入应用(逐笔累加到目标行 AJE/RJE + emit substantive:adjudicated 联动披露/附注)。
 * 各审定表只需传入自身 rows/updateCell/totalAudited + 科目参数即可复用。
 *
 * 带入后不强制 TB 回写(保持"回写TB"为显式步骤)，仅发 substantive:adjudicated 使披露表/附注刷新。
 */
import { ref, computed, onMounted, type Ref, type ComputedRef } from 'vue'
import { ElMessage } from 'element-plus'
import { eventBus } from '@/utils/eventBus'
import {
  useAdjudicationAdjustmentPull,
  unwrap,
  type Resolvable,
} from './useAdjudicationAdjustmentPull'
import type { AdjudicationAllocation } from '@/components/adjustment/AdjudicationBringInDialog.vue'
import { roundCents } from '@/utils/decimal'

interface AdjudicationRowLike {
  rowKey: string
  name: string
  /** 按名称猜目标用的词（缺省 = name） */
  match?: string
  aje: number
  rje: number
}

export interface UseAdjudicationBringInOptions {
  projectId: Resolvable<string>
  year: Resolvable<number>
  /** 科目码前缀（拉取集中调整命中范围） */
  subjectPrefix: Resolvable<string | string[]>
  /** 净发生额方向：损益贷方/负债/权益→'credit'；资产/损益借方→'debit' */
  direction?: 'credit' | 'debit'
  /**
   * substantive:adjudicated 事件的科目码（供披露/附注 handler 匹配）。
   *
   * 🔴 2026-08-07 放宽为 `Resolvable` —— 走语义定位的循环科目码逐项目解析，
   * 且本值**进事件载荷**，写错会让披露/附注 handler 匹配不上（静默失联）。
   */
  subjectCode: Resolvable<string>
  /** 底稿编码（事件 wpCode，披露 handler 兜底匹配） */
  wpCode: string
  /** 提示文案用科目标签（如 '营业外收入(6301)'） */
  subjectLabel: Resolvable<string>
  /** 审定表行（含 rowKey/name/aje/rje） */
  rows: ComputedRef<AdjudicationRowLike[]> | Ref<AdjudicationRowLike[]>
  /** 审定表单元格更新（rowKey, 'aje'|'rje', 累加后的值） */
  updateCell: (rowKey: string, field: any, value: number) => void
  /** 取当前审定合计（事件 auditedAmount） */
  totalAudited: () => number
  /**
   * 已带入过的分录组（台账），不再列出（可选）。D1 由后端公式中枢自动带入分配无歧义的已审批调整，
   * 并在 `D1-adj-central-applied` 记台账；弹窗再列出就会重复带入（spec formula-hub-data-chain-closure）。
   */
  excludeGroupIds?: () => readonly string[]
  /** 手工带入后回调（记台账用，可选）：本次弹窗里的全部分录组 + 分配结果 */
  onApplied?: (groupIds: string[], allocations: AdjudicationAllocation[]) => void
  /** 带入成功提示后追加的说明（可选；D2 带入客户行时提醒审定账龄要人工分配） */
  appliedHint?: () => string
}

export function useAdjudicationBringIn(opts: UseAdjudicationBringInOptions) {
  const adjPull = useAdjudicationAdjustmentPull({
    projectId: opts.projectId,
    year: opts.year,
    subjectPrefix: opts.subjectPrefix,
    direction: opts.direction,
  })
  const visible = ref(false)
  const rowOptions = computed(() =>
    (opts.rows.value as AdjudicationRowLike[]).map((r) => ({ rowKey: r.rowKey, name: r.name, match: r.match })),
  )

  /** 去掉台账里已带入的分录组 */
  function dropApplied(): void {
    const done = new Set(opts.excludeGroupIds?.() ?? [])
    if (done.size) adjPull.matches.value = adjPull.matches.value.filter((m) => !done.has(m.entry_group_id))
  }

  async function open(): Promise<void> {
    await adjPull.load()
    dropApplied()
    if (!adjPull.matches.value.length) {
      ElMessage.info(`未找到命中${unwrap(opts.subjectLabel)}的调整分录`)
      return
    }
    visible.value = true
  }

  function apply(payload: { allocations: AdjudicationAllocation[]; groupIds?: string[] }): void {
    const rowsNow = opts.rows.value as AdjudicationRowLike[]
    for (const a of payload.allocations) {
      const row = rowsNow.find((r) => r.rowKey === a.rowKey)
      if (!row) continue
      if (a.aje) opts.updateCell(a.rowKey, 'aje', roundCents(row.aje + a.aje))
      if (a.rje) opts.updateCell(a.rowKey, 'rje', roundCents(row.rje + a.rje))
    }
    // 带入后发 substantive:adjudicated → 披露表 applyAutoFill 自动取新审定数 → 附注联动
    eventBus.emit('substantive:adjudicated' as any, {
      // 🔴 事件载荷里的科目码必须是**求值后的字符串** —— 传 ref 会让披露/附注
      //    handler 的 `accountCode` 匹配恒不成立（静默失联，四层验证全绿）。
      accountCode: unwrap(opts.subjectCode),
      wpCode: opts.wpCode,
      auditedAmount: opts.totalAudited(),
      timestamp: Date.now(),
    })
    // 只记实际选了目标行的分录组（没选的不算带入，留给下次；旧调用方没传 groupIds 时按全部）
    opts.onApplied?.(payload.groupIds ?? adjPull.matches.value.map((m) => m.entry_group_id), payload.allocations)
    const hint = opts.appliedHint?.() || ''
    ElMessage.success(`已带入调整分录，审定数已更新并联动披露/附注${hint ? `；${hint}` : ''}`)
  }

  // #3: 待带入数量（审定表 banner 直接显示「本科目有 N 笔集中调整待带入」）
  const pendingCount = computed(() => adjPull.matches.value.length)

  // 挂载时静默加载匹配数（供 banner 立即显示，不弹 message）
  onMounted(() => { adjPull.load().then(dropApplied).catch(() => {}) })

  return { adjPull, visible, rowOptions, open, apply, pendingCount }
}

export default useAdjudicationBringIn
