<script setup>
import { computed } from 'vue'
import { t } from '../i18n.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'

const {
  state,
  showSubQrModal,
  zbUrlRevealed,
  zbSecretRevealed,
  subUrlRevealed,
  zbUrlEl,
  zbSecretEl,
  subUrlEl,
  revealZbUrl,
  revealZbSecret,
  revealSubUrl,
  busyKey,
  copiedKey,
  nodesOnlineText,
  copyRaw,
  resetSubUrl,
  resetZbSecret,
  selectTab,
} = usePanel()

const hostInfo = computed(() => state.host_info || {})

function fmtBytes(n) {
  const v = Number(n || 0)
  if (!v || v < 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let cur = v
  while (cur >= 1024 && i < units.length - 1) {
    cur /= 1024
    i += 1
  }
  return `${cur >= 100 ? cur.toFixed(0) : cur >= 10 ? cur.toFixed(1) : cur.toFixed(2)} ${units[i]}`
}

function fmtSysUptime(sec) {
  const s = Number(sec)
  if (!Number.isFinite(s) || s < 0) return '—'
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  const m = Math.floor((s % 3600) / 60)
  if (d > 0) return t('{d} 天 {h} 小时', { d, h })
  if (h > 0) return t('{h} 小时 {m} 分钟', { h, m })
  return t('{m} 分钟', { m: Math.max(1, m) })
}

function meterTone(pct) {
  const v = Number(pct || 0)
  if (v >= 92) return 'is-bad'
  if (v >= 80) return 'is-warn'
  return 'is-ok'
}

const ipStackLabel = computed(() => {
  const st = hostInfo.value.ip_stack
  if (st === 'dual') return t('双栈 IPv4 / IPv6')
  if (st === 'ipv6') return t('纯 IPv6')
  if (st === 'ipv4') return t('IPv4')
  return ''
})
</script>

<template>
  <div class="cg-home">
    <div class="cg-home-col">
      <!-- Client subscription link -->
      <section
        id="sub-card"
        class="cg-home-sub cg-surface-emerald rounded-2xl p-5 sm:p-6 flex flex-col gap-3.5"
      >
        <div class="flex items-center justify-between gap-3 flex-wrap">
          <div class="flex items-center gap-2.5">
            <span class="w-2.5 h-2.5 rounded-full bg-emerald-500"></span>
            <h2 class="text-base font-bold text-slate-900">{{ t('订阅链接') }}</h2>
            <span
              class="px-2.5 py-0.5 text-xs font-semibold rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200/70"
            >
              {{ t('ACL4SSR 自动同步') }}
            </span>
          </div>
          <div v-if="state.sub_url" class="cg-btn-row">
            <button
              type="button"
              @click="copyRaw(state.sub_url, 'sub-url')"
              class="cg-btn-primary cg-btn-sm"
            >
              <CgIcon v-if="copiedKey === 'sub-url'" name="check" :size="13" />{{ copiedKey === 'sub-url' ? t('已复制') : t('复制链接') }}
            </button>
            <button
              v-if="state.sub_url && state.sub_qr_data_url"
              id="sub-qr-btn"
              type="button"
              @click="showSubQrModal = true"
              class="cg-btn-sm cg-btn-secondary"
            >
              {{ t('二维码') }}
            </button>
            <button
              type="button"
              :disabled="busyKey === 'reset-sub'"
              @click="resetSubUrl"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgSpinner v-if="busyKey === 'reset-sub'" :size="13" />{{ busyKey === 'reset-sub' ? t('更换中…') : t('更换链接') }}
            </button>
            <a
              :href="state.sub_url"
              target="_blank"
              rel="noopener"
              class="cg-btn-sm cg-btn-secondary"
            >
              {{ t('查看配置') }}
            </a>
          </div>
        </div>

        <div>
          <div class="text-xs font-medium text-slate-500 mb-1.5">
            {{ t('导入 Clash / Mihomo 客户端即可使用') }}
          </div>
          <div
            id="sub-url"
            ref="subUrlEl"
            tabindex="0"
            role="button"
            :aria-expanded="subUrlRevealed ? 'true' : 'false'"
            @click="revealSubUrl"
            @keydown.enter.prevent="subUrlRevealed = !subUrlRevealed"
            @keydown.space.prevent="subUrlRevealed = !subUrlRevealed"
            @blur="subUrlRevealed = false"
            class="cg-input px-3.5 py-2.5 rounded-xl bg-[#f5f8fd] hover:bg-emerald-50/50 border border-emerald-100 font-mono text-xs transition cursor-pointer flex items-center justify-between gap-3"
            :class="subUrlRevealed ? 'text-slate-700 break-all select-all' : 'text-slate-500 tracking-widest select-none'"
          >
            <span class="min-w-0" :class="subUrlRevealed || !state.sub_url ? '' : 'truncate'">{{ !state.sub_url ? '/etc/clashgate/client/mihomo-client.yaml' : subUrlRevealed ? state.sub_url : '••••••••••••••••••••••••••••••••' }}</span>
            <CgIcon v-if="state.sub_url" :name="subUrlRevealed ? 'eyeOff' : 'eye'" :size="14" class="text-slate-400" />
          </div>
        </div>

        <div class="mt-auto pt-0.5 min-h-[28px] text-xs text-slate-500 flex items-center gap-1.5">
          <span>{{ t('本地客户端备份：') }}</span>
          <code class="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-mono text-xs">/etc/clashgate/client/</code>
        </div>
      </section>
    </div>

    <div class="cg-home-col">
      <!-- Zashboard control panel -->
      <section
        v-if="state.mode !== 'no-cert'"
        id="zashboard-card"
        class="cg-home-zb cg-surface rounded-2xl p-5 sm:p-6 flex flex-col gap-3.5"
      >
        <div class="flex items-center justify-between gap-3 flex-wrap">
          <div class="flex items-center gap-2.5">
            <span class="cg-live" :class="state.controller_listening ? 'is-ok' : 'is-warn'"></span>
            <h2 class="text-base font-bold text-slate-900">{{ t('Zashboard 控制面板') }}</h2>
            <span
              class="inline-flex items-center gap-1 px-2.5 py-0.5 text-xs font-semibold rounded-full tabular-nums"
              :class="
                state.controller_listening
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200/70'
                  : 'bg-amber-50 text-amber-700 border border-amber-200/70'
              "
            >
              {{ t('端口') }} <bdi dir="ltr">{{ state.controller_port }}</bdi> {{ state.controller_listening ? t('运行中') : t('未运行') }}
            </span>
          </div>
          <div class="cg-btn-row">
            <a
              v-if="state.zb_url"
              :href="state.zb_url"
              target="_blank"
              rel="noopener"
              class="cg-btn-primary cg-btn-sm"
            >
              {{ t('打开 Zashboard') }}
            </a>
            <button
              v-if="state.zb_url"
              type="button"
              @click="copyRaw(state.zb_url, 'zb-url')"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgIcon v-if="copiedKey === 'zb-url'" name="check" :size="13" />{{ copiedKey === 'zb-url' ? t('已复制地址') : t('复制地址') }}
            </button>
            <a
              href="/config/server.yaml"
              target="_blank"
              rel="noopener"
              class="cg-btn-sm cg-btn-secondary"
            >
              {{ t('服务端配置') }}
            </a>
          </div>
        </div>

        <div>
          <div class="text-xs font-medium text-slate-500 mb-1.5">{{ t('免填密钥直连地址 (HTTPS)') }}</div>
          <div
            id="zb-url"
            ref="zbUrlEl"
            tabindex="0"
            role="button"
            :aria-expanded="zbUrlRevealed ? 'true' : 'false'"
            @click="revealZbUrl"
            @keydown.enter.prevent="zbUrlRevealed = !zbUrlRevealed"
            @keydown.space.prevent="zbUrlRevealed = !zbUrlRevealed"
            @blur="zbUrlRevealed = false"
            class="cg-input px-3.5 py-2.5 rounded-xl bg-[#f5f8fd] hover:bg-emerald-50/50 border border-emerald-100 font-mono text-xs transition cursor-pointer flex items-center justify-between gap-3"
            :class="zbUrlRevealed ? 'text-slate-700 break-all select-all' : 'text-slate-500 tracking-widest select-none'"
          >
            <span class="min-w-0" :class="zbUrlRevealed || !state.zb_url ? '' : 'truncate'">{{ !state.zb_url ? '—' : zbUrlRevealed ? state.zb_url : '••••••••••••••••••••••••••••••••' }}</span>
            <CgIcon v-if="state.zb_url" :name="zbUrlRevealed ? 'eyeOff' : 'eye'" :size="14" class="text-slate-400" />
          </div>
        </div>

        <div class="mt-auto pt-0.5 min-h-[28px] flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span class="text-xs font-medium text-slate-500 shrink-0">{{ t('API 密钥 (Secret)：') }}</span>
            <code
              id="zb-secret"
              ref="zbSecretEl"
              tabindex="0"
              role="button"
              :aria-expanded="zbSecretRevealed ? 'true' : 'false'"
              @click="revealZbSecret"
              @keydown.enter.prevent="zbSecretRevealed = !zbSecretRevealed"
              @keydown.space.prevent="zbSecretRevealed = !zbSecretRevealed"
              @blur="zbSecretRevealed = false"
              class="cg-input px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-emerald-50/60 font-mono text-xs transition cursor-pointer"
              :class="zbSecretRevealed ? 'text-slate-800 break-all select-all' : 'text-slate-500 tracking-widest select-none'"
            >
              {{ !state.mihomo_secret ? '—' : zbSecretRevealed ? state.mihomo_secret : '••••••••••••' }}
            </code>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <button
              v-if="state.mihomo_secret"
              type="button"
              @click="copyRaw(state.mihomo_secret, 'zb-secret')"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgIcon v-if="copiedKey === 'zb-secret'" name="check" :size="13" />{{ copiedKey === 'zb-secret' ? t('已复制') : t('复制密钥') }}
            </button>
            <button
              type="button"
              :disabled="busyKey === 'reset-secret'"
              @click="resetZbSecret"
              class="cg-btn-sm cg-btn-secondary"
            >
              <CgSpinner v-if="busyKey === 'reset-secret'" :size="13" />{{ busyKey === 'reset-secret' ? t('重置中…') : t('重置 API 密钥') }}
            </button>
          </div>
        </div>
      </section>

      <!-- No-cert fallback card: quick link to Nodes tab -->
      <section v-else class="cg-home-zb cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-between gap-3.5">
        <div>
          <h2 class="text-base font-bold text-slate-900">{{ t('节点') }}</h2>
          <p class="text-xs text-slate-500 mt-1">{{ nodesOnlineText }}</p>
        </div>
        <button type="button" class="cg-btn-primary cg-btn-sm self-start" @click="selectTab('nodes')">
          {{ t('管理节点') }}
        </button>
      </section>
    </div>

    <!-- Host IP & System Info -->
    <section id="host-info-card" class="cg-home-host cg-surface rounded-2xl p-5 sm:p-6">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-4 border-b border-slate-100">
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="cg-rail-icon is-blue"><CgIcon name="server" :size="15" /></span>
          <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('服务器信息') }}</h2>
          <span
            v-if="ipStackLabel"
            class="px-2 py-0.5 text-[11px] font-semibold rounded-full bg-slate-100 text-slate-600 border border-slate-200/70"
          >{{ ipStackLabel }}</span>
        </div>
        <span v-if="hostInfo.hostname" class="text-xs font-mono text-slate-500 truncate" dir="ltr">{{ hostInfo.hostname }}</span>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-5 pt-4">
        <!-- Network & IP -->
        <div class="space-y-3 min-w-0">
          <div class="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <CgIcon name="globe" :size="13" />
            <span>{{ t('本机 IP 与接入') }}</span>
          </div>
          <div class="space-y-2">
            <div class="cg-host-row">
              <span class="cg-host-k">IPv4</span>
              <div class="flex items-center gap-2 min-w-0">
                <span class="cg-host-v font-mono truncate" dir="ltr">{{ hostInfo.ipv4 || '—' }}</span>
                <button
                  v-if="hostInfo.ipv4"
                  type="button"
                  @click="copyRaw(hostInfo.ipv4, 'host-ipv4')"
                  class="cg-btn-xs cg-btn-secondary shrink-0"
                ><CgIcon v-if="copiedKey === 'host-ipv4'" name="check" :size="12" />{{ copiedKey === 'host-ipv4' ? t('已复制') : t('复制') }}</button>
              </div>
            </div>
            <div class="cg-host-row">
              <span class="cg-host-k">IPv6</span>
              <div class="flex items-center gap-2 min-w-0">
                <span class="cg-host-v font-mono truncate" dir="ltr">{{ hostInfo.ipv6 || '—' }}</span>
                <button
                  v-if="hostInfo.ipv6"
                  type="button"
                  @click="copyRaw(hostInfo.ipv6, 'host-ipv6')"
                  class="cg-btn-xs cg-btn-secondary shrink-0"
                ><CgIcon v-if="copiedKey === 'host-ipv6'" name="check" :size="12" />{{ copiedKey === 'host-ipv6' ? t('已复制') : t('复制') }}</button>
              </div>
            </div>
            <div class="cg-host-row">
              <span class="cg-host-k">{{ hostInfo.is_ip_cert ? t('证书 IP') : t('绑定域名') }}</span>
              <div class="flex items-center gap-2 min-w-0">
                <span class="cg-host-v font-mono truncate" dir="ltr">{{ state.domain || '—' }}</span>
                <span
                  v-if="state.cert_days !== null && state.cert_days !== undefined"
                  class="shrink-0 px-2 py-0.5 text-[11px] font-semibold rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200/70 tabular-nums"
                >{{ t('证书剩余 {d} 天', { d: state.cert_days }) }}</span>
              </div>
            </div>
            <div class="cg-host-row">
              <span class="cg-host-k">{{ t('系统运行') }}</span>
              <span class="cg-host-v tabular-nums">{{ fmtSysUptime(hostInfo.sys_uptime_s) }}</span>
            </div>
          </div>
        </div>

        <!-- System & Resources -->
        <div class="space-y-3 min-w-0">
          <div class="flex items-center gap-1.5 text-xs font-semibold text-slate-500">
            <CgIcon name="cpu" :size="13" />
            <span>{{ t('系统与资源') }}</span>
          </div>
          <div class="space-y-2">
            <div class="cg-host-row">
              <span class="cg-host-k">{{ t('操作系统') }}</span>
              <span class="cg-host-v truncate" dir="ltr">{{ hostInfo.os_name || '—' }}</span>
            </div>
            <div class="cg-host-row">
              <span class="cg-host-k">{{ t('内核与架构') }}</span>
              <span class="cg-host-v font-mono truncate" dir="ltr">{{ hostInfo.kernel ? `${hostInfo.kernel} · ${hostInfo.arch}` : (hostInfo.arch || '—') }}</span>
            </div>
            <div class="cg-host-row">
              <span class="cg-host-k">CPU</span>
              <span class="cg-host-v truncate" dir="ltr">
                {{ hostInfo.cpu_cores ? `${hostInfo.cpu_cores} vCPU` : '—' }}<template v-if="hostInfo.cpu_model"> · {{ hostInfo.cpu_model }}</template>
              </span>
            </div>
            <div v-if="hostInfo.load_avg" class="cg-host-row">
              <span class="cg-host-k">{{ t('系统负载') }}</span>
              <span class="cg-host-v font-mono tabular-nums" dir="ltr">{{ hostInfo.load_avg }}</span>
            </div>
          </div>

          <div v-if="hostInfo.mem_total || hostInfo.disk_total" class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            <div v-if="hostInfo.mem_total" class="cg-meter-box">
              <div class="flex items-center justify-between gap-2 text-xs">
                <span class="font-semibold text-slate-600">{{ t('内存') }}</span>
                <span class="font-mono text-[11px] text-slate-500 tabular-nums" dir="ltr">{{ fmtBytes(hostInfo.mem_used) }} / {{ fmtBytes(hostInfo.mem_total) }} ({{ hostInfo.mem_pct }}%)</span>
              </div>
              <div class="cg-meter-track">
                <div class="cg-meter-fill" :class="meterTone(hostInfo.mem_pct)" :style="{ width: `${hostInfo.mem_pct}%` }"></div>
              </div>
            </div>
            <div v-if="hostInfo.disk_total" class="cg-meter-box">
              <div class="flex items-center justify-between gap-2 text-xs">
                <span class="font-semibold text-slate-600">{{ t('磁盘') }}</span>
                <span class="font-mono text-[11px] text-slate-500 tabular-nums" dir="ltr">{{ fmtBytes(hostInfo.disk_used) }} / {{ fmtBytes(hostInfo.disk_total) }} ({{ hostInfo.disk_pct }}%)</span>
              </div>
              <div class="cg-meter-track">
                <div class="cg-meter-fill" :class="meterTone(hostInfo.disk_pct)" :style="{ width: `${hostInfo.disk_pct}%` }"></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
