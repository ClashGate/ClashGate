<script setup>
import YamlFormat from '../YamlFormat.vue'
import { t } from '../i18n.js'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'

const {
  state,
  busyKey,
  customConfigText,
  loadFileInto,
  submitCustomConfig,
  resetTemplateConfig,
} = usePanel()

// Keep the ref in script scope; Vue unwraps refs passed as template arguments.
const loadCustomFile = (event) => loadFileInto(event, customConfigText)
</script>

<template>
<div class="space-y-6">
          <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-5">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div class="space-y-1">
                <div class="flex items-center gap-2.5 flex-wrap">
                  <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('自定义服务端') }}</h2>
                  <span
                    class="px-2.5 py-0.5 text-xs font-semibold rounded-full"
                    :class="
                      state.custom_config_mode
                        ? 'bg-amber-50 text-amber-700 border border-amber-200/70'
                        : 'bg-emerald-50 text-emerald-700 border border-emerald-200/70'
                    "
                  >
                    {{ state.custom_config_mode ? t('当前：自定义配置') : t('当前：默认服务端模板') }}
                  </span>
                </div>
                <p class="text-xs text-slate-500">
                  {{ t('直接编辑完整的服务端') }} <code dir="ltr" class="font-mono">config.yaml</code>{{ t('，校验通过后立即生效。') }}
                </p>
              </div>

              <!-- Restore default template -->
              <button
                type="button"
                :disabled="busyKey === 'reset-template'"
                @click="resetTemplateConfig"
                class="cg-btn-sm cg-btn-danger shrink-0"
              >
                <CgSpinner v-if="busyKey === 'reset-template'" :size="13" inherit />{{ busyKey === 'reset-template' ? t('正在恢复默认服务端模板…') : t('恢复默认服务端模板') }}
              </button>
            </div>

            <!-- Certificate path hint -->
            <div class="rounded-2xl bg-amber-50/90 border border-amber-200/90 px-4 py-3 text-xs text-amber-950 leading-relaxed space-y-1">
              <div>
                {{ t('Mihomo 运行目录为') }} <code dir="ltr" class="font-mono font-semibold">/etc/clashgate</code>{{ t('，证书位于') }} <code dir="ltr" class="font-mono font-semibold">certs/fullchain.pem</code> {{ t('与') }} <code dir="ltr" class="font-mono font-semibold">certs/privkey.pem</code>{{ t('（绝对路径') }} <code dir="ltr" class="font-mono font-semibold">/etc/clashgate/certs/</code>）。
              </div>
              <div>{{ t('保存时若检测到其他证书路径，会自动询问是否替换为本项目证书。') }}</div>
            </div>

            <div
              v-if="state.custom_config_saved"
              class="rounded-xl bg-sky-50 border border-sky-200/80 px-4 py-2.5 text-xs text-sky-900 leading-relaxed"
            >
              {{ t('编辑框中是你上次保存的自定义配置，点击「更新 Mihomo 服务端配置」即可恢复。') }}
            </div>

            <form @submit.prevent="submitCustomConfig" class="space-y-3.5">
              <textarea
                id="custom-config-raw"
                :aria-label="t('自定义服务端')"
                v-model="customConfigText"
                name="custom_config_raw"
                dir="ltr"
                rows="16"
                @keydown.ctrl.s.prevent="submitCustomConfig"
                @keydown.meta.s.prevent="submitCustomConfig"
                :placeholder="t('在此粘贴完整的 Mihomo 服务端 YAML 配置…')"
                class="cg-input w-full p-4 rounded-2xl border border-slate-200 bg-[#f7f9fc] text-slate-800 font-mono text-xs leading-relaxed focus:bg-white text-left"
              ></textarea>
              <div class="flex items-center gap-2.5 flex-wrap">
                <button
                  type="submit"
                  :disabled="busyKey === 'save-custom'"
                  class="cg-btn-primary cg-btn-sm"
                >
                  <CgSpinner v-if="busyKey === 'save-custom'" :size="13" light />{{ busyKey === 'save-custom' ? t('正在校验并更新…') : t('更新 Mihomo 服务端配置') }}
                </button>
                <YamlFormat v-model="customConfigText" />
                <label
                  class="cg-file-picker cg-btn-sm cg-btn-secondary"
                >
                  {{ t('从本地文件载入') }}
                  <input
                    type="file"
                    accept=".yaml,.yml,.txt"
                    class="sr-only"
                    @change="loadCustomFile"
                  />
                </label>
              </div>
            </form>
          </section>
        </div>
</template>
