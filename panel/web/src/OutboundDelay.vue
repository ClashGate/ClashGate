<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from './i18n.js'
import { usePanel } from './composables/usePanel.js'
import { postForm } from './composables/api.js'
import CgSpinner from './CgSpinner.vue'

const { state } = usePanel()
const nodes = ref([])
const groups = ref([])
const scope = ref('all')
const selected = computed(() => groups.value.find((g) => g.id === scope.value))
const providers = computed(() => [...new Set(nodes.value.map(n => n.provider).filter(Boolean))])
const rows = computed(() => {
  if (selected.value) return selected.value.rows
  if (scope.value === 'cluster') return nodes.value.filter(n => n.cluster)
  if (scope.value.startsWith('p:')) return nodes.value.filter(n => n.provider === scope.value.slice(2))
  return nodes.value
})
const error = ref('')
const partial = ref(false)
const loading = ref(false)
const running = ref(false)
const progress = ref('')
let controller
async function call(params, signal) {
  const { data } = await postForm('/api/outbound-delay', params, { csrf: state.csrf, signal })
  if (!data?.ok) throw new Error(data?.msg || t('操作失败'))
  return data
}

function cancel() {
  controller?.abort()
  controller = null
  loading.value = running.value = false
  progress.value = ''
  for (const row of rows.value) row.busy = false
}

async function refresh() {
  cancel()
  const job = new AbortController()
  controller = job
  loading.value = true
  error.value = ''
  partial.value = false
  try {
    const data = await call({ list: '1' }, job.signal)
    if (job.signal.aborted) return
    nodes.value = data.nodes
    groups.value = data.groups.map(g => ({
      id: 'g:' + g.name, name: g.name,
      rows: [...new Set(g.members)].map(name => ({ name })),
    }))
    partial.value = data.providersUnavailable
    scope.value = 'all'
  } catch (e) {
    if (!job.signal.aborted) {
      error.value = e.message
      nodes.value = []
      groups.value = []
      scope.value = 'all'
    }
  } finally {
    if (controller === job) loading.value = false
  }
}

async function measure(single) {
  if (loading.value || running.value) return
  const job = new AbortController()
  controller = job
  const targets = single ? [single] : rows.value
  const group = selected.value
  running.value = true
  error.value = ''
  for (const row of targets) row.delay = null
  try {
    if (group) {
      for (const row of targets) row.busy = true
      const { delays } = await call({ name: group.name, group: '1' }, job.signal)
      if (!job.signal.aborted) {
        for (const row of targets) row.delay = Object.hasOwn(delays, row.name) ? delays[row.name] : 0
      }
    } else {
      let next = 0
      let done = 0
      async function worker() {
        while (!job.signal.aborted && next < targets.length) {
          const row = targets[next++]
          row.busy = true
          try {
            const data = await call({ name: row.name, provider: row.provider || '' }, job.signal)
            if (!job.signal.aborted) row.delay = data.delay
          } catch (e) {
            if (!job.signal.aborted) error.value = e.message
          } finally {
            if (!job.signal.aborted) {
              row.busy = false
              progress.value = ++done + ' / ' + targets.length
            }
          }
        }
      }
      await Promise.all(Array.from({ length: Math.min(4, targets.length) }, worker))
    }
  } catch (e) {
    if (!job.signal.aborted) error.value = e.message
  } finally {
    if (controller === job) {
      for (const row of targets) row.busy = false
      running.value = false
      progress.value = ''
    }
  }
}

onMounted(refresh)
onUnmounted(cancel)
watch(() => state.pending_reload_count, (count, old) => {
  if (old && !count) refresh()
})
</script>

<template>
  <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4">
    <div class="flex items-center justify-between gap-2">
      <h2 class="text-base font-bold text-slate-900">{{ t('出站延迟测试') }}</h2>
      <button type="button" :disabled="loading || running" class="cg-btn-sm cg-btn-secondary" @click="refresh">
        <CgSpinner v-if="loading" :size="13" inherit />{{ t('刷新') }}
      </button>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <select v-model="scope" :disabled="running || loading" :aria-label="t('测试范围')"
        class="cg-input h-10 flex-1 min-w-0 max-w-full px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900">
        <option value="all">{{ t('全部已生效出站') }}</option>
        <option v-if="nodes.some(n => n.cluster)" value="cluster">{{ t('集群出站') }}</option>
        <optgroup v-if="providers.length" :label="t('外部订阅源 (proxy-providers)')">
          <option v-for="name in providers" :key="name" :value="'p:' + name">{{ name }}</option>
        </optgroup>
        <optgroup v-if="groups.length" :label="t('策略组')">
          <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }}</option>
        </optgroup>
      </select>
      <button v-if="running" type="button" class="cg-btn-sm cg-btn-secondary" @click="cancel">{{ progress }} {{ t('取消') }}</button>
      <button v-else type="button" class="cg-btn-primary cg-btn-sm" :disabled="loading || !rows.length" @click="measure()">
        {{ selected ? t('测试策略组') : t('全部测试') }}
      </button>
    </div>
    <p v-if="error || partial" role="alert" class="text-xs text-amber-700">{{ error || t('订阅源暂不可用') }}</p>
    <p v-if="!rows.length && !loading && !error" class="text-xs text-slate-500">{{ t('暂无可测试的出站') }}</p>
    <div v-if="rows.length" class="divide-y divide-slate-100 max-h-80 overflow-y-auto">
      <div v-for="row in rows" :key="JSON.stringify([row.provider, row.name])" class="flex gap-3 items-center py-2.5">
        <div class="min-w-0 flex-1">
          <div class="cg-wrap text-sm font-semibold text-slate-900">{{ row.name }}</div>
          <div v-if="row.provider || row.cluster" class="cg-wrap text-xs text-slate-500">{{ row.provider || t('集群出站') }}</div>
        </div>
        <CgSpinner v-if="row.busy" :size="14" />
        <span v-else-if="row.delay != null" class="text-xs font-semibold tabular-nums" :class="row.delay ? 'text-emerald-700' : 'text-rose-600'">
          {{ row.delay ? row.delay + ' ms' : t('超时或不可达') }}
        </span>
        <button v-if="!selected" type="button" class="cg-btn-sm cg-btn-secondary" :disabled="running || loading" @click="measure(row)">{{ t('测延迟') }}</button>
      </div>
    </div>
    <p class="text-xs text-slate-500">{{ t('从服务器经出站访问 www.gstatic.com，超时 5 秒') }}</p>
  </section>
</template>
