<script setup>
import { CgSelectLabel } from '../CgSelectLabel.js'
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import { t } from '../i18n.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'
import { vCgDialog } from '../dialog.js'

const {
  state,
  busyKey,
  copiedKey,
  showToast,
  ADV_FIELDS, visibleFields,
  PROTOCOLS,
  inboundForm,
  showAddInboundModal,
  openAddInboundModal,
  closeAddInboundModal,
  currentProtocol,
  sniEditable,
  copyRaw,
  submitAddInbound,
  resetInboundPassword,
  deleteInbound,
  clusterNodes,
  clusterNodesLoading,
  clusterNodesError,
  clusterMemberCount,
  loadClusterNodes,
  isClusterNodeAdded,
  addClusterNodeToClient,
  removeClusterNodeFromClient,
} = usePanel()

function copyClusterNodeConfig(member, item) {
  if (item.pending_reload || item.pending_delete) {
    showToast(t('该节点尚未在对方生效，请先在对方面板点「应用配置」再复制'), false)
    return
  }
  if (!item.single_config) {
    showToast(t('对方版本过低，请先将其升级至 v1.61 及以上后再复制节点配置'), false)
    return
  }
  copyRaw(item.single_config, `cluster-${member.instance}:${item.key}`)
}

const orphanClusterClientNodes = computed(() => {
  const saved = state.cluster_client_nodes || []
  if (!saved.length) return []
  if (clusterNodesLoading.value && !clusterNodes.value.length) return []
  const visible = new Set()
  for (const m of clusterNodes.value || []) {
    if (!m.ok || !m.instance) continue
    for (const it of m.nodes || []) {
      if (it && it.key && !it.pending_delete) visible.add(`${m.instance}:${it.key}`)
    }
  }
  return saved.filter((n) => !visible.has(n.id))
})

// A node that is not applied yet is not served (its draft credentials would not work): ask the
// user to apply first instead of copying. The server sends no config for such nodes either.
const hasPendingNode = computed(() => state.inbounds.some((i) => i.pending_reload))
function copyNodeConfig(item) {
  if (item.pending_reload || !item.single_config) {
    showToast(t('节点还没有生效，请先点顶部「应用配置」再复制'), false)
    return
  }
  copyRaw(item.single_config, `single-${item.key}`)
}
function copyAllNodeConfigs() {
  if (hasPendingNode.value) {
    showToast(t('有节点还没有生效，请先点顶部「应用配置」再复制'), false)
    return
  }
  copyRaw(state.all_proxies_yaml, 'all-proxies')
}

// One state per node: header counts them; each row uses the protocol tag's flowing border
// (no per-row status pill). Pending reload/delete wins over running so rows and counts agree.
function nodeState(item) {
  if (item.pending_reload || item.pending_delete) return 'pending'
  return item.listening ? 'live' : 'down'
}
function nodeStateText(item) {
  if (item.pending_delete) return t('待删除')
  if (item.pending_reload) return t('待应用')
  return item.listening ? t('运行中') : t('未运行')
}
const nodeCounts = computed(() => {
  const c = { live: 0, pending: 0, down: 0 }
  for (const i of state.inbounds) c[nodeState(i)] += 1
  return c
})

function fieldPlaceholder(key) {
  if (key === 'host') return t('留空使用本机域名')
  if (key === 'fallback') return t('留空不启用')
  if (key === 'httpmask_host') return t('留空随机抽取内置域名')
  if (key === 'conns') return t('留空随机 2–4')
  if (key === 'padding_rate') return t('留空随机 0.01–0.05')
  return t('留空自动生成')
}

// Smooth height animation when switching protocols inside the modal.
const optWrapEl = ref(null)
const optInnerEl = ref(null)
let optRo = null
watch([optWrapEl, optInnerEl], ([wrap, inner]) => {
  if (optRo) {
    optRo.disconnect()
    optRo = null
  }
  if (typeof ResizeObserver === 'undefined' || !wrap || !inner) return
  optRo = new ResizeObserver(() => {
    const w = optWrapEl.value
    const inn = optInnerEl.value
    if (!w || !inn) return
    w.style.height = `${inn.offsetHeight}px`
  })
  optRo.observe(inner)
})
onUnmounted(() => {
  if (optRo) optRo.disconnect()
})

