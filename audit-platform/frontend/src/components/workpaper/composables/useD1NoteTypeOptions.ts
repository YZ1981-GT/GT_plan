/**
 * D1 各明细表「票据种类 / 票据类型」下拉的候选 —— 取 D1-2 的实际票据种类，不写死两类。
 *
 * 银行承兑汇票 / 商业承兑汇票恒在；财务公司承兑汇票、信用证等随 D1-2（四表种子或审计员新增）出现。
 * 返回一个**响应式数组**（同一个引用、内容随 D1-2 变化），可直接放进列描述
 * （`{ options: noteTypeOptions }`）而不必把整张列表改成 computed。
 */
import { reactive, watchEffect } from 'vue'

import { readD1NoteTypeOptions, type D1ResponseMap } from './d1AdjudicationModel'

export function useD1NoteTypeOptions(
  allResponses: () => D1ResponseMap,
  present: () => readonly unknown[] = () => [],
): string[] {
  const options = reactive<string[]>([])
  watchEffect(() => {
    const next = readD1NoteTypeOptions(allResponses(), present())
    options.splice(0, options.length, ...next)
  })
  return options
}
