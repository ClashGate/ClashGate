<script setup>
import OutboundDelay from '../OutboundDelay.vue'
import YamlFormat from '../YamlFormat.vue'
import { t } from '../i18n.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'

const {
  state,
  busyKey,
  copiedKey,
  providerForm,
  proxiesRaw,
  copyRaw,
  submitAddProvider,
  deleteProvider,
  submitAddProxies,
  deleteProxy,
  loadFileInto,
  masqueNodeName,
  addMasqueOutbound,
  retryMasque,
} = usePanel()

const loadProxyFile = (event) => loadFileInto(event, proxiesRaw)
</script>

<template>
<div class="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          <div class="space-y-4 min-w-0">
          <OutboundDelay />
          <!-- Manual server outbounds (proxies) -->
          <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4">
            <div class="flex items-center gap-2.5">
              <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('服务端出站 (proxies)') }}</h2>
              <span
                class="px-2.5 py-0.5 text-xs font-semibold rounded-full bg-slate-100 text-slate-600 border border-slate-200/80 tabular-nums"
              >
                {{ state.proxies.length }}
              </span>
            </div>

            <div
              v-if="state.proxies.length === 0"
              class="cg-empty py-6 px-4 rounded-2xl border border-dashed border-slate-200 bg-slate-50/40 text-center text-xs text-slate-500"
            >
              {{ t('暂无手工服务端出站，在下方粘贴单行 JSON 或多行 YAML 即可添加') }}
            </div>

            <div
              v-else
              class="divide-y divide-slate-100 border border-slate-200/80 rounded-2xl overflow-hidden"
            >
              <div
                v-for="p in state.proxies"
                :key="p.name"
                class="p-4 flex flex-wrap items-center justify-between gap-3 hover:bg-emerald-50/25 transition"
              >
                <div class="space-y-1 min-w-0 flex-[1_1_12rem]">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-bold text-sm text-slate-900 cg-wrap">{{ p.name }}</span>
                    <span
                      class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-slate-100 text-slate-600 border border-slate-200/80"
                    >
                      {{ p.type }}
                    </span>
                  </div>
                  <div class="text-xs text-slate-500 font-mono tabular-nums cg-wrap text-start" dir="ltr">{{ p.endpoint }}</div>
                </div>
                <div class="flex items-center gap-2 shrink-0 flex-wrap">
                  <button
                    type="button"
                    @click="copyRaw(p.single_config, `p-single-${p.name}`)"
                    class="cg-btn-sm cg-btn-secondary"
                  >
                    <CgIcon v-if="copiedKey === `p-single-${p.name}`" name="check" :size="13" />{{ copiedKey === `p-single-${p.name}` ? t('已复制') : t('复制配置') }}
                  </button>
                  <button
                    type="button"
                    :disabled="busyKey === `del-proxy-${p.name}`"
                    @click="deleteProxy(p.name)"
                    class="cg-btn-sm cg-btn-danger"
                  >
                    <CgSpinner v-if="busyKey === `del-proxy-${p.name}`" :size="13" inherit />{{ busyKey === `del-proxy-${p.name}` ? t('删除中…') : t('删除') }}
                  </button>
                </div>
              </div>
            </div>

            <form @submit.prevent="submitAddProxies" class="space-y-3">
              <textarea
                :aria-label="t('服务端出站 (proxies)')"
                v-model="proxiesRaw"
                name="proxies_raw"
                dir="ltr"
                rows="5"
                :placeholder="t('粘贴单行 JSON / Flow 或多行 YAML 格式的 Mihomo 节点配置（含 easytier、tailscale 等）…')"
                class="cg-input w-full p-3.5 rounded-xl border border-slate-200 bg-[#f7f9fc] font-mono text-xs text-slate-900 focus:bg-white text-left"
              ></textarea>
              <div class="flex items-center gap-2.5 flex-wrap">
                <button
                  type="submit"
                  :disabled="busyKey === 'add-proxies'"
                  class="cg-btn-primary cg-btn-sm"
                >
                  <CgSpinner v-if="busyKey === 'add-proxies'" :size="13" light />{{ busyKey === 'add-proxies' ? t('添加中…') : t('添加服务端出站') }}
                </button>
                <YamlFormat v-model="proxiesRaw" />
                <label
                  class="cg-file-picker cg-btn-sm cg-btn-secondary"
                >
                  {{ t('从文件载入') }}
                  <input
                    type="file"
                    accept=".yaml,.yml,.json,.txt"
                    class="sr-only"
                    @change="loadProxyFile"
                  />
                </label>
              </div>
            </form>
          </section>
          </div>
          <div class="space-y-4 min-w-0">
          <!-- Cloudflare MASQUE preset -->
          <section class="cg-surface cg-feature rounded-2xl p-5 sm:p-6">
            <div class="flex flex-wrap items-center justify-between gap-4">
              <div class="flex items-start gap-2.5 min-w-0 flex-[1_1_14rem]">
                <span class="mt-0.5 inline-flex h-8 w-8 items-center justify-center rounded-lg bg-slate-100 text-slate-700 shrink-0">
                  <CgIcon name="cloud" :size="16" />
                </span>
                <div class="min-w-0">
                  <div class="flex items-center gap-2 flex-wrap">
                    <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('Cloudflare MASQUE') }}</h2>
                    <span
                      v-if="state.masque.status === 'pending' || state.masque.status === 'error'"
                      class="px-2.5 py-0.5 text-xs font-semibold rounded-full border"
                      :class="
                        state.masque.status === 'error'
                          ? 'bg-rose-50 text-rose-700 border-rose-200/80'
                          : 'bg-slate-50 text-slate-600 border-slate-200'
                      "
                    >
                      {{ state.masque.status === 'error' ? t('注册失败') : t('后台注册中') }}
                    </span>
                  </div>
                  <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                    {{ t('通过 Cloudflare 注册 MASQUE 节点。') }}
                  </p>
                  <div v-if="state.masque.status === 'ok'" class="mt-2.5 font-mono text-xs text-slate-600 break-all">
                    {{ masqueNodeName(state.masque.name) }} · {{ state.masque.endpoint }}
                  </div>
                </div>
              </div>
              <button
                v-if="state.masque.status === 'ok'"
                type="button"
                :disabled="busyKey === 'add-masque'"
                @click="addMasqueOutbound"
                class="cg-btn-primary px-3.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50 cursor-pointer shrink-0 inline-flex items-center justify-center gap-1.5"
              >
                <CgSpinner v-if="busyKey === 'add-masque'" :size="13" light />{{ busyKey === 'add-masque' ? t('添加中…') : t('加入服务端出站') }}
              </button>
              <button
                v-else
                type="button"
                :disabled="state.masque.status === 'pending' || busyKey === '/action/masque-register'"
                @click="retryMasque"
                class="cg-btn-primary px-3.5 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-50 cursor-pointer shrink-0 inline-flex items-center justify-center gap-1.5"
              >
                <CgSpinner v-if="state.masque.status === 'pending' || busyKey === '/action/masque-register'" :size="13" light />
                {{
                  state.masque.status === 'pending' || busyKey === '/action/masque-register'
                    ? t('注册中…')
                    : state.masque.status === 'error'
                      ? t('重新注册')
                      : t('注册 MASQUE')
                }}
              </button>
            </div>
            <div v-if="state.masque.status === 'error'" class="mt-3">
              <p class="text-xs text-rose-700 leading-relaxed break-all">{{ state.masque.error || t('注册失败') }}</p>
            </div>
            <p v-else-if="state.masque.status === 'pending'" class="text-xs text-slate-500 mt-3">{{ t('正在向 Cloudflare 注册，完成后这里会出现「加入服务端出站」。') }}</p>
          </section>
          <!-- External subscriptions (proxy-providers) -->
          <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4">
            <div class="flex items-center gap-2.5">
              <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('外部订阅源 (proxy-providers)') }}</h2>
              <span
                class="px-2.5 py-0.5 text-xs font-semibold rounded-full bg-slate-100 text-slate-600 border border-slate-200/80 tabular-nums"
              >
                {{ state.providers.length }}
              </span>
            </div>

            <div
              v-if="state.providers.length === 0"
              class="cg-empty py-6 px-4 rounded-2xl border border-dashed border-slate-200 bg-slate-50/40 text-center text-xs text-slate-500"
            >
              {{ t('暂无外部订阅源，在下方粘贴 HTTP/HTTPS 订阅链接即可导入') }}
            </div>

            <div
              v-else
              class="divide-y divide-slate-100 border border-slate-200/80 rounded-2xl overflow-hidden"
            >
              <div
                v-for="prov in state.providers"
                :key="prov.name"
                class="p-4 flex flex-wrap items-center justify-between gap-3 hover:bg-emerald-50/25 transition"
              >
                <div class="min-w-0 space-y-1 flex-[1_1_12rem]">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-bold text-sm text-slate-900 cg-wrap">{{ prov.name }}</span>
                    <span dir="ltr" class="text-xs font-mono text-slate-500 bg-slate-100 px-2 py-0.5 rounded-md">{{ prov.path }}</span>
                  </div>
                  <div dir="ltr" class="text-xs text-slate-400 font-mono truncate text-start">{{ prov.url }}</div>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    @click="copyRaw(prov.yaml, `prov-${prov.name}`)"
                    class="cg-btn-sm cg-btn-secondary"
                  >
                    <CgIcon v-if="copiedKey === `prov-${prov.name}`" name="check" :size="13" />{{ copiedKey === `prov-${prov.name}` ? t('已复制') : t('复制配置') }}
                  </button>
                  <button
                    type="button"
                    :disabled="busyKey === `del-prov-${prov.name}`"
                    @click="deleteProvider(prov.name)"
                    class="cg-btn-sm cg-btn-danger"
                  >
                    <CgSpinner v-if="busyKey === `del-prov-${prov.name}`" :size="13" inherit />{{ busyKey === `del-prov-${prov.name}` ? t('删除中…') : t('删除') }}
                  </button>
                </div>
              </div>
            </div>

            <form @submit.prevent="submitAddProvider" class="flex flex-wrap gap-3 items-end">
              <div class="flex-[3_1_16rem] min-w-0">
                <label for="provider-url" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('订阅链接 (HTTP / HTTPS)') }}</label>
                <input
                  id="provider-url"
                  v-model="providerForm.sub_url"
                  name="sub_url"
                  placeholder="https://example.com/sub.yaml?token=..."
                  dir="ltr"
                  class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                />
              </div>
              <div class="flex-[1_1_9rem] min-w-0">
                <label for="provider-name" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('名称 (选填)') }}</label>
                <input
                  id="provider-name"
                  v-model="providerForm.provider_name"
                  name="provider_name"
                  :placeholder="t('默认 sub')"
                  class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                />
              </div>
              <div class="flex-[1_0_auto]">
                <button
                  type="submit"
                  :disabled="busyKey === 'add-provider'"
                  class="cg-btn-primary w-full h-10 px-4 rounded-xl disabled:opacity-50 text-xs font-semibold cursor-pointer whitespace-nowrap inline-flex items-center justify-center gap-1.5"
                >
                  <CgSpinner v-if="busyKey === 'add-provider'" :size="13" light />{{ busyKey === 'add-provider' ? t('导入中…') : t('导入订阅') }}
                </button>
              </div>
            </form>
          </section>
          </div>
        </div>
</template>