onMounted(() => {
  if (clusterMemberCount.value) loadClusterNodes()
})
</script>

<template>
  <div id="nodes-panel" class="space-y-4">
    <!-- Inbound nodes -->
    <section class="cg-nodes-list cg-surface rounded-2xl p-5 sm:p-6">
      <div class="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div class="flex items-center gap-2.5 flex-wrap min-w-0">
          <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('入站节点') }}</h2>
          <div class="cg-node-sum">
            <span class="cg-node-count is-live" :class="{ 'is-zero': !nodeCounts.live }" :title="t('当前生效的节点数')">
              {{ t('运行中') }} <bdi dir="ltr">{{ nodeCounts.live }}</bdi>
            </span>
            <span v-if="nodeCounts.pending" class="cg-node-count is-pending">
              {{ t('待应用') }} <bdi dir="ltr">{{ nodeCounts.pending }}</bdi>
            </span>
            <span v-if="nodeCounts.down" class="cg-node-count is-down">
              {{ t('未运行') }} <bdi dir="ltr">{{ nodeCounts.down }}</bdi>
            </span>
          </div>
        </div>
        <div class="flex items-center gap-2 flex-wrap">
          <button
            v-if="state.inbounds.length > 0"
            type="button"
            @click="copyAllNodeConfigs"
            class="cg-btn-sm cg-btn-secondary"
          >
            <CgIcon v-if="copiedKey === 'all-proxies'" name="check" :size="13" />{{ copiedKey === 'all-proxies' ? t('已复制全部') : t('复制全部配置') }}
          </button>
          <button
            id="add-node-btn"
            type="button"
            @click="openAddInboundModal"
            class="cg-btn-sm cg-btn-primary"
          >
            {{ t('添加节点') }}
          </button>
        </div>
      </div>

      <div
        v-if="state.inbounds.length === 0"
        class="cg-empty py-8 px-4 rounded-2xl border border-dashed border-slate-200 bg-slate-50/40 text-center text-sm text-slate-500"
      >
        {{ t('暂无入站节点，请先添加节点') }}
      </div>

      <TransitionGroup v-else tag="div" name="cg-row" class="divide-y divide-slate-100 border border-slate-200/80 rounded-2xl overflow-hidden">
        <div
          v-for="item in state.inbounds"
          :key="item.key"
          class="p-4 transition flex flex-wrap items-center justify-between gap-3"
          :class="item.pending_delete ? 'bg-slate-50/70' : 'hover:bg-emerald-50/35'"
        >
          <div class="space-y-1 min-w-0 flex-[1_1_12rem]">
            <div class="flex items-center gap-2 flex-wrap">
              <span
                class="font-bold text-sm cg-wrap"
                :class="item.pending_delete ? 'text-slate-400 line-through' : 'text-slate-900'"
              >{{ item.name }}</span>
              <span class="cg-node-proto" :class="`is-${nodeState(item)}`" :data-protocol="item.kind" :title="nodeStateText(item)">
                {{ item.kind_label }}<span class="sr-only">: {{ nodeStateText(item) }}</span>
              </span>
            </div>
            <div class="text-xs text-slate-500 tabular-nums flex items-center gap-x-4 gap-y-1 flex-wrap">
              <span>{{ t('端口') }} <bdi dir="ltr" class="font-mono">{{ item.port }}</bdi></span>
              <template v-if="!item.pending_delete">
                <span :title="item.traffic_detail || ''">
                  {{ t('流量') }} <bdi dir="ltr" class="font-mono">{{ item.traffic_display || '0 B' }}</bdi>
                </span>
              </template>
            </div>
          </div>

          <div v-if="item.pending_delete" class="text-xs text-slate-500">
            {{ t('点顶部「应用配置」后删除') }}
          </div>
          <div v-else class="flex items-center gap-2 flex-wrap min-w-0 max-w-full">
            <button
              type="button"
              @click="copyNodeConfig(item)"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgIcon v-if="copiedKey === `single-${item.key}`" name="check" :size="13" />
              <CgIcon v-else name="copy" :size="13" />{{ copiedKey === `single-${item.key}` ? t('已复制') : t('复制配置') }}
            </button>
            <button
              v-if="item.can_reset_password"
              type="button"
              :disabled="busyKey === `rst-${item.key}`"
              @click="resetInboundPassword(item)"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgSpinner v-if="busyKey === `rst-${item.key}`" :size="13" /><CgIcon v-else name="key" :size="13" />{{ busyKey === `rst-${item.key}` ? t('重置中…') : t('重置密码') }}
            </button>
            <button
              type="button"
              :disabled="busyKey === `del-${item.key}`"
              @click="deleteInbound(item)"
              class="cg-btn-sm cg-btn-danger"
            >
              <CgSpinner v-if="busyKey === `del-${item.key}`" :size="13" inherit /><CgIcon v-else name="trash" :size="13" />{{ busyKey === `del-${item.key}` ? t('删除中…') : t('删除') }}
            </button>
          </div>
        </div>
      </TransitionGroup>
    </section>

    <!-- Cluster member nodes -->
    <section
      v-if="clusterMemberCount > 0 || (state.cluster_client_nodes && state.cluster_client_nodes.length > 0)"
      id="cluster-nodes-section"
      class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4"
    >
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-2.5 flex-wrap min-w-0">
          <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('集群成员节点') }}</h2>
          <span
            v-if="state.cluster_client_nodes && state.cluster_client_nodes.length"
            class="px-2 py-0.5 text-xs font-medium rounded-full bg-slate-100 text-slate-600 border border-slate-200/80 tabular-nums"
          >
            {{ t('已加入客户端 {n}', { n: state.cluster_client_nodes.length }) }}
          </span>
        </div>
        <button
          v-if="clusterMemberCount > 0"
          id="cluster-nodes-refresh"
          type="button"
          :disabled="clusterNodesLoading"
          @click="loadClusterNodes"
          class="cg-btn-sm cg-btn-secondary"
        >
          <CgSpinner v-if="clusterNodesLoading" :size="13" />
          <CgIcon v-else name="refresh" :size="13" />
          <span>{{ clusterNodesLoading ? t('刷新中…') : t('刷新') }}</span>
        </button>
      </div>

      <div
        v-if="clusterNodesError"
        role="alert"
        class="rounded-xl bg-rose-50 border border-rose-200/80 px-4 py-3 text-xs text-rose-700"
      >
        {{ clusterNodesError }}
      </div>

      <div
        v-if="clusterNodesLoading && !clusterNodes.length"
        class="space-y-3"
        aria-busy="true"
        :aria-label="t('正在获取集群成员节点…')"
      >
        <div v-for="n in 2" :key="n" class="rounded-2xl border border-slate-200/80 overflow-hidden">
          <div class="px-4 py-3 bg-slate-50/70 border-b border-slate-200/70 flex items-center justify-between gap-2">
            <div class="cg-skeleton h-4 w-32 rounded-md"></div>
            <div class="cg-skeleton h-3.5 w-16 rounded-md"></div>
          </div>
          <div class="px-4 py-3 flex items-center justify-between gap-3">
            <div class="flex items-center gap-2.5 flex-1">
              <div class="cg-skeleton h-5 w-16 rounded-md"></div>
              <div class="cg-skeleton h-4 w-28 rounded-md"></div>
            </div>
            <div class="cg-skeleton h-7 w-16 rounded-lg"></div>
          </div>
        </div>
      </div>

      <div v-else-if="clusterNodes.length" class="space-y-3">
        <div
          v-for="m in clusterNodes"
          :key="m.instance || m.id || m.name"
          class="rounded-2xl border border-slate-200/80 overflow-hidden"
        >
          <div class="px-4 py-3 bg-slate-50/70 border-b border-slate-200/70 flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 flex-wrap min-w-0">
              <span class="font-bold text-sm text-slate-900 cg-wrap">{{ m.name || m.url }}</span>
              <span
                v-if="m.product === 'singgate'"
                class="px-2 py-0.5 text-[11px] font-semibold rounded-md border"
                :class="m.ok ? 'bg-emerald-50 text-emerald-700 border-emerald-200/80' : 'bg-amber-50 text-amber-800 border-amber-200/80'"
              >SingGate</span>
            </div>
            <span v-if="m.ok" class="text-xs text-slate-500 tabular-nums">{{ t('{n} 个节点', { n: (m.nodes || []).filter(n => !n.incompatible).length }) }}</span>
            <span v-else-if="m.reason === 'old_version'" class="text-xs text-amber-700">{{ t('版本过低') }}</span>
            <span v-else class="text-xs text-amber-700">{{ t('暂无法获取节点') }}</span>
          </div>

          <div v-if="!m.ok" class="px-4 py-3 text-xs text-slate-500">
            {{ m.reason === 'old_version' ? t('对方版本过低，请升级至 v1.60 及以上版本后重试。') : (m.error || t('对方暂不可达，或面板版本较旧暂不支持节点列表接口。')) }}
          </div>
          <div v-else-if="!(m.nodes || []).length" class="px-4 py-3 text-xs text-slate-500">
            {{ t('无节点') }}
          </div>
          <div v-else-if="!(m.nodes || []).some(n => !n.incompatible)" class="px-4 py-3 text-xs text-slate-500">
            {{ t('所有节点均不兼容') }}
          </div>
          <div v-else class="divide-y divide-slate-100">
            <div
              v-for="item in (m.nodes || []).filter(n => !n.incompatible)"
              :key="(m.instance || m.name) + ':' + item.key"
              class="px-4 py-3 transition flex flex-wrap items-center justify-between gap-3"
              :class="item.pending_delete ? 'bg-slate-50/60' : 'hover:bg-emerald-50/35'"
            >
              <div class="space-y-1 min-w-0 flex-[1_1_12rem]">
                <div class="flex items-center gap-2 flex-wrap">
                  <span
                    class="font-bold text-sm cg-wrap"
                    :class="item.pending_delete ? 'text-slate-400 line-through' : 'text-slate-900'"
                  >{{ item.name }}</span>
                  <span class="cg-node-proto" :class="`is-${nodeState(item)}`" :data-protocol="item.kind" :title="nodeStateText(item)">
                    {{ item.kind_label }}<span class="sr-only">: {{ nodeStateText(item) }}</span>
                  </span>
                </div>
                <div class="text-xs text-slate-500 tabular-nums flex items-center gap-x-4 gap-y-1 flex-wrap">
                  <span>{{ t('端口') }} <bdi dir="ltr" class="font-mono">{{ item.port }}</bdi></span>
                  <template v-if="!item.pending_delete">
                    <span :title="item.traffic_detail || ''">
                      {{ t('流量') }} <bdi dir="ltr" class="font-mono">{{ item.traffic_display || '0 B' }}</bdi>
                    </span>
                  </template>
                </div>
              </div>

              <div v-if="!item.pending_delete" class="flex items-center gap-2 flex-wrap min-w-0 max-w-full">
                <button
                  type="button"
                  @click="copyClusterNodeConfig(m, item)"
                  class="cg-btn-sm cg-btn-secondary"
                >
                  <CgIcon v-if="copiedKey === `cluster-${m.instance}:${item.key}`" name="check" :size="13" />{{ copiedKey === `cluster-${m.instance}:${item.key}` ? t('已复制') : t('复制配置') }}
                </button>
                <button
                  v-if="!isClusterNodeAdded(m, item)"
                  type="button"
                  :disabled="busyKey === `cl-add-${m.instance}:${item.key}`"
                  @click="addClusterNodeToClient(m, item)"
                  class="cg-btn-sm cg-btn-primary"
                >
                  <CgSpinner v-if="busyKey === `cl-add-${m.instance}:${item.key}`" :size="13" light />{{ busyKey === `cl-add-${m.instance}:${item.key}` ? t('添加中…') : t('添加到客户端') }}
                </button>
                <button
                  v-else
                  type="button"
                  :disabled="busyKey === `cl-del-${m.instance}:${item.key}`"
                  @click="removeClusterNodeFromClient(m, item)"
                  class="cg-btn-sm cg-btn-danger"
                >
                  <CgSpinner v-if="busyKey === `cl-del-${m.instance}:${item.key}`" :size="13" inherit />{{ busyKey === `cl-del-${m.instance}:${item.key}` ? t('移出中…') : t('移出客户端') }}
                </button>
              </div>
            </div>
            <div v-if="(m.nodes || []).some(n => n.incompatible)" class="px-4 py-2.5 text-xs text-slate-400">
              {{ t('其他节点不兼容') }}
            </div>
          </div>
        </div>
      </div>

      <div
        v-else-if="!clusterNodesError && !orphanClusterClientNodes.length"
        class="py-6 text-center text-xs text-slate-500"
      >
        {{ t('暂无集群成员节点') }}
      </div>

      <!-- Offline / removed cluster member nodes still present in this server's client subscription -->
      <div
        v-if="orphanClusterClientNodes.length"
        id="cluster-client-orphans"
        class="rounded-2xl border border-slate-200/80 overflow-hidden"
      >
        <div class="px-4 py-3 bg-slate-50/70 border-b border-slate-200/70 flex flex-wrap items-center justify-between gap-2">
          <span class="font-bold text-xs text-slate-700">{{ t('已加入客户端的其他集群节点') }}</span>
          <span class="text-xs text-slate-500 tabular-nums">{{ t('{n} 个节点', { n: orphanClusterClientNodes.length }) }}</span>
        </div>
        <div class="divide-y divide-slate-100">
          <div
            v-for="cn in orphanClusterClientNodes"
            :key="cn.id"
            class="px-4 py-3 transition hover:bg-emerald-50/35 flex flex-wrap items-center justify-between gap-3"
          >
            <div class="space-y-1 min-w-0 flex-[1_1_12rem]">
              <div class="flex items-center gap-2 flex-wrap">
                <span class="font-bold text-sm text-slate-900 cg-wrap">{{ cn.name }}</span>
                <span class="cg-node-proto is-live">{{ cn.kind_label || cn.kind }}</span>
              </div>
              <div class="text-xs text-slate-500 tabular-nums flex items-center gap-x-4 gap-y-1 flex-wrap">
                <span v-if="cn.member_name">{{ cn.member_name }}</span>
                <span v-if="cn.port">{{ t('端口') }} <bdi dir="ltr" class="font-mono">{{ cn.port }}</bdi></span>
              </div>
            </div>
            <div class="flex items-center gap-2 flex-wrap min-w-0 max-w-full">
              <button
                v-if="cn.single_config"
                type="button"
                @click="copyRaw(cn.single_config, `cluster-saved-${cn.id}`)"
                class="cg-btn-sm cg-btn-secondary"
              >
                <CgIcon v-if="copiedKey === `cluster-saved-${cn.id}`" name="check" :size="13" />{{ copiedKey === `cluster-saved-${cn.id}` ? t('已复制') : t('复制配置') }}
              </button>
              <button
                type="button"
                :disabled="busyKey === `cl-del-${cn.id}`"
                @click="removeClusterNodeFromClient(cn)"
                class="cg-btn-sm cg-btn-danger"
              >
                <CgSpinner v-if="busyKey === `cl-del-${cn.id}`" :size="13" inherit />{{ busyKey === `cl-del-${cn.id}` ? t('移出中…') : t('移出客户端') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Add node modal -->
    <Teleport to="body">
      <Transition name="cg-modal">
        <div
          v-if="showAddInboundModal"
          id="add-node-modal"
          class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
          @click.self="closeAddInboundModal"
        >
          <div
            v-cg-dialog
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-node-dialog-title"
            tabindex="-1"
            class="cg-modal-panel cg-nodes-add w-full max-w-lg max-h-[90vh] overflow-y-auto bg-white rounded-2xl border border-slate-200/90 p-5 sm:p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-2 flex-wrap">
                <h2 id="add-node-dialog-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('添加节点') }}</h2>
                <span v-if="!state.custom_server_enabled" class="px-2.5 py-0.5 text-xs font-medium rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200/60">
                  {{ t('安全默认策略') }}
                </span>
              </div>
              <button
                type="button"
                @click="closeAddInboundModal"
                class="cg-modal-close shrink-0"
                :aria-label="t('关闭')"
              ><CgIcon name="x" :size="16" /></button>
            </div>

            <form @submit.prevent="submitAddInbound">
              <div class="space-y-4">
                <div>
                  <label for="kind" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('协议类型') }}</label>
                  <select
                    id="kind"
                    data-autofocus
                    v-model="inboundForm.kind"
                    name="kind"
                    aria-describedby="protocol-desc"
                    class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                  >
                    <CgSelectLabel />
                    <!-- customOnly protocols (VLESS XHTTP) are listed only with the custom server on -->
                    <template v-for="p in PROTOCOLS" :key="p.value">
                      <option v-if="!p.customOnly || state.custom_server_enabled" :value="p.value">
                        {{ p.label }}
                      </option>
                    </template>
                  </select>
                  <p id="protocol-desc" class="mt-2 text-xs leading-5 text-slate-600">
                    {{ t(currentProtocol.desc) }}
                  </p>
                </div>

                <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label for="nm" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('节点名称') }}</label>
                    <input
                      id="nm"
                      v-model="inboundForm.name"
                      name="name"
                      :placeholder="t('留空使用协议名-端口')"
                      class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                    />
                  </div>
                  <div>
                    <label for="port" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('监听端口') }}</label>
                    <input
                      id="port"
                      v-model="inboundForm.port"
                      name="port"
                      inputmode="numeric"
                      :placeholder="t('留空随机端口')"
                      class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900 tabular-nums"
                    />
                  </div>
                </div>
              </div>

              <!-- Dynamic protocol options: animated smoothly to each protocol's natural height -->
              <div ref="optWrapEl" class="cg-opt-wrap">
                <div ref="optInnerEl" class="pb-1">
                  <div
                    v-if="sniEditable || ['tuic', 'trusttunnel', 'mieru', 'naive', 'sudoku', 'http', 'socks'].includes(inboundForm.kind) || (state.custom_server_enabled && (ADV_FIELDS[inboundForm.kind] || []).length)"
                    class="pt-4 space-y-4"
                  >
                    <div v-if="sniEditable">
                      <label for="sni" class="block text-xs font-semibold text-slate-700 mb-1.5">SNI</label>
                      <input
                        id="sni"
                        v-model="inboundForm.sni"
                        name="sni"
                        autocomplete="off"
                        spellcheck="false"
                        :placeholder="t('留空随机抽取内置域名')"
                        class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                      />
                    </div>

                    <!-- Transport options available in both server modes -->
                    <template v-if="inboundForm.kind === 'tuic'">
                      <div>
                        <label for="tuic_cc" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('拥塞控制') }}</label>
                        <select
                          id="tuic_cc"
                          v-model="inboundForm.tuic_cc"
                          name="tuic_cc"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option value="bbr">{{ t('bbr (默认)') }}</option>
                          <option value="cubic">cubic</option>
                          <option value="new_reno">new_reno</option>
                        </select>
                      </div>
                    </template>

                    <template v-else-if="inboundForm.kind === 'trusttunnel'">
                      <div>
                        <label for="tt_cc" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('拥塞控制') }}</label>
                        <select
                          id="tt_cc"
                          v-model="inboundForm.tt_cc"
                          name="tt_cc"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option value="bbr">{{ t('bbr (默认)') }}</option>
                          <option value="cubic">cubic</option>
                        </select>
                      </div>
                    </template>

                    <div v-else-if="inboundForm.kind === 'naive'">
                      <label for="naive_protocol" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('传输协议') }}</label>
                      <select
                        id="naive_protocol"
                        v-model="inboundForm.naive_protocol"
                        name="naive_protocol"
                        class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                      >
                        <CgSelectLabel />
                        <option value="https">{{ t('HTTPS（默认）') }}</option>
                        <option value="quic">QUIC (HTTP/3)</option>
                      </select>
                    </div>

                    <div v-else-if="inboundForm.kind === 'sudoku'" class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label for="sudoku_udp_mode" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('传输协议') }}</label>
                        <select
                          id="sudoku_udp_mode"
                          v-model="inboundForm.sudoku_udp_mode"
                          name="sudoku_udp_mode"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option value="on">{{ t('TCP + UDP（默认）') }}</option>
                          <option value="off">{{ t('仅 TCP') }}</option>
                          <option value="force">{{ t('仅 QUIC') }}</option>
                        </select>
                      </div>
                      <div>
                        <label for="sudoku_httpmask" class="block text-xs font-semibold text-slate-700 mb-1.5">HTTPMask</label>
                        <select
                          id="sudoku_httpmask"
                          v-model="inboundForm.sudoku_httpmask"
                          name="sudoku_httpmask"
                          :disabled="inboundForm.sudoku_udp_mode === 'force'"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900 disabled:opacity-60"
                        >
                          <CgSelectLabel />
                          <option value="0">{{ inboundForm.sudoku_udp_mode === 'force' ? t('仅 QUIC 时不可用') : t('关闭（默认）') }}</option>
                          <option value="1">{{ t('启用') }}</option>
                        </select>
                      </div>
                    </div>

                    <template v-else-if="inboundForm.kind === 'mieru'">
                      <div>
                        <label for="mieru_transport" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('传输协议') }}</label>
                        <select
                          id="mieru_transport"
                          v-model="inboundForm.mieru_transport"
                          name="mieru_transport"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option value="TCP">{{ t('TCP (默认)') }}</option>
                          <option value="UDP">UDP</option>
                        </select>
                      </div>
                    </template>

                    <template v-else-if="inboundForm.kind === 'http'">
                      <div>
                        <label for="http_tls" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('启用 TLS') }}</label>
                        <select
                          id="http_tls"
                          v-model="inboundForm.http_tls"
                          name="http_tls"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option value="1">{{ state.certs_present ? t('启用 (默认)') : t('启用') }}</option>
                          <option value="0">{{ state.certs_present ? t('不启用') : t('不启用 (默认)') }}</option>
                        </select>
                      </div>
                    </template>

                    <template v-else-if="inboundForm.kind === 'socks'">
                      <div>
                        <label for="socks_tls" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('启用 TLS') }}</label>
                        <select
                          id="socks_tls"
                          v-model="inboundForm.socks_tls"
                          name="socks_tls"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option value="1">{{ state.certs_present ? t('启用 (默认)') : t('启用') }}</option>
                          <option value="0">{{ state.certs_present ? t('不启用') : t('不启用 (默认)') }}</option>
                        </select>
                      </div>
                    </template>

                    <!-- Custom server: options locked by safe defaults can be typed in; blank = default -->
                    <div v-if="state.custom_server_enabled && (ADV_FIELDS[inboundForm.kind] || []).length" class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div v-for="f in visibleFields" :key="inboundForm.kind + f.key" :class="{ 'sm:col-span-2': f.wide }">
                        <label :for="'adv-' + f.key" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t(f.desc) }}</label>
                        <select
                          v-if="f.options"
                          :id="'adv-' + f.key"
                          v-model="inboundForm.adv[f.key]"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        >
                          <CgSelectLabel />
                          <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.desc) }}</option>
                        </select>
                        <input
                          v-else
                          :id="'adv-' + f.key"
                          v-model="inboundForm.adv[f.key]"
                          dir="ltr"
                          autocomplete="off"
                          spellcheck="false"
                          :type="f.step ? 'number' : 'text'"
                          :min="f.min"
                          :max="f.max"
                          :step="f.step"
                          :placeholder="fieldPlaceholder(f.key)"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900 font-mono"
                        />
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              <div class="flex items-center justify-end gap-2.5 pt-4">
                <button type="button" @click="closeAddInboundModal" class="cg-btn-secondary h-10 px-4 rounded-xl text-sm font-semibold inline-flex items-center justify-center cursor-pointer">{{ t('取消') }}</button>
                <button
                  type="submit"
                  :disabled="busyKey === 'add-inbound'"
                  class="cg-btn-primary h-10 px-5 rounded-xl disabled:opacity-50 text-sm font-semibold cursor-pointer inline-flex items-center justify-center gap-2"
                >
                  <CgSpinner v-if="busyKey === 'add-inbound'" :size="14" light />{{ busyKey === 'add-inbound' ? t('正在添加…') : t('添加入站节点') }}
                </button>
              </div>
            </form>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>
