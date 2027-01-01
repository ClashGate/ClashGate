<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from './i18n.js'
import CgIcon from './CgIcon.vue'

const props = defineProps({ active: Boolean, average: Number, format: Function })
const visible = ref(!document.hidden)
const samples = ref([])
const live = computed(() => samples.value.at(-1))
const label = computed(() => live.value == null && props.average != null ? t('平均下行') : t('下行速度'))
const parts = computed(() => {
  const speed = live.value ?? props.average
  return speed == null ? ['—', ''] : props.format(speed).split(' ')
})

function visibility() { visible.value = !document.hidden }
onMounted(() => document.addEventListener('visibilitychange', visibility))
onUnmounted(() => document.removeEventListener('visibilitychange', visibility))

watch(() => props.active && visible.value, (active, _, onCleanup) => {
  if (!active || !window.EventSource) return
  const source = new EventSource('/api/download-rate')
  let stale
  function clear() {
    clearTimeout(stale)
    samples.value = []
  }
  source.onmessage = ({ data }) => {
    if (!/^\d{1,19}$/.test(data)) return
    samples.value = [...samples.value.slice(-29), Number(data)]
    clearTimeout(stale)
    stale = setTimeout(clear, 5000)
  }
  // Keep the graph across short EventSource reconnects. The stale timer covers longer gaps.
  onCleanup(() => {
    source.close()
    clear()
  })
}, { immediate: true })

// Anchor the newest point on the right. Leave unsampled time empty.
const trace = computed(() => {
  const values = samples.value
  if (values.length < 2) return ''
  const peak = Math.max(1, ...values)
  const points = values.map((v, i) => [150 - (values.length - i - 1) * 5, 25 - 22 * v / peak])
  let path = 'M' + points[0].join(' ')
  for (let i = 1; i < points.length; ++i) {
    const [x, y] = points[i]
    path += ` C${x - 2.5} ${points[i - 1][1]} ${x - 2.5} ${y} ${x} ${y}`
  }
  return path
})
</script>

<template>
  <div class="cg-rate" :title="live == null && average != null ? t('最近 15 秒的平均速度') : undefined">
    <span class="cg-rate-label">
      <CgIcon name="up" :size="14" />{{ label }}
    </span>
    <bdi class="cg-rate-value" dir="ltr">
      <span class="sr-only">{{ parts[1] ? parts.join(' ') + '/s' : parts[0] }}</span>
      <span :class="['cg-digits', { 'is-long': parts[0].length > 5 }]" aria-hidden="true">
        <span v-for="(digit, i) in parts[0]" :key="parts[0].length - i" class="cg-digit">
          <Transition name="cg-roll"><span :key="digit">{{ digit }}</span></Transition>
        </span>
      </span>
      <span v-if="parts[1]" class="cg-rate-unit" aria-hidden="true">{{ parts[1] }}/s</span>
    </bdi>
    <svg class="cg-rate-history" viewBox="0 0 150 28" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id="cg-rate-fill" x2="0" y2="1">
          <stop stop-color="currentColor" stop-opacity=".38" />
          <stop offset="1" stop-color="currentColor" stop-opacity="0" />
        </linearGradient>
      </defs>
      <path v-if="trace" :d="trace + ' V28 H' + (155 - samples.length * 5) + ' Z'" fill="url(#cg-rate-fill)" />
      <path :d="trace || 'M0 25 H150'" fill="none" stroke="currentColor" :opacity="trace ? .8 : .16" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" vector-effect="non-scaling-stroke" />
    </svg>
  </div>
</template>
