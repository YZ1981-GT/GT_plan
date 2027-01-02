/** 预览接口命中分块时多出来的 passage。没有该键就不要显示横幅。 */

export interface KbPassage {
  heading_path: string
  start: number
  end: number
  text: string
}

export function passageFromPreview(payload: unknown): KbPassage | null {
  if (!payload || typeof payload !== 'object' || !('passage' in payload)) return null
  const passage = (payload as { passage?: unknown }).passage
  if (!passage || typeof passage !== 'object') return null
  const raw = passage as Record<string, unknown>
  return {
    heading_path: typeof raw.heading_path === 'string' ? raw.heading_path : '',
    start: typeof raw.start === 'number' ? raw.start : Number.NaN,
    end: typeof raw.end === 'number' ? raw.end : Number.NaN,
    text: typeof raw.text === 'string' ? raw.text : '',
  }
}

/** 只在深链带了 chunk 时附加查询参数；没有 chunk 时保持原请求体，避免多一个 params 键。 */
export function previewRequestConfig(chunk: string, extra: object): object {
  const value = chunk.trim()
  if (!value) return extra
  return { ...extra, params: { chunk: value } }
}
