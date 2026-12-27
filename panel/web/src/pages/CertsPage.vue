<script setup>
import { ref } from 'vue'
import { t } from '../i18n.js'
import { usePanel } from '../composables/usePanel.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { vCgRadioGroup } from '../radio-group.js'
import { vCgDialog } from '../dialog.js'

const showGuide = ref(false)
const guideTab = ref('port')
function openGuide() {
  guideTab.value = certModeForm.mode
  showGuide.value = true
}

const {
  state,
  cfTokenRevealed,
  cfTokenEl,
  busyKey,
  certModeForm,
  certRegenLock,
  certTaskElapsed,
  certModeValue,
  certIsIp,
  certWarnDays,
  manual, target, panelURL, selectedHost, formatPanelURL,
  certModeLabel,
  certDomainDisplay,
  certIssuerDisplay,
  certExpiresDisplay,
  certDaysValue,
  certHoursValue,
  certIsTemp,
  certRegenDisabled,
  certTokenOnly,
  certFailureTime,
  submitCertMode,
  confirmCertRenew,
} = usePanel()
</script>

<template>
<div id="certs-panel" class="space-y-6">
          <!-- Certificate overview and status -->
          <section id="cert-status-card" class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div class="flex items-center gap-2.5 flex-wrap">
                <span
                  class="w-2.5 h-2.5 rounded-full"
                  :class="
                    !state.certs_present || !state.status.cert_expires
                      ? 'bg-slate-400'
                      : certIsTemp || (certDaysValue !== null && certDaysValue < certWarnDays)
                        ? 'bg-amber-500'
                        : 'bg-emerald-500'
                  "
                ></span>
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('HTTPS 证书管理') }}</h2>
                <span
                  class="px-2.5 py-0.5 text-xs font-semibold rounded-full border"
                  :class="
                    !state.certs_present || !state.status.cert_expires
                      ? 'bg-slate-50 text-slate-600 border-slate-200/80'
                      : certIsTemp
                        ? 'bg-amber-50 text-amber-700 border-amber-200/80'
                        : certDaysValue !== null && certDaysValue < certWarnDays
                          ? 'bg-amber-50 text-amber-700 border-amber-200/80'
                          : 'bg-emerald-50 text-emerald-700 border-emerald-200/70'
                  "
                >
                  {{
                    !state.certs_present || !state.status.cert_expires
                      ? t('未检测到证书')
                      : certIsTemp
                        ? t('临时自签证书')
                        : certDaysValue !== null && certDaysValue < certWarnDays
                          ? t('即将过期')
                          : t('有效')
                  }}
                </span>
              </div>
              <button
                v-if="state.mode !== 'no-cert' && certModeValue !== 'manual'"
                id="cert-renew"
                type="button"
                :disabled="!!busyKey || certRegenLock"
                @click="confirmCertRenew"
                class="cg-tool shrink-0 self-start sm:self-auto px-3 py-1.5 rounded-lg text-xs font-semibold border disabled:opacity-50 cursor-pointer inline-flex items-center gap-1.5 bg-white hover:bg-slate-50 border-slate-200 text-slate-800"
              >
                <CgSpinner v-if="busyKey === '/action/cert'" :size="14" />
                <CgIcon v-else name="refresh" :size="14" />
                <span>{{ busyKey === '/action/cert' ? t('正在申请证书…') : t('立即申请 / 续期') }}</span>
                <span v-if="busyKey === '/action/cert' && certTaskElapsed" class="tabular-nums text-slate-500">{{ certTaskElapsed }}s</span>
              </button>
            </div>

            <!-- Missing certificate empty state -->
            <div
              v-if="state.mode === 'no-cert' || !state.certs_present"
              id="cert-empty-notice"
              class="rounded-xl bg-amber-50/90 border border-amber-200/80 px-4 py-3 text-xs text-amber-900 leading-relaxed"
            >
              {{ t('当前未配置证书。可在下方选择 Cloudflare DNS、端口模式或手动证书。') }}
            </div>

            <!-- Manual certificate hint -->
            <div
              v-else-if="certModeValue === 'manual' && !state.manual_source?.cert"
              id="cert-manual-notice"
              class="rounded-xl bg-emerald-50 border border-emerald-200/80 px-4 py-3 text-xs text-emerald-900 leading-relaxed"
            >
              {{ t('上传的证书不会自动续期，请在到期前重新上传。') }}
            </div>

            <div v-if="certModeValue === 'manual' && state.manual_error" role="alert" class="rounded-xl bg-rose-50 p-3 text-sm text-rose-700">
              {{ t('外部证书同步失败') }} · {{ state.manual_error }}
            </div>
            <!-- 1.47: why the last automatic request failed (kept by certctl.sh until a request succeeds) -->
            <div
              v-if="state.cert_failure && certModeValue !== 'manual'"
              id="cert-failure-notice"
              role="alert"
              class="rounded-xl bg-rose-50 border border-rose-200/80 px-4 py-3 text-xs text-rose-700 leading-relaxed"
            >
              <div class="font-semibold">
                {{ certFailureTime ? t('最近一次申请证书失败（{time}）', { time: certFailureTime }) : t('最近一次申请证书失败') }}
              </div>
              <div class="mt-0.5">{{ state.cert_failure.reason }}</div>
              <div v-if="state.cert_failure.auto_fails >= 3" class="mt-1">{{ t('自动续期已失败 3 次，请排除原因后手动续期。') }}</div>
              <div v-else-if="state.cert_failure.auto_fails" class="mt-1">{{ t('自动续期失败，将稍后重试。') }}</div>
            </div>

            <!-- Certificate details field grid -->
            <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3.5">
              <div class="rounded-xl bg-[#f7f9fc] border border-slate-200/80 p-3.5">
                <div class="text-xs font-medium text-slate-500">{{ certIsIp ? t('IP 地址') : t('域名') }}</div>
                <div id="cert-domain" dir="ltr" class="mt-1.5 text-sm font-bold text-slate-900 font-mono break-all text-start">
                  {{ certDomainDisplay }}
                </div>
              </div>

              <div class="rounded-xl bg-[#f7f9fc] border border-slate-200/80 p-3.5">
                <div class="text-xs font-medium text-slate-500">{{ t('当前模式') }}</div>
                <div id="cert-current-mode" class="mt-1.5 text-sm font-bold text-slate-900">
                  {{ certModeLabel }}
                </div>
              </div>

              <div class="rounded-xl bg-[#f7f9fc] border border-slate-200/80 p-3.5">
                <div class="text-xs font-medium text-slate-500">{{ t('颁发者') }}</div>
                <div id="cert-issuer" class="mt-1.5 text-sm font-bold text-slate-900 break-all">
                  {{ certIssuerDisplay }}
                </div>
              </div>

              <div class="rounded-xl bg-[#f7f9fc] border border-slate-200/80 p-3.5">
                <div class="text-xs font-medium text-slate-500">{{ t('过期时间') }}</div>
                <div id="cert-expires" dir="ltr" class="mt-1.5 text-sm font-bold text-slate-900 font-mono tabular-nums text-start">
                  {{ certExpiresDisplay }}
                </div>
              </div>

              <div
                class="rounded-xl border p-3.5 sm:col-span-2 lg:col-span-1"
                :class="
                  certDaysValue !== null && certDaysValue < certWarnDays
                    ? 'bg-amber-50/80 border-amber-200/90'
                    : 'bg-[#f7f9fc] border-slate-200/80'
                "
              >
                <div
                  class="text-xs font-medium"
                  :class="certDaysValue !== null && certDaysValue < certWarnDays ? 'text-amber-800' : 'text-slate-500'"
                >
                  {{ t('剩余天数') }}
                </div>
                <div
                  id="cert-days"
                  class="mt-1.5 text-sm font-bold tabular-nums"
                  :class="certDaysValue !== null && certDaysValue < certWarnDays ? 'text-amber-900' : 'text-slate-900'"
                >
                  {{ certDaysValue === 0 && certHoursValue ? t('{n} 小时', { n: certHoursValue }) : certDaysValue !== null ? t('{n} 天', { n: certDaysValue }) : '—' }}
                </div>
              </div>
            </div>
          </section>

          <!-- Switch certificate mode & modal guide -->
          <div class="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <!-- Left: Certificate mode switch form -->
            <section id="cert-dns-form-card" class="lg:col-span-6 cg-surface rounded-2xl p-5 sm:p-6 space-y-4">
              <div>
                <div class="flex items-center gap-2.5">
                  <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('切换证书模式') }}</h2>
                </div>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                  {{ t('切换自动证书模式后会立即重新申请；仅在 DNS 模式下更换 Token 不会重新申请证书。') }}
                </p>
              </div>

              <form @submit.prevent="submitCertMode" class="space-y-4" novalidate>
                <div>
                  <label for="cert-mode-select" class="block text-xs font-semibold text-slate-700 mb-1.5">
                    {{ t('目标续证模式') }}
                  </label>
                  <div class="flex items-center gap-2">
                    <select
                      id="cert-mode-select"
                      v-model="certModeForm.mode"
                      name="cert_mode"
                      class="cg-input flex-1 min-w-0 h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                    >
                      <option value="ip">{{ t('IP 证书') }}</option>
                      <option value="port">{{ t('端口模式') }}</option>
                      <option value="dns">{{ t('Cloudflare DNS（推荐，免 80 端口）') }}</option>
                      <option value="manual">{{ t('手动证书（使用自己的证书文件）') }}</option>
                    </select>
                    <button
                      id="cert-guide-btn"
                      type="button"
                      class="cg-btn-sm cg-btn-secondary shrink-0 h-10 px-3 rounded-xl whitespace-nowrap cursor-pointer"
                      @click="openGuide"
                    >
                      {{ t('配置指引') }}
                    </button>
                  </div>
                </div>

                <label v-if="['port','dns'].includes(certModeForm.mode)" class="block text-xs font-semibold">
                  {{ t('域名') }}
                  <input v-model="target" placeholder="panel.example.com" dir="ltr" class="cg-input w-full h-10 mt-1.5 px-3 rounded-xl border border-slate-200 text-sm" />
                </label>
                <div v-if="certModeForm.mode === 'dns'">
                  <label for="cf-token" class="block text-xs font-semibold text-slate-700 mb-1.5">
                    {{ t('Cloudflare API Token') }}
                  </label>
                  <div id="cf-token-wrap" dir="ltr" class="relative">
                    <input
                      id="cf-token"
                      ref="cfTokenEl"
                      v-model="certModeForm.cf_token"
                      name="cf_token"
                      :type="cfTokenRevealed ? 'text' : 'password'"
                      autocomplete="off"
                      spellcheck="false"
                      dir="ltr"
                      :placeholder="t('请输入或粘贴具备 Zone.DNS 编辑权限的 Cloudflare API Token')"
                      class="cg-input w-full h-10 pl-3.5 pr-10 rounded-xl border border-emerald-100 bg-emerald-50/60 hover:bg-emerald-50 focus:bg-white font-mono text-xs transition"
                      :class="cfTokenRevealed ? 'text-slate-800' : 'text-slate-600 tracking-widest'"
                    />
                    <button
                      id="cf-token-eye"
                      type="button"
                      class="absolute inset-y-0 right-0 w-10 flex items-center justify-center rounded-r-xl text-slate-500 hover:text-slate-800 cursor-pointer"
                      :aria-label="cfTokenRevealed ? t('隐藏 Token') : t('显示 Token')"
                      :title="cfTokenRevealed ? t('隐藏 Token') : t('显示 Token')"
                      :aria-pressed="cfTokenRevealed ? 'true' : 'false'"
                      @click="cfTokenRevealed = !cfTokenRevealed"
                    >
                      <CgIcon :name="cfTokenRevealed ? 'eyeOff' : 'eye'" :size="16" />
                    </button>
                  </div>
                </div>

                <div v-else-if="certModeForm.mode === 'manual'" class="space-y-3">
                  <div v-cg-radio-group role="radiogroup" :aria-label="t('手动证书')" class="cg-segmented grid grid-cols-2 rounded-xl border border-slate-200 bg-slate-50 p-1">
                    <button v-for="kind in ['external','upload']" :key="kind" type="button" role="radio"
                      :aria-checked="manual.source === kind ? 'true' : 'false'" @click="manual.source = kind"
                      class="px-2 py-2 rounded-lg text-xs font-semibold transition cursor-pointer"
                      :class="manual.source === kind ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-500'">
                      {{ kind === 'external' ? t('服务器已有证书') : t('上传文件') }}
                    </button>
                  </div>
                  <template v-if="manual.source === 'external'">
                    <label class="block text-xs font-semibold">{{ t('证书链绝对路径') }}
                      <input v-model="manual.cert" class="cg-input w-full h-10 mt-1.5 px-3 rounded-xl border border-slate-200 text-sm" autocomplete="off" dir="ltr" placeholder="/etc/letsencrypt/live/example.com/fullchain.pem" />
                    </label>
                    <label class="block text-xs font-semibold">{{ t('私钥绝对路径') }}
                      <input v-model="manual.key" class="cg-input w-full h-10 mt-1.5 px-3 rounded-xl border border-slate-200 text-sm" autocomplete="off" dir="ltr" placeholder="/etc/letsencrypt/live/example.com/privkey.pem" />
                    </label>
                  </template>
                  <div v-else :key="manual.uploadId" class="space-y-3">
                    <label v-for="field in ['chainFile','keyFile']" :key="field" class="block text-xs font-semibold">
                      {{ field === 'chainFile' ? t('证书链') : t('私钥') }}
                      <input type="file" class="cg-file-input block mt-1.5 w-full text-xs rounded-xl border border-slate-200 bg-white text-slate-600 p-1.5 file:rounded-lg file:border-0 file:bg-slate-100 file:text-slate-700 hover:file:bg-slate-200 file:px-3 file:py-1.5 file:me-2 file:cursor-pointer file:font-semibold" accept=".pem,.crt,.key,.cer"
                        @change="manual[field] = $event.target.files?.[0] || null" />
                    </label>
                  </div>
                  <div v-if="manual.preview" class="space-y-2">
                    <div class="flex flex-wrap gap-2">
                      <button v-for="host in manual.preview.hosts" :key="host" type="button" @click="manual.host = host"
                        class="rounded-lg px-3 py-2 text-xs font-semibold break-all cursor-pointer" :class="manual.host === host ? 'cg-btn-primary' : 'cg-btn-secondary'" dir="ltr">{{ formatPanelURL(host) }}</button>
                    </div>
                    <label v-if="manual.preview.wild.length" class="block text-xs">{{ t('请输入具体域名') }} · {{ manual.preview.wild.join(', ') }}
                      <input v-model="manual.host" class="cg-input w-full h-10 mt-1.5 px-3 rounded-xl border border-slate-200 text-sm" placeholder="panel.example.com" />
                    </label>
                  </div>
                </div>
                <p v-if="selectedHost && !manual.preview?.hosts.includes(selectedHost)" class="text-xs leading-relaxed text-slate-600 break-all">{{ t('面板地址') }} · <b dir="ltr">{{ panelURL }}</b></p>
                <button
                  id="cert-mode-submit"
                  type="submit"
                  :disabled="certRegenDisabled"
                  class="cg-btn-primary w-full h-10 rounded-xl disabled:opacity-40 disabled:cursor-not-allowed text-sm font-semibold cursor-pointer inline-flex items-center justify-center gap-2"
                >
                  <CgSpinner v-if="manual.reading || certRegenLock" :size="14" light />
                  {{ manual.reading ? t('正在识别证书…') : certRegenLock ? t('正在处理…') :
                    certModeForm.mode === 'manual' && !manual.preview ? t('识别证书') :
                    certTokenOnly ? t('更新 Cloudflare API Token') : t('校验并切换') }}
                </button>
              </form>
            </section>
          </div>

          <Teleport to="body">
            <Transition name="cg-modal">
              <div
                v-if="showGuide"
                id="cert-guide-modal"
                class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
                @click.self="showGuide = false"
              >
                <div
                  v-cg-dialog
                  role="dialog"
                  aria-modal="true"
                  aria-labelledby="cert-guide-title"
                  tabindex="-1"
                  class="cg-modal-panel w-full max-w-lg bg-white rounded-2xl border border-slate-200/90 p-5 sm:p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
                  @keydown.esc="showGuide = false"
                >
                  <div class="flex items-center justify-between gap-2">
                    <h3 id="cert-guide-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('配置指引') }}</h3>
                    <button
                      type="button"
                      class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer"
                      :aria-label="t('关闭')"
                      @click="showGuide = false"
                    >✕</button>
                  </div>

                  <div
                    v-cg-radio-group
                    role="radiogroup"
                    :aria-label="t('目标续证模式')"
                    class="cg-segmented grid grid-cols-2 sm:grid-cols-4 gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1"
                  >
                    <button
                      v-for="tab in [{ id: 'ip', label: t('IP 证书') }, { id: 'port', label: t('端口模式') }, { id: 'dns', label: t('Cloudflare DNS') }, { id: 'manual', label: t('手动证书') }]"
                      :key="tab.id"
                      type="button"
                      role="radio"
                      :aria-checked="guideTab === tab.id ? 'true' : 'false'"
                      class="px-2 py-1.5 rounded-lg text-xs font-semibold transition cursor-pointer truncate"
                      :class="guideTab === tab.id ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-500'"
                      @click="guideTab = tab.id"
                    >
                      {{ tab.label }}
                    </button>
                  </div>

                  <div v-if="guideTab === 'manual'" class="space-y-3">
                    <h4 class="text-sm font-semibold text-slate-900">{{ t('如何使用自己的证书') }}</h4>
                    <ol class="space-y-2 text-xs text-slate-700 leading-relaxed list-decimal list-inside">
                      <li>{{ t('填写服务器上的证书链和私钥路径，或上传两个 PEM 文件。') }}</li>
                      <li>{{ t('自动识别证书地址。多个地址可选，泛域名需要具体域名。') }}</li>
                      <li>{{ t('上传的证书不会自动续期，请在到期前重新上传。') }}</li>
                    </ol>
                  </div>

                  <div v-else-if="guideTab === 'ip'" class="space-y-3">
                    <h4 class="text-sm font-semibold text-slate-900">{{ t('IP 证书需要准备什么') }}</h4>
                    <ol class="space-y-2 text-xs text-slate-700 leading-relaxed list-decimal list-inside">
                      <li>{{ t("直接用本机公网 IP（{domain}）申请 Let's Encrypt 短期证书，无需域名或 Cloudflare。", { domain: selectedHost || state.server_ip || '1.2.3.4' }) }}</li>
                      <li>{{ t('放行防火墙 / 安全组 TCP 80 端口，且本机 80 端口未被占用（到期自动续期同样需要）。') }}</li>
                    </ol>
                  </div>

                  <div v-else-if="guideTab === 'port'" class="space-y-3">
                    <h4 class="text-sm font-semibold text-slate-900">{{ t('端口模式需要准备什么') }}</h4>
                    <ol class="space-y-2 text-xs text-slate-700 leading-relaxed list-decimal list-inside">
                      <li>{{ t('{domain} 的 A / AAAA 记录需指向本机公网 IP（删除无关 AAAA 记录）。', { domain: selectedHost || 'panel.example.com' }) }}</li>
                      <li>{{ t('Cloudflare 解析请设为灰云（DNS only）。') }}</li>
                      <li>{{ t('放行防火墙 / 安全组 TCP 80 端口，且本机 80 端口未被占用（到期自动续期同样需要）。') }}</li>
                    </ol>
                  </div>

                  <div v-else class="space-y-3">
                    <h4 class="text-sm font-semibold text-slate-900">{{ t('如何获取 Cloudflare API Token') }}</h4>
                    <ol class="space-y-2 text-xs text-slate-700 leading-relaxed list-decimal list-inside">
                      <li>
                        {{ t('打开 Cloudflare Dashboard → My Profile →') }} <a
                          href="https://dash.cloudflare.com/profile/api-tokens"
                          target="_blank"
                          rel="noopener noreferrer"
                          class="text-emerald-700 hover:text-emerald-600 underline underline-offset-2 font-mono break-all"
                        >API Tokens</a>。
                      </li>
                      <li>
                        {{ t('点击') }} <b class="font-semibold text-slate-900">Create Token</b> →
                        <b class="font-semibold text-slate-900">Edit zone DNS</b>{{ t('，授权当前域名所在 Zone 的') }} <code class="px-1.5 py-0.5 rounded bg-slate-100 font-mono">Zone.DNS Edit</code>。
                      </li>
                      <li>{{ t('复制生成的 Token（仅显示一次），粘贴到左侧并提交。') }}</li>
                    </ol>
                    <div class="rounded-xl bg-emerald-50 border border-emerald-200/70 px-3.5 py-2.5 text-xs text-emerald-900 leading-relaxed">
                      {{ t('无需开放 80 端口；面板与订阅使用非标端口，DNS 记录仍需设为灰云（DNS only）。') }}
                    </div>
                  </div>
                </div>
              </div>
            </Transition>
          </Teleport>

        </div>
</template>
