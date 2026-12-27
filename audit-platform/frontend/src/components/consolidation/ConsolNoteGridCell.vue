<script setup lang="ts">
/**
 * 合并附注表格单元格（spec excel-style-table-editing 5.6）。
 *
 * 原 ConsolNoteTab 用 useLazyEdit + @click 自己切输入框、@input 即改行；现在交给 GtGridCell / GridKernel：
 * Excel 方式双击 / F2 / 直接输入，单击编辑方式单击，经典方式常驻。单向 modelValue 让 Esc 真正还原，提交才改行。
 */
import { computed } from 'vue'
import type { CellComment } from '@/composables/useCellComments'
import CommentTooltip from '@/components/common/CommentTooltip.vue'
import GtGridCell from '@/components/grid/GtGridCell.vue'
import GtMeasureCell from '@/components/common/GtMeasureCell.vue'
import type { DisplayMeasureKind, RatioScale } from '@/types/displayMeasure'
import { MeasureKind, RatioScale as MeasureRatioScale } from '@/types/measureKind'
import { ElInput } from '@/components/grid/adapters'

const props = withDefaults(defineProps<{
  value: unknown
  label: string
  editable: boolean
  manual?: boolean
  left?: boolean
  comment?: CellComment | null
  measureKind?: DisplayMeasureKind | null
  ratioScale?: RatioScale | null
}>(), { manual: false, left: false, comment: undefined, measureKind: null, ratioScale: null })

const emit = defineEmits<{ commit: [value: string] }>()

const text = computed(() => props.value == null ? '' : String(props.value))
const display = computed(() => text.value || '-')

// 合同字面量 → GtMeasureCell 的同值字符串枚举（两套类型取值逐个相同）
const MEASURE_KIND: Record<DisplayMeasureKind, MeasureKind> = {
  amount: MeasureKind.AMOUNT, quantity: MeasureKind.QUANTITY, count: MeasureKind.COUNT, ratio: MeasureKind.RATIO,
  exchange_rate: MeasureKind.EXCHANGE_RATE, unit_price: MeasureKind.UNIT_PRICE, text: MeasureKind.TEXT,
}
const RATIO_SCALE: Record<RatioScale, MeasureRatioScale> = {
  fraction: MeasureRatioScale.FRACTION, percent_points: MeasureRatioScale.PERCENT_POINTS,
}
const cellKind = computed(() => (props.measureKind ? MEASURE_KIND[props.measureKind] : null))
const cellRatioScale = computed(() => (props.ratioScale ? RATIO_SCALE[props.ratioScale] : null))
// 附注单元格是文本 / 数字；其他类型（实际不出现）按字符串交给度量格式化
const measureValue = computed(() => {
  const v = props.value
  return v == null || typeof v === 'number' || typeof v === 'string' ? v : String(v)
})
</script>

<template>
  <CommentTooltip :comment="comment">
    <GtGridCell :editable="editable" :value="value" :text="text">
      <template #display>
        <span
          class="gt-note-cell-text"
          :class="{ 'gt-note-cell-editable': editable, 'gt-note-cell-manual': manual }"
          :title="manual ? '手工单元格：按公式填入时保留' : ''"
          :style="{ textAlign: left ? 'left' : 'right' }"
        >
          <template v-if="left">{{ display }}</template>
          <GtMeasureCell v-else :value="measureValue" :kind="cellKind" :ratio-scale="cellRatioScale" />
        </span>
      </template>
      <ElInput
        :model-value="text"
        size="small"
        :placeholder="label"
        :class="{ 'gt-note-cell-manual': manual }"
        :style="{ textAlign: left ? 'left' : 'right' }"
        @change="emit('commit', String($event ?? ''))"
      />
    </GtGridCell>
  </CommentTooltip>
</template>
