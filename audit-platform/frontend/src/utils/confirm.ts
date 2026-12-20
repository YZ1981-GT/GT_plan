/**
 * confirm.ts — 语义化确认弹窗工具
 *
 * 封装 ElMessageBox.confirm，提供语义化确认函数：
 * - confirmDelete：删除确认（红色/危险样式）
 * - confirmBatch：批量操作确认
 * - confirmDangerous：危险操作确认（不可恢复）
 * - confirmSubmitReview：提交复核确认
 * - confirmVersionConflict：版本冲突确认
 * - confirmLeave：离开未保存确认
 * - confirmConvert：转换确认（分录→错报等）
 * - confirmEscalate：升级催办确认
 *
 * 所有函数返回 Promise<void>，用户取消时 reject（与 ElMessageBox 行为一致）。
 * 新代码禁止直接使用 ElMessageBox.confirm，必须走本文件的语义化函数。
 *
 * @module utils/confirm
 * @see R6.3, R7-S1-08
 */
import { ElMessageBox } from 'element-plus'

/** 对 HTML 特殊字符转义，防止含 < > & 的文件名在弹窗中显示异常 */
function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/**
 * 删除确认弹窗（红色确认按钮）
 *
 * V3 Req 4 扩展：支持 options 形式传入对象名称 + 影响范围。
 * 向后兼容：仍允许传 string（按 itemName 处理）。
 *
 * @example
 *   confirmDelete('该分录')                                 // 旧用法
 *   confirmDelete({ name: '分录 RJE-001', impact: '影响 3 张底稿' })  // 新用法
 */
export interface ConfirmDeleteOptions {
  /** 被删除项名称，如 "分录 RJE-001" / "底稿 D2-1" */
  name?: string
  /** 影响范围描述，如 "将同时删除关联的 3 张底稿" / "影响 5 个下游报表" */
  impact?: string
  /** 是否软删除可恢复（决定提示话术） */
  recoverable?: boolean
}

export async function confirmDelete(target?: string | ConfirmDeleteOptions): Promise<void> {
  // 向后兼容：单字符串 = 旧 itemName
  const opts: ConfirmDeleteOptions = typeof target === 'string' ? { name: target } : (target ?? {})
  const safeName = opts.name ? escapeHtml(opts.name) : ''
  const safeImpact = opts.impact ? escapeHtml(opts.impact) : ''
  const recoverableLine = opts.recoverable === false
    ? '<p style="color: var(--gt-color-coral, #e6443e); font-weight: 600; margin-top: 6px">⚠ 此操作不可恢复</p>'
    : opts.recoverable === true
      ? '<p style="color: var(--gt-color-info, #6b3fa0); margin-top: 6px">💡 删除后可在回收站恢复</p>'
      : ''
  const impactLine = safeImpact
    ? `<p style="margin-top: 6px"><b>影响范围：</b>${safeImpact}</p>`
    : ''

  // 仅在含 impact / recoverable 信息时启用 HTML 渲染，避免大多数简单调用浪费
  if (safeImpact || opts.recoverable !== undefined) {
    const html = `
      <div style="line-height: 1.7">
        <p>确定删除${safeName ? safeName : '该记录'}？</p>
        ${impactLine}
        ${recoverableLine}
      </div>
    `
    await ElMessageBox.confirm(html, '删除确认', {
      confirmButtonText: '确定删除',
      cancelButtonText: '取消',
      type: 'warning',
      confirmButtonClass: 'el-button--danger',
      dangerouslyUseHTMLString: true,
    })
    return
  }

  // 简单分支（向后兼容）
  const msg = safeName ? `确定删除${safeName}？` : '确定删除该记录？'
  await ElMessageBox.confirm(msg, '删除确认', {
    confirmButtonText: '确定删除',
    cancelButtonText: '取消',
    type: 'warning',
    confirmButtonClass: 'el-button--danger',
    dangerouslyUseHTMLString: false,
  })
}

/**
 * 批量操作确认弹窗
 * @param action 操作动词，如 "删除"、"通过"、"退回"
 * @param count 操作数量
 */
export async function confirmBatch(action: string, count: number): Promise<void> {
  await ElMessageBox.confirm(
    `确认${action}选中的 ${count} 项？`,
    `批量${action}确认`,
    {
      confirmButtonText: `确认${action}`,
      cancelButtonText: '取消',
      type: 'warning',
    },
  )
}

