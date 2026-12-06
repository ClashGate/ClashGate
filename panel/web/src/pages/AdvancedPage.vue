<script setup>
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
                  {{ t('您可以直接粘贴或编辑整份自备的 Mihomo 服务端配置文件（') }}<code dir="ltr" class="font-mono">config.yaml</code>{{ t('），校验通过后立即生效。普通用户无需修改此页。') }}
                </p>
              </div>

              <!-- 恢复标准模板 -->
              <button
                type="button"
                :disabled="busyKey === 'reset-template'"
                @click="resetTemplateConfig"
                class="cg-btn-sm cg-btn-danger shrink-0"
              >
                <CgSpinner v-if="busyKey === 'reset-template'" :size="13" inherit />{{ busyKey === 'reset-template' ? t('正在恢复默认服务端模板…') : t('恢复默认服务端模板') }}
              </button>
            </div>

            <!-- 证书路径提示与说明 -->
            <div class="rounded-2xl bg-amber-50/90 border border-amber-200/90 p-4 text-xs text-amber-950 leading-relaxed space-y-1.5">
              <div class="font-bold text-amber-900">{{ t('⚠️ 醒目提醒：Mihomo 证书目录与相对路径说明') }}</div>
              <div>
                {{ t('1. 本系统已将 Mihomo 运行目录（') }}<code dir="ltr" class="font-mono font-semibold">-d</code>{{ t('）、配置文件与证书统一收纳在') }}
                <code dir="ltr" class="font-mono font-semibold">/etc/clashgate</code>{{ t('，证书实际位于') }}
                <code dir="ltr" class="font-mono font-semibold">/etc/clashgate/certs/fullchain.pem</code> {{ t('与') }}
                <code dir="ltr" class="font-mono font-semibold">/etc/clashgate/certs/privkey.pem</code>{{ t('（相对路径即') }}
                <code dir="ltr" class="font-mono font-semibold">certs/fullchain.pem</code> {{ t('与') }}
                <code dir="ltr" class="font-mono font-semibold">certs/privkey.pem</code>）。
              </div>
              <div>{{ t('2. 点击「更新 Mihomo 服务端配置」时会自动检查证书路径；如有其他证书路径或相对路径，会先询问是否改为本项目证书。') }}</div>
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
                v-model="customConfigText"
                name="custom_config_raw"
                dir="ltr"
                rows="16"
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
                <label
                  class="cg-btn-sm cg-btn-secondary"
                >
                  {{ t('从本地文件载入') }}
                  <input
                    type="file"
                    accept=".yaml,.yml,.txt"
                    class="hidden"
                    @change="(e) => loadFileInto(e, customConfigText)"
                  />
                </label>
              </div>
            </form>
          </section>
        </div>
</template>
