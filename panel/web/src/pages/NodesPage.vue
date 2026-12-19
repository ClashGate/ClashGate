<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { t } from '../i18n.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'

const {
  state,
  busyKey,
  copiedKey,
  showToast,
  ADV_FIELDS,
  PROTOCOLS,
  inboundForm,
  currentProtocol,
  currentDefaultName,
  sniEditable,
  copyRaw,
  submitAddInbound,
  resetInboundPassword,
  deleteInbound,
} = usePanel()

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

// Smooth height animation when switching protocols so the card fits each protocol naturally without snapping.
const optWrapEl = ref(null)
const optInnerEl = ref(null)
let optRo = null
let optReady = false
onMounted(() => {
  if (typeof ResizeObserver === 'undefined' || !optWrapEl.value || !optInnerEl.value) return
  optRo = new ResizeObserver(() => {
    const wrap = optWrapEl.value
    const inner = optInnerEl.value
    if (!wrap || !inner) return
    const h = inner.offsetHeight
    if (!optReady) {
      wrap.style.height = `${h}px`
      requestAnimationFrame(() => { optReady = true })
      return
    }
    wrap.style.height = `${h}px`
  })
  optRo.observe(optInnerEl.value)
})
onUnmounted(() => {
  if (optRo) optRo.disconnect()
})
</script>