/**
 * 危险操作确认弹窗（不可恢复操作，红色确认按钮）
 *
 * V3 Req 4 扩展：支持传入 options 对象 + 强制输入对象名校验
 * （如：硬删除归档项目时必须输入项目编码二次确认）。
 *
 * 向后兼容：旧调用 `confirmDangerous(message, title)` / `confirmDangerous({ title, message, ... })` 都可用。
 */
export interface ConfirmDangerousOptions {
  message: string
  title?: string
  confirmText?: string
  cancelText?: string
  /** 强制用户输入此字符串才能确认（如对象名/项目编码） */
  requireInputMatch?: string
  /** 输入框 placeholder，默认基于 requireInputMatch 生成 */
  inputPlaceholder?: string
}

export async function confirmDangerous(
  arg1: string | ConfirmDangerousOptions,
  title?: string,
): Promise<void> {
  // 兼容旧两形参签名
  const opts: ConfirmDangerousOptions = typeof arg1 === 'string'
    ? { message: arg1, title: title }
    : arg1

  const dialogTitle = opts.title ?? '危险操作确认'
  const confirmText = opts.confirmText ?? '确定执行'
  const cancelText = opts.cancelText ?? '取消'

  // 需要输入对象名校验时走 prompt
  if (opts.requireInputMatch) {
    const expected = opts.requireInputMatch
    const escapeRegex = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const placeholder = opts.inputPlaceholder ?? `请输入 ${expected} 以确认`
    const { value } = await ElMessageBox.prompt(opts.message, dialogTitle, {
      confirmButtonText: confirmText,
      cancelButtonText: cancelText,
      type: 'warning',
      confirmButtonClass: 'el-button--danger',
      inputPattern: new RegExp(`^${escapeRegex(expected)}$`),
      inputErrorMessage: `请输入精确名称：${expected}`,
      inputPlaceholder: placeholder,
    })
    if (value !== expected) {
      // 双重防御（inputPattern 已校验，但 prompt 极端情况下可能放行）
      throw new Error('对象名称校验失败')
    }
    return
  }

  await ElMessageBox.confirm(opts.message, dialogTitle, {
    confirmButtonText: confirmText,
    cancelButtonText: cancelText,
    type: 'warning',
    confirmButtonClass: 'el-button--danger',
  })
}

/**
 * 提交复核确认弹窗 [R7-S1-08]
 */
export async function confirmSubmitReview(wpCode: string, wpName: string): Promise<void> {
  await ElMessageBox.confirm(
    `提交后底稿 ${escapeHtml(wpCode)}「${escapeHtml(wpName)}」将进入复核流程，复核通过前您将无法编辑。确认提交？`,
    '提交复核',
    { confirmButtonText: '确认提交', cancelButtonText: '取消', type: 'info' },
  )
}

/**
 * 版本冲突确认弹窗 [R7-S1-08]
 */
export async function confirmVersionConflict(serverVer: number, localVer: number): Promise<void> {
  await ElMessageBox.confirm(
    `底稿已被他人修改（服务器版本 v${serverVer}，您的版本 v${localVer}）。刷新将放弃本地修改。`,
    '版本冲突',
    { confirmButtonText: '刷新', cancelButtonText: '取消', type: 'warning', distinguishCancelAndClose: true },
  )
}

/**
 * 离开未保存确认弹窗 [R7-S1-08]
 */
export async function confirmLeave(moduleLabel: string): Promise<void> {
  await ElMessageBox.confirm(
    `当前${escapeHtml(moduleLabel)}有未保存的变更，离开将丢失这些变更。`,
    '确认离开',
    { confirmButtonText: '离开', cancelButtonText: '留下', type: 'warning' },
  )
}

/**
 * 转换确认弹窗（分录→错报等）[R7-S1-08]
 */
export async function confirmConvert(fromLabel: string, toLabel: string): Promise<void> {
  await ElMessageBox.confirm(
    `将${escapeHtml(fromLabel)}转为${escapeHtml(toLabel)}？转换后将出现在对应汇总表中。`,
    '确认转换',
    { confirmButtonText: '确认转换', cancelButtonText: '取消', type: 'info' },
  )
}

/**
 * 升级催办确认弹窗 [R7-S1-08]
 */
export async function confirmEscalate(targetRole: string): Promise<void> {
  await ElMessageBox.confirm(
    `确认将此事项升级通知${escapeHtml(targetRole)}？`,
    '升级确认',
    { confirmButtonText: '确认升级', cancelButtonText: '取消', type: 'warning' },
  )
}

// ══ R8-S1-02 新增语义化确认函数 ══════════════════════════════════

/**
 * 签字确认弹窗（必须输入客户名全称）
 * @param clientName 客户名（用户必须输入匹配才能确认）
 * @param reportType 报告类型描述
 */
