/**
 * B60-1 工时表 Excel 导出 / 导入（spec b60-hour-budget-excel-roundtrip）。
 *
 * 只在 B60 整册选中「B60-1 工时表」页签、且 B60-1 已生成时返回三个函数；否则返回 undefined，
 * 渲染器按「子组件有没有这个方法」决定委托还是走原有兜底（通用导出模板 / 「暂不支持」提示），
 * 因此其他页签与其他 B 目录页行为不变。
 *
 * 数据写在 B60-1 自己的底稿名下（后端 `/api/b60-hour-budget/{B60-1 的 wp_id}/…`）。
 */
import type { Ref } from 'vue'
import { ElMessage } from 'element-plus'
import http, { downloadFile } from '@/utils/http'

export interface HourBudgetPanelHandle {
  flushPendingSave: () => Promise<void>
  reload: () => Promise<void>
}

export interface B601ImportResult {
  written: boolean
  total: number
  updated: number
  added: number
  kept: number
  warnings: string[]
}

export interface B601IoActions {
  handleExportTemplate: () => Promise<void>
  handleExportData: () => Promise<void>
  handleImportClick: () => void
}

const BASE = '/api/b60-hour-budget'

function errorText(e: any): string {
  return e?.response?.data?.detail || e?.response?.data?.message || e?.message || '请检查网络'
}

/** 导入回执 → 用户提示（只读字段，不编造）。 */
export function describeImportResult(r: B601ImportResult): { type: 'success' | 'info'; text: string } {
  const parts: string[] = []
  if (!r.written) parts.push('文件与当前工时表一致，没有需要更新的内容')
  else parts.push(`已导入：更新 ${r.updated} 行，新增 ${r.added} 行，现共 ${r.total} 行`)
  for (const w of r.warnings ?? []) parts.push(w)
  return { type: r.written ? 'success' : 'info', text: parts.join('；') }
}

export function useB601HourBudgetIo(opts: {
  wpId: Ref<string>
  active: Ref<boolean>
  readonly: () => boolean
  panel: Ref<HourBudgetPanelHandle | null>
  fileInput: Ref<HTMLInputElement | null>
}) {
  const enabled = (): boolean => opts.active.value && !!opts.wpId.value

  async function flush(): Promise<void> {
    await opts.panel.value?.flushPendingSave()
  }

  async function exportFile(kind: 'export-template' | 'export-data', label: string): Promise<void> {
    try {
      if (kind === 'export-data') await flush() // 导出前把面板未保存的编辑落库
      await downloadFile(`${BASE}/${opts.wpId.value}/${kind}`, {
        fileName: `B60-1_审计项目工时预算与控制表_${label}.xlsx`,
        silent: true,
      })
    } catch (e: any) {
      ElMessage.error(`导出${label}失败：${errorText(e)}`)
    }
  }

  async function importFile(file: File): Promise<void> {
    if (opts.readonly()) {
      ElMessage.warning('当前为只读，不能导入')
      return
    }
    try {
      await flush() // 先落库，导入按库里最新的行合并，不覆盖刚输入的内容
      const form = new FormData()
      form.append('file', file)
      const resp = await http.post(`${BASE}/${opts.wpId.value}/import-data`, form, { _silent: true } as any)
      const body = (resp?.data?.data ?? resp?.data ?? {}) as B601ImportResult
      await opts.panel.value?.reload()
      const msg = describeImportResult(body)
      ElMessage({ type: msg.type, message: msg.text, duration: body.warnings?.length ? 8000 : 3000 })
    } catch (e: any) {
      ElMessage.error(`导入失败：${errorText(e)}`)
    }
  }

  function onFileChange(ev: Event): void {
    const input = ev.target as HTMLInputElement
    const file = input.files?.[0]
    input.value = '' // 同一文件可再次选择
    if (file) void importFile(file)
  }

  const actions: B601IoActions = {
    handleExportTemplate: () => exportFile('export-template', '模板'),
    handleExportData: () => exportFile('export-data', '数据'),
    handleImportClick: () => opts.fileInput.value?.click(),
  }

  /** 给 defineExpose 用：不在 B60-1 页签时取到 undefined，渲染器走原有兜底。 */
  function exposed<K extends keyof B601IoActions>(key: K): B601IoActions[K] | undefined {
    return enabled() ? actions[key] : undefined
  }

  return { actions, exposed, enabled, importFile, onFileChange }
}