<template>
  <div id="nodes-panel" class="cg-nodes">
    <!-- 入站节点 -->
    <section class="cg-nodes-list cg-surface rounded-2xl p-5 sm:p-6">
      <div class="flex items-center justify-between gap-2 mb-4">
        <div class="flex items-center gap-2.5 flex-wrap min-w-0">
          <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('入站节点') }}</h2>
          <div class="cg-node-sum">
            <span class="cg-node-count is-live" :class="{ 'is-zero': !nodeCounts.live }" :title="t('当前生效的节点数')">
              <span class="cg-node-dot"></span>{{ t('运行中') }} <bdi dir="ltr">{{ nodeCounts.live }}</bdi>
            </span>
            <span class="cg-node-count is-pending" :class="{ 'is-zero': !nodeCounts.pending }">
              <span class="cg-node-dot"></span>{{ t('待应用') }} <bdi dir="ltr">{{ nodeCounts.pending }}</bdi>
            </span>
            <span v-if="nodeCounts.down" class="cg-node-count is-down">
              <span class="cg-node-dot"></span>{{ t('未运行') }} <bdi dir="ltr">{{ nodeCounts.down }}</bdi>
            </span>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <button
            v-if="state.inbounds.length > 0"
            type="button"
            @click="copyAllNodeConfigs"
            class="cg-btn-sm cg-btn-secondary"
          >
            <CgIcon v-if="copiedKey === 'all-proxies'" name="check" :size="13" />{{ copiedKey === 'all-proxies' ? t('已复制全部') : t('复制全部配置') }}
          </button>
        </div>
      </div>

      <div
        v-if="state.inbounds.length === 0"
        class="cg-empty py-6 px-4 rounded-2xl border border-dashed border-slate-200 bg-slate-50/40 text-center text-sm text-slate-500"
      >
        {{ t('暂无入站节点，请先添加节点') }}
      </div>

      <div v-else class="divide-y divide-slate-100 border border-slate-200/80 rounded-2xl overflow-hidden">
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
              <span class="cg-node-proto" :class="`is-${nodeState(item)}`" :title="nodeStateText(item)">
                {{ item.kind_label }}<span class="sr-only">: {{ nodeStateText(item) }}</span>
              </span>
            </div>
            <div class="text-xs text-slate-500 tabular-nums">{{ t('端口') }} <bdi dir="ltr" class="font-mono">{{ item.port }}</bdi></div>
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
              <CgIcon v-if="copiedKey === `single-${item.key}`" name="check" :size="13" />{{ copiedKey === `single-${item.key}` ? t('已复制') : t('复制配置') }}
            </button>
            <button
              v-if="item.can_reset_password"
              type="button"
              :disabled="busyKey === `rst-${item.key}`"
              @click="resetInboundPassword(item)"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgSpinner v-if="busyKey === `rst-${item.key}`" :size="13" />{{ busyKey === `rst-${item.key}` ? t('重置中…') : t('重置密码') }}
            </button>
            <button
              type="button"
              :disabled="busyKey === `del-${item.key}`"
              @click="deleteInbound(item)"
              class="cg-btn-sm cg-btn-danger"
            >
              <CgSpinner v-if="busyKey === `del-${item.key}`" :size="13" inherit />{{ busyKey === `del-${item.key}` ? t('删除中…') : t('删除') }}
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- 添加节点 -->
    <section class="cg-nodes-add cg-surface rounded-2xl p-5 sm:p-6">
      <div class="flex items-center justify-between gap-2 mb-4">
        <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('添加节点') }}</h2>
        <span v-if="!state.custom_server_enabled" class="px-2.5 py-0.5 text-xs font-medium rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200/60">
          {{ t('安全默认策略') }}
        </span>
      </div>

      <form @submit.prevent="submitAddInbound">
        <div class="space-y-4">
          <div>
            <label for="kind" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('协议类型') }}</label>
            <select
              id="kind"
              v-model="inboundForm.kind"
              name="kind"
              class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
            >
              <!-- customOnly protocols (VLESS XHTTP) are listed only with the custom server on -->
              <template v-for="p in PROTOCOLS" :key="p.value">
                <option v-if="!p.customOnly || state.custom_server_enabled" :value="p.value">
                  {{ p.label }}
                </option>
              </template>
            </select>
            <p id="protocol-desc" class="mt-2 text-xs font-medium text-emerald-700 flex items-center gap-1.5">
              <span class="inline-block w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0"></span>
              <span>{{ currentProtocol.label }}：{{ t(currentProtocol.desc) }}</span>
            </p>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label for="nm" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('节点名称') }}</label>
              <input
                id="nm"
                v-model="inboundForm.name"
                name="name"
                :placeholder="t('默认 {name}', { name: currentDefaultName })"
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
          <div ref="optInnerEl">
            <div
              v-if="sniEditable || ['tuic', 'trusttunnel', 'mieru', 'http', 'socks'].includes(inboundForm.kind) || (state.custom_server_enabled && (ADV_FIELDS[inboundForm.kind] || []).length)"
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

              <!-- Non-locked protocol options (TUIC / TrustTunnel / Mieru / HTTP / SOCKS5) -->
              <template v-if="inboundForm.kind === 'tuic'">
                <div>
                  <label for="tuic_cc" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('拥塞控制') }}</label>
                  <select
                    id="tuic_cc"
                    v-model="inboundForm.tuic_cc"
                    name="tuic_cc"
                    class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                  >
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
                    <option value="bbr">{{ t('bbr (默认)') }}</option>
                    <option value="cubic">cubic</option>
                  </select>
                </div>
              </template>

              <template v-else-if="inboundForm.kind === 'mieru'">
                <div>
                  <label for="mieru_transport" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('传输协议') }}</label>
                  <select
                    id="mieru_transport"
                    v-model="inboundForm.mieru_transport"
                    name="mieru_transport"
                    class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                  >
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
                    <option value="1">{{ state.certs_present ? t('启用 (默认)') : t('启用') }}</option>
                    <option value="0">{{ state.certs_present ? t('不启用') : t('不启用 (默认)') }}</option>
                  </select>
                </div>
              </template>

              <!-- Custom server: options locked by safe defaults can be typed in; blank = default -->
              <div v-if="state.custom_server_enabled && (ADV_FIELDS[inboundForm.kind] || []).length" class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div v-for="f in ADV_FIELDS[inboundForm.kind]" :key="inboundForm.kind + f.key" :class="{ 'sm:col-span-2': f.wide }">
                  <label :for="'adv-' + f.key" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t(f.desc) }}</label>
                  <select
                    v-if="f.options"
                    :id="'adv-' + f.key"
                    v-model="inboundForm.adv[f.key]"
                    class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                  >
                    <option v-for="o in f.options" :key="o.value" :value="o.value">{{ t(o.desc) }}</option>
                  </select>
                  <input
                    v-else
                    :id="'adv-' + f.key"
                    v-model="inboundForm.adv[f.key]"
                    dir="ltr"
                    autocomplete="off"
                    spellcheck="false"
                    :placeholder="f.key === 'host' ? t('留空使用本机域名') : t('留空自动生成')"
                    class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900 font-mono"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>

        <button
          type="submit"
          :disabled="busyKey === 'add-inbound'"
          class="cg-btn-primary w-full h-10 mt-4 rounded-xl disabled:opacity-50 text-sm font-semibold cursor-pointer inline-flex items-center justify-center gap-2"
        >
          <CgSpinner v-if="busyKey === 'add-inbound'" :size="14" light />{{ busyKey === 'add-inbound' ? t('正在添加…') : t('添加入站节点') }}
        </button>
      </form>
    </section>
  </div>
</template>
