/**
 * 底稿页签的已裁剪过滤（spec c-class-one-click-trim R4.1 / R4.2）。
 *
 * render-config 带 `trim_state=1` 时，已裁的页签有 `trimmed: true` / `trim_reason`（C 类一键裁剪，或所属程序行已裁），
 * 顶层 `c_class_trim_active` 说明项目有没有生效的 C 类一键裁剪。
 * - 有生效的 C 类裁剪 ⇒ 默认隐藏已裁页签，否则默认显示（与执行前一样）；页签栏开关可切换，用户动过之后以用户为准；
 *   可见页签全部被裁时照常显示，不出现空白；
 * - 跳转（目录点击、深链 `initialSheet`、单元格定位）指向被隐藏的已裁页签时自动打开开关，不静默落到别的页签；
 * - 已裁页签的编码集合 provide 给底稿目录（`GtBArchitectureTree`）置灰；「默认隐藏」provide 给程序表（`GtAProgramConsole`）。
 */
import {
  computed, inject, provide, ref, toValue, watch,
  type ComputedRef, type InjectionKey, type MaybeRefOrGetter, type Ref, type WritableComputedRef,
} from 'vue'
import type { SheetRenderConfigWire } from '@/types/renderConfig'
import { resolveRenderSheet } from './useWpRenderer'

/** 与后端 `c_class_trim_profile._CODE` 同一口径：取名称里最后一个底稿编码 */
const CODE_IN_NAME = /[A-N]\d{1,2}(?:-\d{1,2}){0,2}A?/g

export function sheetCodeOf(name: string | null | undefined): string {
  const codes = String(name ?? '').match(CODE_IN_NAME)
  return codes ? codes[codes.length - 1] : ''
}

export const TRIMMED_SHEET_CODES: InjectionKey<ComputedRef<ReadonlySet<string>>> = Symbol('trimmedSheetCodes')

const EMPTY: ComputedRef<ReadonlySet<string>> = computed(() => new Set<string>())

/** 底稿目录用：注入已裁页签的编码集合（不在底稿渲染器里时为空集）。 */
export function injectTrimmedSheetCodes(): ComputedRef<ReadonlySet<string>> {
  return inject(TRIMMED_SHEET_CODES, EMPTY)
}

export const TRIM_HIDDEN_BY_DEFAULT: InjectionKey<ComputedRef<boolean>> = Symbol('trimHiddenByDefault')

const NOT_HIDDEN: ComputedRef<boolean> = computed(() => false)

/** 程序表用：项目有生效的 C 类一键裁剪 ⇒ 已裁剪内容默认隐藏（不在底稿渲染器里时为否，照常显示）。 */
export function injectTrimHiddenByDefault(): ComputedRef<boolean> {
  return inject(TRIM_HIDDEN_BY_DEFAULT, NOT_HIDDEN)
}

/** 「显示已裁剪」开关：用户没动过时跟随 `hiddenByDefault`（为真 ⇒ 不显示），动过之后以用户为准。 */
export function showTrimmedToggle(hiddenByDefault: MaybeRefOrGetter<boolean>): WritableComputedRef<boolean> {
  const chosen = ref<boolean | null>(null)
  return computed({
    get: () => chosen.value ?? !toValue(hiddenByDefault),
    set: (value: boolean) => { chosen.value = value },
  })
}

/** 页签栏用：合成页签（「完整Excel」）没有裁剪字段，按可选字段取 */
type TabLike = { sheet_name: string; trimmed?: boolean | null; trim_reason?: string | null }

export function isTrimmedTab(sheet: TabLike): boolean {
  return sheet.trimmed === true
}

export function trimmedTabTitle(sheet: TabLike): string {
  return isTrimmedTab(sheet) ? `${sheet.sheet_name}（已裁剪：${sheet.trim_reason || ''}）` : sheet.sheet_name
}

const isTrimmed = isTrimmedTab

export function useTrimmedSheetFilter<T extends SheetRenderConfigWire>(
  sheets: Readonly<Ref<T[]>>,
  initialSheet?: () => string | null | undefined,
  hiddenByDefault: () => boolean = () => false,
) {
  const hidden = computed(hiddenByDefault)
  provide(TRIM_HIDDEN_BY_DEFAULT, hidden)
  const showTrimmed = showTrimmedToggle(hidden)
  // 过滤 skip 类，但全部 skip 时仍展示（原 GtWpRenderer.visibleSheets 口径）
  const base = computed<T[]>(() => {
    const nonSkip = sheets.value.filter((s) => s.componentType !== 'skip')
    return nonSkip.length > 0 ? nonSkip : sheets.value
  })
  const trimmed = computed(() => base.value.filter(isTrimmed))
  const visibleSheets = computed<T[]>(() => {
    if (showTrimmed.value || trimmed.value.length === 0) return base.value
    const kept = base.value.filter((s) => !isTrimmed(s))
    return kept.length > 0 ? kept : base.value
  })
  const trimmedCount = computed(() => trimmed.value.length)
  const trimmedCodes = computed<ReadonlySet<string>>(() => new Set(
    trimmed.value.flatMap((s) => [sheetCodeOf(s.sheet_name), s.sheet_code ?? '']).filter(Boolean),
  ))
  provide(TRIMMED_SHEET_CODES, trimmedCodes)

  /** 解析定位器用的页签列表：指向被隐藏的已裁页签 ⇒ 打开开关后返回全部页签。 */
  function sheetsFor(locator: string | null | undefined): T[] {
    if (!showTrimmed.value && locator && !resolveRenderSheet(visibleSheets.value, locator)) {
      const hit = resolveRenderSheet(base.value, locator)
      if (hit && isTrimmed(hit)) {
        showTrimmed.value = true
        return base.value
      }
    }
    return visibleSheets.value
  }

  if (initialSheet) watch([base, initialSheet], () => { sheetsFor(initialSheet()) }, { immediate: true })

  return { visibleSheets, trimmedCount, showTrimmed, trimmedCodes, sheetsFor }
}
