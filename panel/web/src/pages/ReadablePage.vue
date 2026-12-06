<script setup>
import { t } from '../i18n.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'

const {
  converterPlaceholder,
  busyKey,
  copiedKey,
  converterInput,
  converterOutput,
  converterError,
  copyRaw,
  fillCurrentInboundsToConverter,
  convertConfigFormat,
} = usePanel()
</script>

<template>
<div class="space-y-6">
          <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-5">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <div class="flex items-center gap-2.5">
                  <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('节点转换') }}</h2>
                  <span
                    class="px-2.5 py-0.5 text-xs font-semibold rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200/70"
                  >
                    {{ t('单行 JSON ⇄ 多行 YAML') }}
                  </span>
                </div>
                <p class="text-xs text-slate-500 mt-1">
                  {{ t('在此粘贴单行 JSON / Flow 节点配置或多行 YAML，一键转换为结构清晰的多行易读 YAML 格式。') }}
                </p>
              </div>
              <div class="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  @click="fillCurrentInboundsToConverter"
                  class="cg-btn-sm cg-btn-secondary"
                >
                  {{ t('载入当前入站节点') }}
                </button>
                <button
                  type="button"
                  @click="
                    converterInput = '';
                    converterOutput = '';
                    converterError = ''
                  "
                  class="cg-btn-sm cg-btn-secondary"
                >
                  {{ t('清空') }}
                </button>
              </div>
            </div>

            <div
              v-if="converterError"
              class="rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-xs text-rose-700 font-medium"
            >
              {{ converterError }}
            </div>

            <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
              <div class="space-y-2">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <label class="text-xs font-semibold text-slate-700">{{ t('输入节点配置（单行 JSON / 多行 YAML）') }}</label>
                  <div class="flex items-center gap-2 flex-wrap">
                    <button
                      type="button"
                      :disabled="busyKey.startsWith('convert-')"
                      @click="convertConfigFormat('readable')"
                      class="cg-btn-primary cg-btn-sm"
                    >
                      <CgSpinner v-if="busyKey === 'convert-readable'" :size="13" light />{{ t('转换为易读配置') }}
                    </button>
                    <button
                      type="button"
                      :disabled="busyKey.startsWith('convert-')"
                      @click="convertConfigFormat('single')"
                      class="cg-btn-sm cg-btn-secondary"
                    >
                      <CgSpinner v-if="busyKey === 'convert-single'" :size="13" />{{ t('转换为单行配置') }}
                    </button>
                  </div>
                </div>
                <textarea
                  id="converter-input"
                  v-model="converterInput"
                  dir="ltr"
                  rows="14"
                  :placeholder="converterPlaceholder"
                  class="cg-input w-full p-3.5 rounded-xl border border-slate-200 bg-[#f7f9fc] font-mono text-xs text-slate-900 leading-relaxed focus:bg-white text-left"
                ></textarea>
              </div>

              <div class="space-y-2">
                <div class="flex items-center justify-between">
                  <label class="text-xs font-semibold text-slate-700">{{ t('转换结果') }}</label>
                  <button
                    type="button"
                    :disabled="!converterOutput"
                    @click="copyRaw(converterOutput, 'conv-out')"
                    class="cg-btn-sm cg-btn-secondary"
                  >
                    <CgIcon v-if="copiedKey === 'conv-out'" name="check" :size="13" />{{ copiedKey === 'conv-out' ? t('已复制结果') : t('复制转换结果') }}
                  </button>
                </div>
                <textarea
                  id="converter-output"
                  v-model="converterOutput"
                  readonly
                  dir="ltr"
                  rows="14"
                  :placeholder="t('点击「转换为易读配置」后在此显示多行 YAML 结果…')"
                  class="w-full p-3.5 rounded-xl border border-slate-200 bg-[#f7f9fc] font-mono text-xs text-slate-800 leading-relaxed focus:outline-none text-left"
                ></textarea>
              </div>
            </div>
          </section>
        </div>
</template>
