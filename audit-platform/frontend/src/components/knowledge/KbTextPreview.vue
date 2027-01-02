<template>
  <pre class="gt-kb-preview-text"><template v-if="range">{{ range.before }}<mark ref="markRef">{{ range.middle }}</mark>{{ range.after }}</template><template v-else>{{ text }}</template></pre>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'

const props = defineProps<{
  text: string
  start?: number | null
  end?: number | null
}>()

const markRef = ref<HTMLElement | null>(null)

const range = computed(() => {
  const text = props.text ?? ''
  const start = props.start
  const end = props.end
  if (typeof start !== 'number' || typeof end !== 'number') return null
  if (!Number.isFinite(start) || !Number.isFinite(end)) return null
  const from = Math.trunc(start)
  const to = Math.trunc(end)
  if (from < 0 || to <= from || from >= text.length) return null
  const until = Math.min(to, text.length)
  return {
    before: text.slice(0, from),
    middle: text.slice(from, until),
    after: text.slice(until),
  }
})

function scrollToMark() {
  const el = markRef.value
  if (el && typeof el.scrollIntoView === 'function') {
    el.scrollIntoView({ block: 'center', inline: 'nearest' })
  }
}

onMounted(() => { void nextTick(scrollToMark) })
watch(range, () => { void nextTick(scrollToMark) })
</script>

<style scoped>
.gt-kb-preview-text mark {
  background: #ffe58f;
}
</style>