export async function confirmSignature(clientName: string, reportType: string): Promise<boolean> {
  const { value } = await ElMessageBox.prompt(
    `您即将签字「${escapeHtml(clientName)}」的${escapeHtml(reportType)}。\n\n签字一旦完成将：\n1. 不可撤销（只能通过撤回流程）\n2. 锁定底稿、报表、附注编辑\n\n请输入客户名全称确认：`,
    '签字确认',
    {
      confirmButtonText: '确认签字',
      cancelButtonText: '取消',
      type: 'warning',
      confirmButtonClass: 'el-button--danger',
      inputPattern: new RegExp(`^${clientName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`),
      inputErrorMessage: `请输入正确的客户名：${clientName}`,
    },
  )
  return value === clientName
}

/**
 * 强制重置确认弹窗（导入锁、卡住任务等）
 * @param context 重置上下文描述
 */
export async function confirmForceReset(context: string): Promise<void> {
  await ElMessageBox.confirm(
    `${escapeHtml(context)}\n\n确定要强制重置吗？已入库的数据不受影响。`,
    '确认重置',
    {
      confirmButtonText: '强制重置',
      cancelButtonText: '取消',
      type: 'warning',
      confirmButtonClass: 'el-button--danger',
    },
  )
}

/**
 * 回滚版本确认弹窗
 * @param version 目标版本号
 */
export async function confirmRollback(version: number): Promise<void> {
  await ElMessageBox.confirm(
    `确定回滚到版本 ${version}？当前未保存的编辑将丢失。`,
    '确认回滚',
    {
      confirmButtonText: '确认回滚',
      cancelButtonText: '取消',
      type: 'warning',
    },
  )
}

/**
 * 分享给项目组确认弹窗
 * @param target 被分享内容描述
 * @param audience 目标受众描述
 */
export async function confirmShare(target: string, audience: string): Promise<void> {
  await ElMessageBox.confirm(
    `确定将「${escapeHtml(target)}」分享给${escapeHtml(audience)}？分享后对方可见。`,
    '分享确认',
    {
      confirmButtonText: '确认分享',
      cancelButtonText: '取消',
      type: 'info',
    },
  )
}

/**
 * 重复数据/已存在操作确认弹窗
 * @param message 描述信息
 * @returns 'overwrite' 覆盖 / 'skip' 跳过（用户取消时 reject）
 */
export async function confirmDuplicateAction(message: string): Promise<'overwrite' | 'skip'> {
  try {
    await ElMessageBox.confirm(
      `${escapeHtml(message)}\n\n选择"覆盖"将删除旧数据后重新处理，选择"跳过"将保留现有数据。`,
      '检测到重复',
      {
        confirmButtonText: '覆盖',
        cancelButtonText: '跳过',
        type: 'warning',
        distinguishCancelAndClose: true,
      },
    )
    return 'overwrite'
  } catch (action) {
    if (action === 'cancel') return 'skip'
    throw action // close（点 X）时 reject
  }
}

/**
 * 强制通过确认弹窗（复核有未解决意见时）
 * @param reason 强制通过的原因提示
 * @returns { confirmed: true, note: 用户输入的备注 }（取消时 reject）
 */
export async function confirmForcePass(reason: string): Promise<{ confirmed: boolean; note: string }> {
  const { value } = await ElMessageBox.prompt(
    `${escapeHtml(reason)}\n\n确定要强制通过吗？请填写原因：`,
    '强制通过确认',
    {
      confirmButtonText: '强制通过',
      cancelButtonText: '取消',
      type: 'warning',
      confirmButtonClass: 'el-button--danger',
      inputPlaceholder: '请输入强制通过的原因...',
      inputValidator: (v: string) => (v && v.trim().length >= 2) || '原因至少 2 个字符',
    },
  )
  return { confirmed: true, note: value }
}

// ══ R10 Spec C / Sprint 2.1：签字操作专用确认 ══════════════════════════

/**
 * 签字操作确认弹窗（R10 Spec C / F7）
 *
 * 与 confirmSignature 不同：
 * - confirmSignature：要求输入客户名全称二次确认（仅最终签字定稿）
 * - confirmSign：所有签字步骤通用（操作类型 + 用户 + 项目 + 不可撤销提示）
 *
 * @param action 操作类型，如 "一级复核签字" / "EQCR 审定" / "归档签字"
 * @param ctx { userName, projectName, objectName? }
 */
