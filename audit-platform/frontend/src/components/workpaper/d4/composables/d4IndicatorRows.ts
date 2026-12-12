/**
 * D4-6 重要指标行（纯函数；spec d3-d4-formula-hub-linkage 续）
 *
 * 存储 `D4-6-indicators-v2` 是行数组；公式管理刷新只写算得出的指标（`{key, current, prior}`，后端
 * `formula_hub.d4_analysis_follow`），人工填的行业均值 / 分析也在同一行里。页面按 key 把存的行叠到固定 12 项上：
 * 名称 / 公式 / 来源恒取固定定义，金额与人工字段取存的行；没存过的指标用打开页面时的预填；算不出的留空（null）。
 */
export interface IndicatorDef {
  key: string
  name: string
  formula: string
  source: string
}

export interface IndicatorRow extends IndicatorDef {
  current: number | null
  prior: number | null
  diff1: number | null
  analysis1: string
  industryAvg: number | null
  diff2: number | null
  analysis2: string
}

type Prefill = Record<string, { current?: number | null; prior?: number | null } | undefined>

const num = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

export function mergeIndicatorRows(defs: readonly IndicatorDef[], stored: readonly any[], prefill: Prefill): IndicatorRow[] {
  const byKey = new Map(stored.filter((r) => r?.key).map((r) => [String(r.key), r]))
  const base = defs.map((d) => {
    const s = byKey.get(d.key)
    const p = prefill[d.key]
    return {
      ...d,
      current: s && 'current' in s ? num(s.current) : num(p?.current),
      prior: s && 'prior' in s ? num(s.prior) : num(p?.prior),
      diff1: null,
      analysis1: String(s?.analysis1 ?? ''),
      industryAvg: num(s?.industryAvg),
      diff2: null,
      analysis2: String(s?.analysis2 ?? ''),
    }
  })
  const known = new Set(defs.map((d) => d.key))
  const extra = stored.filter((r) => r?.key && !known.has(String(r.key))).map((r) => ({
    key: String(r.key), name: String(r.name ?? r.key), formula: String(r.formula ?? ''), source: String(r.source ?? ''),
    current: num(r.current), prior: num(r.prior), diff1: null, analysis1: String(r.analysis1 ?? ''),
    industryAvg: num(r.industryAvg), diff2: null, analysis2: String(r.analysis2 ?? ''),
  }))
  return [...base, ...extra]
}

/** 差异 ③ =(①−②)/|②|、⑥ =(①−⑤)/|⑤|；任一为空或分母为 0 ⇒ null（原先上期空时算出无穷大 / 按 0 算） */
export function indicatorDiffs(row: Pick<IndicatorRow, 'current' | 'prior' | 'industryAvg'>): { diff1: number | null; diff2: number | null } {
  const ratio = (a: number | null, b: number | null) => (a == null || b == null || b === 0 ? null : (a - b) / Math.abs(b))
  return { diff1: ratio(row.current, row.prior), diff2: ratio(row.current, row.industryAvg) }
}
