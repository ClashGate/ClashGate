<script setup>
import { t } from '../i18n.js'
import { theme, setTheme } from '../theme.js'
import { usePanel } from '../composables/usePanel.js'
import CgIcon from '../CgIcon.vue'
import CgSpinner from '../CgSpinner.vue'
import { vCgRadioGroup } from '../radio-group.js'

const {
  state,
  openPasswordModal,
  restoreInputEl,
  mcpTokenRevealed,
  mcpTokenEl,
  revealMcpToken,
  copiedKey,
  copyRaw,
  coreUpdate,
  coreHasUpdate,
  versionLabel,
  updateHint,
  busyKey,
  selectTab,
  toggleCustomServer,
  toggleAutoUpdate,
  setUpdateChannel,
  confirmUpdateCore,
  downloadBackup,
  triggerRestoreBackup,
  onRestoreFileChange,
  toggleMcp,
  resetMcpToken,
  mcpConfigJson,
} = usePanel()
</script>

<template>
<div id="settings-grid" class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <section id="settings-password-card" class="cg-surface rounded-2xl flex">
            <button
              type="button"
              class="w-full p-5 sm:p-6 text-start rounded-2xl hover:bg-[#f7f9fc] transition cursor-pointer flex items-center justify-between gap-4"
              @click="openPasswordModal"
            >
              <span class="min-w-0 block">
                <span class="block text-base font-bold text-slate-900 tracking-tight">{{ t('修改面板密码') }}</span>
                <span class="block text-xs text-slate-500 mt-1 leading-relaxed">{{ t('更新当前登录密码。') }}</span>
              </span>
              <span class="cg-tool shrink-0 px-3 py-1.5 rounded-lg text-xs font-semibold border bg-white border-slate-200 text-slate-800 inline-flex items-center gap-1">
                <span>{{ t('修改') }}</span>
                <CgIcon name="chevron" :size="14" class="rtl:rotate-180" />
              </span>
            </button>
          </section>

          <section class="cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-center">
            <div class="flex flex-wrap items-center justify-between gap-4">
              <div class="min-w-0">
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('更新通道') }}</h2>
                <p class="text-xs mt-1 leading-relaxed" :class="state.update_channel === 'test' ? 'text-amber-700' : 'text-slate-500'">
                  {{ state.update_channel === 'test' ? t('当前为测试通道') : t('当前为正式通道') }} · {{ t('测试版可能不稳定，请谨慎使用。') }}
                </p>
              </div>
              <div v-cg-radio-group class="cg-segmented flex flex-wrap rounded-lg border border-slate-200 p-0.5 bg-white" role="radiogroup" :aria-label="t('更新通道')">
                <button
                  type="button"
                  role="radio"
                  :aria-checked="state.update_channel === 'stable' ? 'true' : 'false'"
                  class="px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer"
                  :class="state.update_channel === 'stable' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                  :disabled="busyKey === '/action/settings'"
                  @click="setUpdateChannel('stable')"
                >{{ t('正式') }}</button>
                <button
                  type="button"
                  role="radio"
                  :aria-checked="state.update_channel === 'test' ? 'true' : 'false'"
                  class="px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer"
                  :class="state.update_channel === 'test' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                  :disabled="busyKey === '/action/settings'"
                  @click="setUpdateChannel('test')"
                >{{ t('测试') }}</button>
              </div>
            </div>
          </section>

          <section class="cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-center">
            <div class="flex items-center justify-between gap-4">
              <div>
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('自动更新') }}</h2>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed max-w-xl">
                  {{ t('打开后每周自动更新面板。更新面板时会同时更新 Mihomo 内核。') }}
                </p>
              </div>
              <button
                type="button"
                role="switch"
                :aria-label="t('自动更新')"
                :aria-checked="state.auto_update ? 'true' : 'false'"
                :disabled="busyKey === '/action/settings'"
                @click="toggleAutoUpdate"
                class="cg-switch"
                :class="{ 'is-on': state.auto_update }"
              >
                <span></span>
              </button>
            </div>
          </section>

          <section id="settings-core-card" class="cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-center">
            <div class="flex items-center justify-between gap-4">
              <div class="min-w-0">
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('内核版本') }}</h2>
                <p class="text-xs mt-1 leading-relaxed" :class="coreHasUpdate ? 'text-emerald-700' : 'text-slate-500'">
                  {{ t('Mihomo 内核') }} <bdi dir="ltr">{{ versionLabel(state.mihomo_version) || '—' }}</bdi>
                  · {{ coreHasUpdate ? updateHint(coreUpdate.latest) : t('更新时连接会短暂中断。') }}
                </p>
              </div>
              <button
                id="settings-update-core"
                type="button"
                :disabled="busyKey === '/action/update-core'"
                @click="confirmUpdateCore"
                class="cg-tool shrink-0 px-3 py-1.5 rounded-lg text-xs font-semibold border disabled:opacity-50 cursor-pointer inline-flex items-center gap-1.5 bg-white hover:bg-slate-50 border-slate-200 text-slate-800"
                :class="{ 'is-update': coreHasUpdate }"
              >
                <CgSpinner v-if="busyKey === '/action/update-core'" :size="14" />
                <CgIcon v-else name="refresh" :size="14" />
                <span>{{ busyKey === '/action/update-core' ? t('更新内核中…') : t('更新内核') }}</span>
              </button>
            </div>
          </section>

          <section class="cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-center">
            <div class="flex flex-wrap items-center justify-between gap-4">
              <div class="min-w-0">
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('皮肤') }}</h2>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed">{{ t('只改变面板外观，保存在当前浏览器。') }}</p>
              </div>
              <div v-cg-radio-group class="cg-segmented flex flex-wrap rounded-lg border border-slate-200 p-0.5 bg-white" role="radiogroup" :aria-label="t('皮肤')">
                <button
                  type="button"
                  role="radio"
                  :aria-checked="theme === 'default' ? 'true' : 'false'"
                  class="px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer"
                  :class="theme === 'default' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                  @click="setTheme('default')"
                >{{ t('默认') }}</button>
                <button
                  type="button"
                  role="radio"
                  :aria-checked="theme === 'dark' ? 'true' : 'false'"
                  class="px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer"
                  :class="theme === 'dark' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                  @click="setTheme('dark')"
                >{{ t('深色') }}</button>
                <button
                  type="button"
                  role="radio"
                  :aria-checked="theme === 'glass' ? 'true' : 'false'"
                  class="px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer"
                  :class="theme === 'glass' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                  @click="setTheme('glass')"
                >{{ t('玻璃') }}</button>
                <button
                  type="button"
                  role="radio"
                  :aria-checked="theme === 'christmas' ? 'true' : 'false'"
                  class="px-2.5 py-1 rounded-md text-xs font-semibold transition cursor-pointer"
                  :class="theme === 'christmas' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                  @click="setTheme('christmas')"
                >{{ t('圣诞') }}</button>
              </div>
            </div>
          </section>

          <section class="cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-center">
            <div class="flex items-center justify-between gap-4">
              <div>
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('自定义服务端') }}</h2>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed max-w-xl">
                  {{ t('高级功能，打开后可自由编辑 Mihomo 服务端配置。') }}
                </p>
              </div>
              <button
                type="button"
                role="switch"
                :aria-label="t('自定义服务端')"
                :aria-checked="state.custom_server_enabled ? 'true' : 'false'"
                :disabled="busyKey === '/action/settings'"
                @click="toggleCustomServer"
                class="cg-switch"
                :class="{ 'is-on': state.custom_server_enabled }"
              >
                <span></span>
              </button>
            </div>
          </section>

          <!-- MCP 接口 -->
          <section id="settings-mcp-card" class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4 lg:col-span-2">
            <div class="flex items-center justify-between gap-4">
              <div class="min-w-0">
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('MCP 接口') }}</h2>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed max-w-2xl">
                  {{ t('通过 Streamable HTTP（POST /mcp）让 AI 客户端管理 ClashGate。拥有完整读写与配置权限，请妥善保管 Token。') }}
                </p>
              </div>
              <button
                id="settings-mcp-toggle"
                type="button"
                role="switch"
                :aria-label="t('MCP 接口')"
                :aria-checked="state.mcp_enabled ? 'true' : 'false'"
                :disabled="busyKey === 'mcp-toggle'"
                @click="toggleMcp"
                class="cg-switch shrink-0"
                :class="{ 'is-on': state.mcp_enabled }"
              >
                <span></span>
              </button>
            </div>

            <div v-if="state.mcp_enabled && state.mcp_token" class="space-y-3 pt-1 border-t border-slate-100">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0">
                  <span class="text-xs font-medium text-slate-500 shrink-0">{{ t('接口地址：') }}</span>
                  <code id="mcp-url" dir="ltr" class="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-mono text-xs break-all">{{ state.mcp_url }}</code>
                </div>
                <div class="flex items-center gap-2 shrink-0 flex-wrap">
                  <button
                    type="button"
                    class="cg-btn-sm cg-btn-secondary"
                    @click="copyRaw(state.mcp_url, 'mcp-url')"
                  >
                    <CgIcon v-if="copiedKey === 'mcp-url'" name="check" :size="13" />{{ copiedKey === 'mcp-url' ? t('已复制') : t('复制地址') }}
                  </button>
                  <button
                    id="mcp-copy-config"
                    type="button"
                    class="cg-btn-sm cg-btn-primary"
                    @click="copyRaw(mcpConfigJson(), 'mcp-cfg')"
                  >
                    <CgIcon v-if="copiedKey === 'mcp-cfg'" name="check" :size="13" />{{ copiedKey === 'mcp-cfg' ? t('已复制') : t('复制配置 JSON') }}
                  </button>
                </div>
              </div>

              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0">
                  <span class="text-xs font-medium text-slate-500 shrink-0">Token：</span>
                  <code
                    id="mcp-token"
                    ref="mcpTokenEl"
                    tabindex="0"
                    role="button"
                    :aria-expanded="mcpTokenRevealed ? 'true' : 'false'"
                    @click="revealMcpToken"
                    @keydown.enter.prevent="mcpTokenRevealed = !mcpTokenRevealed"
                    @keydown.space.prevent="mcpTokenRevealed = !mcpTokenRevealed"
                    @blur="mcpTokenRevealed = false"
                    class="cg-input px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-emerald-50/60 font-mono text-xs transition cursor-pointer inline-flex items-center gap-2"
                    :class="mcpTokenRevealed ? 'text-slate-800 break-all select-all' : 'text-slate-500 tracking-widest select-none'"
                  >
                    <span>{{ mcpTokenRevealed ? state.mcp_token : '••••••••••••••••••••••••' }}</span>
                    <CgIcon :name="mcpTokenRevealed ? 'eyeOff' : 'eye'" :size="13" class="text-slate-400" />
                  </code>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    class="cg-btn-sm cg-btn-secondary"
                    @click="copyRaw(state.mcp_token, 'mcp-token')"
                  >
                    <CgIcon v-if="copiedKey === 'mcp-token'" name="check" :size="13" />{{ copiedKey === 'mcp-token' ? t('已复制') : t('复制 Token') }}
                  </button>
                  <button
                    id="mcp-reset-token"
                    type="button"
                    :disabled="busyKey === 'mcp-reset'"
                    class="cg-btn-sm cg-btn-secondary"
                    @click="resetMcpToken"
                  >
                    <CgSpinner v-if="busyKey === 'mcp-reset'" :size="13" />{{ busyKey === 'mcp-reset' ? t('重置中…') : t('重置 Token') }}
                  </button>
                </div>
              </div>
            </div>
          </section>

          <!-- 备份与恢复 -->
          <section id="settings-backup-card" class="cg-surface rounded-2xl p-5 sm:p-6 flex flex-col justify-center lg:col-span-2">
            <div class="flex flex-wrap items-center justify-between gap-4">
              <div class="min-w-0">
                <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('备份与恢复') }}</h2>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed max-w-2xl">
                  {{ t('导出节点、分流、集群、面板设置与证书为 .tar.gz；恢复前自动校验配置，失败自动回滚。') }}
                </p>
              </div>
              <div class="flex items-center gap-2 shrink-0 flex-wrap">
                <input
                  ref="restoreInputEl"
                  type="file"
                  accept=".tar.gz,.tgz,application/gzip"
                  class="hidden"
                  @change="onRestoreFileChange"
                />
                <button
                  id="settings-backup-export"
                  type="button"
                  :disabled="!!busyKey"
                  @click="downloadBackup"
                  class="cg-btn-sm cg-btn-secondary"
                >
                  <CgSpinner v-if="busyKey === 'backup-export'" :size="13" />{{ busyKey === 'backup-export' ? t('导出中…') : t('导出备份') }}
                </button>
                <button
                  id="settings-backup-restore"
                  type="button"
                  :disabled="!!busyKey"
                  @click="triggerRestoreBackup"
                  class="cg-btn-sm cg-btn-secondary"
                >
                  <CgSpinner v-if="busyKey === 'backup-restore'" :size="13" />{{ busyKey === 'backup-restore' ? t('恢复中…') : t('恢复备份') }}
                </button>
              </div>
            </div>
          </section>

          <!-- 1.44: 关于 (version, recent changes, credits) -->
          <section id="settings-about-card" class="cg-surface rounded-2xl flex lg:col-span-2">
            <button
              type="button"
              class="w-full p-5 sm:p-6 text-start rounded-2xl hover:bg-[#f7f9fc] transition cursor-pointer flex items-center justify-between gap-4"
              @click="selectTab('about')"
            >
              <span class="min-w-0 flex items-center gap-3">
                <img src="/assets/logo.png" alt="" class="w-9 h-9 rounded-xl shrink-0" />
                <span class="min-w-0 block text-base font-bold text-slate-900 tracking-tight">{{ t('关于 ClashGate') }}</span>
              </span>
              <span class="cg-tool shrink-0 px-3 py-1.5 rounded-lg text-xs font-semibold border bg-white border-slate-200 text-slate-800 inline-flex items-center gap-1">
                <span dir="ltr">v{{ state.version }}</span>
                <CgIcon name="chevron" :size="14" class="rtl:rotate-180" />
              </span>
            </button>
          </section>
        </div>
</template>