export async function confirmSign(
  action: string,
  ctx: { userName: string; projectName: string; objectName?: string },
): Promise<void> {
  const safeAction = escapeHtml(action)
  const safeUser = escapeHtml(ctx.userName)
  const safeProject = escapeHtml(ctx.projectName)
  const objectLine = ctx.objectName
    ? `<p><b>对象：</b>${escapeHtml(ctx.objectName)}</p>`
    : ''
  const html = `
    <div style="line-height: 1.8">
      <p><b>操作：</b>${safeAction}</p>
      <p><b>用户：</b>${safeUser}</p>
      <p><b>项目：</b>${safeProject}</p>
      ${objectLine}
      <p style="color: var(--gt-color-coral, #e6443e); font-weight: 600; margin-top: 8px">
        ⚠ 签字操作不可撤销，请确认信息无误。
      </p>
    </div>
  `
  await ElMessageBox.confirm(html, '请确认签字', {
    type: 'warning',
    dangerouslyUseHTMLString: true,
    confirmButtonText: '确认签字',
    cancelButtonText: '取消',
    confirmButtonClass: 'el-button--danger',
    customClass: 'gt-confirm-sign',
  })
}

/**
 * 驳回原因输入框（原因可空；取消时 reject）
 * @param target 被驳回对象描述，如 "分录 CE-001"
 * @returns 用户填写的原因（去空白）
 */
export async function promptRejectReason(target: string): Promise<string> {
  const { value } = await ElMessageBox.prompt(
    `驳回${escapeHtml(target)}，可填写驳回原因（将附在分录说明后）：`,
    '驳回确认',
    {
      confirmButtonText: '确认驳回',
      cancelButtonText: '取消',
      type: 'warning',
      inputPlaceholder: '驳回原因（选填）',
      inputValidator: (v: string) => (v ?? '').length <= 200 || '原因不超过 200 个字',
    },
  )
  return (value ?? '').trim()
}
/**
 * 证据豁免确认弹窗（spec adjustment-evidence-waiver-and-context-fix 需求 R6）
 *
 * 高风险调整分录批准时若要求证据但暂无，合伙人可选择「暂不关联证据、后续再补充」。
 * 豁免是显式动作，必须填写理由（留审计轨迹）。返回用户填写的理由（去空白）。
 *
 * @param target 被豁免的分录描述，如 "分录 AJE-011" 或 "选中的 3 笔调整分录"
 * @returns 豁免理由（已去空白，调用方保证非空）
 */
export async function confirmWaiveEvidence(target: string): Promise<string> {
  const { value } = await ElMessageBox.prompt(
    `${escapeHtml(target)}达到执行重要性或命中高风险事项，批准前通常须关联有效证据。\n\n` +
    `选择「暂不关联、后续补充」将跳过证据门禁直接批准，分录随即计入试算表；证据可在批准后补挂。\n\n` +
    `请填写豁免理由（将记入审计轨迹）：`,
    '证据豁免确认',
    {
      confirmButtonText: '豁免并批准',
      cancelButtonText: '取消',
      type: 'warning',
      inputPlaceholder: '豁免理由（必填，如：客户承诺后续补充凭证）',
      inputValidator: (v: string) => (v && v.trim().length >= 2) || '豁免理由至少 2 个字符',
    },
  )
  return (value ?? '').trim()
}
/**
 * 证据豁免决策弹窗（spec adjustment-evidence-waiver-and-context-fix 需求 R6）
 *
 * 高风险调整分录批准时若要求证据，合伙人可选择豁免。本函数只问「是否豁免」：
 * - 返回 true：用户选择豁免（调用方再走 confirmWaiveEvidence 填理由）
 * - 返回 false：用户取消（去补证据再批准）
 *
 * @param target 被豁免的分录描述
 * @param evidenceRequiredCount 要求证据的分录笔数
 * @returns 是否选择豁免
 */
export async function confirmWaiverDecision(target: string, evidenceRequiredCount: number): Promise<boolean> {
  try {
    await ElMessageBox.confirm(
      `确认通过${escapeHtml(target)}？其中 ${evidenceRequiredCount} 笔要求证据但可能暂无。\n\n` +
      `您可以：\n` +
      `• 取消本次批准，先补充证据再批准\n` +
      `• 选择「豁免并批准」跳过证据门禁，分录随即计入试算表，证据后续补挂`,
      '确认通过调整分录',
      {
        confirmButtonText: '豁免并批准',
        cancelButtonText: '取消',
        type: 'warning',
        distinguishCancelAndClose: true,
      },
    )
    return true
  } catch (action) {
    if (action === 'cancel') return false
    throw action // close（点 X）时 reject，调用方按取消处理
  }
}