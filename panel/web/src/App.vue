<script setup>
import { computed, ref, defineAsyncComponent } from 'vue'
import { t, lang, setLang, LANGS, langLabel } from './i18n.js'
import CgIcon from './CgIcon.vue'
import CgSpinner from './CgSpinner.vue'
import XmasArt from './XmasArt.vue'
import { theme, setTheme } from './theme.js'
import { usePanel } from './composables/usePanel.js'
import { vCgDialog } from './dialog.js'
import InboundsPage from './pages/InboundsPage.vue'

const NodesPage = defineAsyncComponent(() => import('./pages/NodesPage.vue'))
const OutboundsPage = defineAsyncComponent(() => import('./pages/OutboundsPage.vue'))
const RoutingPage = defineAsyncComponent(() => import('./pages/RoutingPage.vue'))
const ClusterPage = defineAsyncComponent(() => import('./pages/ClusterPage.vue'))
const ReadablePage = defineAsyncComponent(() => import('./pages/ReadablePage.vue'))
const AdvancedPage = defineAsyncComponent(() => import('./pages/AdvancedPage.vue'))
const CertsPage = defineAsyncComponent(() => import('./pages/CertsPage.vue'))
const SettingsPage = defineAsyncComponent(() => import('./pages/SettingsPage.vue'))
const AboutPage = defineAsyncComponent(() => import('./pages/AboutPage.vue'))

const {
  boot,
  pageMode,
  isXmas,
  state,
  showPendingDiff,
  showSubQrModal,
  showPasswordModal,
  passwordStep,
  clusterPwSync,
  passwordForm,
  closePasswordModal,
  closeClusterPwSync,
  executeChangePassword,
  submitChangePassword,
  retryMemberPassword,
  skipMemberPassword,
  confirmDialog,
  closeConfirmDialog,
  cancelConfirmDialog,
  acceptConfirmDialog,
  confirmDiscardPending,
  formatPendingItem,
  topbarVersionText,
  pageTitle,
  coreUpdate,
  panelUpdate,
  upgradeInProgress,
  panelHasUpdate,
  coreHasUpdate,
  versionLabel,
  updateHint,
  activeTab,
  busyKey,
  langOpen,
  langMenuStyle,
  toast,
  toggleToastDetail,
  closeToast,
  toggleLangMenu,
  pickLang,
  certAlert,
  trafficDisplay,
  trafficUp,
  trafficDown,
  trafficRate,
  coreTone,
  nodesOnlineText,
  uptimeText,
  togglePendingDiff,
  checkUpdateAndPrompt,
  applyConfig,
  clusterTask,
  renameDialog,
  closeRenameDialog,
  acceptRenameDialog,
  selectTab,
  confirmUpdateCore,
} = usePanel()

const loginPwRevealed = ref(false)
const loginSubmitting = ref(false)

const navItems = computed(() => [
  { tab: 'inbounds', label: t('首页'), icon: 'house', active: activeTab.value === 'inbounds' },
  { tab: 'nodes', label: t('节点'), icon: 'layers', active: activeTab.value === 'nodes' },
  { tab: 'outbounds', label: t('服务端出站'), icon: 'outbound', active: activeTab.value === 'outbounds' },
  {
    tab: 'routing',
    label: t('服务端分流'),
    icon: state.custom_server_enabled ? 'lock' : 'routing',
    locked: state.custom_server_enabled,
    active: !state.custom_server_enabled && activeTab.value === 'routing',
  },
  { tab: 'cluster', label: t('集群'), icon: 'cluster', active: activeTab.value === 'cluster' },
  { tab: 'readable', label: t('节点转换'), icon: 'convert', active: activeTab.value === 'readable' },
  { tab: 'certs', id: 'tab-certs', label: t('HTTPS 证书'), icon: 'shield', active: activeTab.value === 'certs' },
  {
    tab: 'advanced',
    label: t('自定义服务端'),
    icon: state.custom_server_enabled ? 'server' : 'lock',
    locked: !state.custom_server_enabled,
    active: state.custom_server_enabled && activeTab.value === 'advanced',
  },
  { tab: 'settings', label: t('设置'), icon: 'settings', active: activeTab.value === 'settings' || activeTab.value === 'about' },
])
</script>

<template>
  <!-- Login -->
  <div v-if="pageMode === 'login'" class="cg-login">
    <template v-if="isXmas">
      <XmasArt kind="snow" />
      <div class="cg-xmas-login" aria-hidden="true"><XmasArt kind="scene" /></div>
    </template>
    <div class="cg-login-card">
      <XmasArt v-if="isXmas" kind="holly" />
      <div class="flex justify-end mb-4">
        <div class="cg-lang">
          <button
            type="button"
            class="cg-lang-btn"
            :aria-expanded="langOpen ? 'true' : 'false'"
            :aria-label="t('语言')"
            @click="toggleLangMenu"
          >
            <CgIcon name="lang" :size="14" />
            <span>{{ langLabel(lang) }}</span>
            <svg class="cg-lang-caret" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
        </div>
      </div>
      <div class="flex items-center gap-3.5 mb-7">
        <span class="cg-logo-wrap"><img src="/assets/logo.png" alt="" class="cg-logo" /><XmasArt v-if="isXmas" kind="hat" /></span>
        <div>
          <div class="flex items-center gap-2">
            <h1 class="cg-wordmark text-[22px] leading-none text-slate-900">ClashGate</h1>
            <span dir="ltr" class="px-2 py-0.5 text-[11px] font-medium rounded-full bg-slate-100 text-slate-600 border border-slate-200 tabular-nums">
              {{ topbarVersionText }}
            </span>
          </div>
          <p class="text-xs text-slate-500 mt-1.5">{{ t('采用 Mihomo 核心，简单安全。') }}</p>
        </div>
      </div>

      <div
        v-if="boot.login_error"
        role="alert"
        class="mb-5 rounded-xl bg-rose-50/90 border border-rose-200/90 px-4 py-3 text-xs text-rose-700 font-medium flex items-center gap-2"
      >
        <span class="w-4 h-4 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center shrink-0">!</span>
        <span>{{ boot.login_error }}</span>
      </div>

      <form method="post" action="/login" class="space-y-4" @submit="loginSubmitting = true">
        <div>
          <label for="u" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('管理员账号') }}</label>
          <input
            id="u"
            name="username"
            value="admin"
            autocomplete="username"
            required
            class="cg-input w-full h-10 px-3.5 rounded-xl border border-slate-200/90 bg-slate-50/50 focus:bg-white text-sm text-slate-900"
          />
        </div>
        <div>
          <label for="p" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('面板密码') }}</label>
          <div dir="ltr" class="relative">
            <input
              id="p"
              name="password"
              :type="loginPwRevealed ? 'text' : 'password'"
              autocomplete="current-password"
              :placeholder="t('请输入面板密码')"
              required
              autofocus
              class="cg-input w-full h-10 pl-3.5 pr-10 rounded-xl border border-slate-200/90 bg-slate-50/50 focus:bg-white text-sm text-slate-900"
            />
            <button
              id="login-pw-eye"
              type="button"
              class="absolute inset-y-0 right-0 w-10 flex items-center justify-center rounded-r-xl text-slate-500 hover:text-slate-800 cursor-pointer"
              :aria-label="loginPwRevealed ? t('隐藏密码') : t('显示密码')"
              :title="loginPwRevealed ? t('隐藏密码') : t('显示密码')"
              :aria-pressed="loginPwRevealed ? 'true' : 'false'"
              @click="loginPwRevealed = !loginPwRevealed"
            >
              <CgIcon :name="loginPwRevealed ? 'eyeOff' : 'eye'" :size="16" />
            </button>
          </div>
        </div>
        <button
          type="submit"
          :disabled="loginSubmitting"
          class="cg-btn-primary w-full h-10 mt-2 rounded-xl disabled:opacity-50 font-semibold text-sm cursor-pointer inline-flex items-center justify-center gap-2"
        >
          <CgSpinner v-if="loginSubmitting" :size="14" light />{{ loginSubmitting ? t('登录中…') : t('登 录') }}
        </button>
      </form>
    </div>
  </div>

  <!-- Dashboard -->
  <div v-else class="cg-app min-h-screen text-slate-900">
    <!-- Toast Notification -->
    <Teleport to="body">
      <transition
        enter-active-class="transition duration-200 ease-out"
        enter-from-class="opacity-0 -translate-y-2"
        enter-to-class="opacity-100 translate-y-0"
        leave-active-class="transition duration-150 ease-in"
        leave-from-class="opacity-100 translate-y-0"
        leave-to-class="opacity-0 -translate-y-2"
      >
        <div
          v-if="toast.show"
          id="cg-toast"
          :role="toast.ok ? 'status' : 'alert'"
          :aria-live="toast.ok ? 'polite' : 'assertive'"
          class="fixed top-28 lg:top-18 inset-x-4 sm:inset-x-auto sm:end-6 z-[70] sm:max-w-md rounded-2xl px-4 py-3 shadow-[0_10px_30px_-8px_rgba(15,23,42,0.14)] border text-sm font-medium bg-white/95 backdrop-blur-md"
          :class="
            toast.ok
              ? 'border-emerald-200/90 text-emerald-950'
              : 'border-rose-200/90 text-rose-950'
          "
        >
          <div class="flex items-center gap-2.5">
            <span
              class="w-5 h-5 rounded-full flex items-center justify-center text-xs font-bold shrink-0"
              :class="toast.ok ? 'bg-emerald-500 text-white' : 'bg-rose-500 text-white'"
            >
              {{ toast.ok ? '✓' : '!' }}
            </span>
            <span class="cg-wrap leading-snug flex-1 min-w-0">{{ toast.msg }}</span>
            <button
              v-if="toast.detail"
              id="cg-toast-detail-toggle"
              type="button"
              class="shrink-0 px-2 py-0.5 rounded-md text-xs font-semibold border border-rose-200 bg-white hover:bg-rose-50 text-rose-700 cursor-pointer"
              :aria-expanded="toast.open ? 'true' : 'false'"
              @click="toggleToastDetail"
            >{{ toast.open ? t('收起') : t('详情') }}</button>
            <button
              v-if="toast.detail"
              type="button"
              class="shrink-0 w-6 h-6 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              :aria-label="t('关闭')"
              @click="closeToast"
            >✕</button>
          </div>
          <pre
            v-if="toast.detail && toast.open"
            id="cg-toast-detail"
            dir="ltr"
            class="mt-2.5 max-h-48 overflow-auto rounded-lg bg-slate-50 border border-slate-200/80 px-3 py-2 text-[11px] leading-relaxed text-slate-700 font-mono whitespace-pre-wrap break-all text-start"
          >{{ toast.detail }}</pre>
        </div>
      </transition>
    </Teleport>

    <!-- In-Panel Rename Modal -->
    <Transition name="cg-modal">
      <div
        v-if="renameDialog.show"
        id="rename-modal"
        class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
        @click.self="closeRenameDialog"
      >
        <div
          v-cg-dialog
          role="dialog"
          aria-modal="true"
          aria-labelledby="rename-dialog-title"
          tabindex="-1"
          class="cg-modal-panel w-full max-w-md bg-white rounded-2xl border border-slate-200/90 p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4">
          <div class="flex items-center justify-between gap-2">
            <h3 id="rename-dialog-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('重命名') }}</h3>
            <button type="button" @click="closeRenameDialog" class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer" :aria-label="t('关闭')">✕</button>
          </div>
          <label class="block text-xs font-medium text-slate-500">{{ t('新名称') }}
            <input id="rename-input" data-autofocus v-model="renameDialog.name" @keydown.enter.prevent="acceptRenameDialog" @keydown.esc="closeRenameDialog" class="cg-input mt-1 w-full h-10 px-3 rounded-xl border border-slate-200 text-sm" />
          </label>
          <div class="flex items-center justify-end gap-2.5 pt-2">
            <button type="button" @click="closeRenameDialog" class="cg-btn-sm cg-btn-secondary">{{ t('取消') }}</button>
            <button type="button" @click="acceptRenameDialog" :disabled="!String(renameDialog.name || '').trim()" class="cg-btn-primary cg-btn-sm">{{ t('确认') }}</button>
          </div>
        </div>
      </div>
    </Transition>

    <!-- Running cluster operation: blocks the page until the server reports the result. -->
    <Teleport to="body">
      <Transition name="cg-modal">
        <div
          v-if="clusterTask.show"
          id="cluster-task-overlay"
          class="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
        >
          <div
            v-cg-dialog
            role="alertdialog"
            aria-modal="true"
            aria-busy="true"
            aria-labelledby="cluster-task-title"
            aria-describedby="cluster-task-stage"
            tabindex="-1"
            class="cg-modal-panel w-full max-w-sm bg-white rounded-2xl border border-slate-200/90 p-6 overflow-hidden shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] outline-none"
          >
            <div class="cg-progress -mx-6 -mt-6 mb-5 rounded-none rounded-t-2xl" aria-hidden="true"></div>
            <div class="flex items-center gap-3">
              <h3 id="cluster-task-title" class="flex-1 text-base font-bold text-slate-900 tracking-tight">{{ clusterTask.kind === 'deploy' ? t('正在部署并加入集群') : t('正在添加到集群') }}</h3>
              <span class="shrink-0 text-xs text-slate-500 tabular-nums">{{ t('{s} 秒', { s: clusterTask.elapsed }) }}</span>
            </div>
            <!-- Steps so far: done ones with a check, the current one with the spinner (last few only). -->
            <div id="cluster-task-stage" class="cg-steps mt-4" aria-live="polite">
              <div v-for="(s, i) in clusterTask.steps.slice(-3)" :key="'done-' + i + s" class="cg-step is-done">
                <span class="cg-step-mark"><CgIcon name="check" :size="12" /></span><span class="cg-wrap">{{ s }}</span>
              </div>
              <div class="cg-step is-now">
                <span class="cg-step-mark"><CgSpinner :size="16" /></span><span class="cg-wrap">{{ clusterTask.stage || t('正在连接…') }}</span>
              </div>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- In-Panel Confirmation Modal (teleported above page modals like #mcp-config-modal / #add-node-modal) -->
    <Teleport to="body">
      <Transition name="cg-modal">
        <div
          v-if="confirmDialog.show"
          id="confirm-modal"
          class="fixed inset-0 z-[55] flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
          @click.self="closeConfirmDialog"
        >
          <div
            v-cg-dialog
            role="dialog"
            aria-modal="true"
            aria-labelledby="confirm-dialog-title"
            tabindex="-1"
            class="cg-modal-panel w-full max-w-md bg-white rounded-2xl border border-slate-200/90 p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
          >
            <div class="flex items-center justify-between gap-2">
              <h3 id="confirm-dialog-title" class="text-base font-bold text-slate-900 tracking-tight">{{ confirmDialog.title }}</h3>
              <button
                type="button"
                @click="closeConfirmDialog"
                class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer"
                :aria-label="t('关闭')"
              >
                ✕
              </button>
            </div>
            <p class="text-sm text-slate-600 leading-relaxed cg-wrap">{{ confirmDialog.message }}</p>
            <div class="flex flex-wrap items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                @click="cancelConfirmDialog"
                class="cg-btn-sm cg-btn-secondary"
              >
                {{ confirmDialog.cancelText || t('取消') }}
              </button>
              <button
                type="button"
                @click="acceptConfirmDialog"
                class="px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer"
                :class="
                  confirmDialog.tone === 'rose'
                    ? 'bg-rose-600 hover:bg-rose-500 text-white shadow-xs'
                    : confirmDialog.tone === 'emerald'
                      ? 'cg-btn-primary'
                      : 'bg-amber-600 hover:bg-amber-700 text-white shadow-xs'
                "
              >
                {{ confirmDialog.confirmText || t('确认') }}
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- Change Password Modal -->
    <Transition name="cg-modal">
      <div
        v-if="showPasswordModal"
        id="change-password-modal"
        class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
        @click.self="closePasswordModal"
      >
        <div
          v-cg-dialog
          role="dialog"
          aria-modal="true"
          aria-labelledby="password-dialog-title"
          tabindex="-1"
          class="cg-modal-panel w-full max-w-md bg-white rounded-2xl border border-slate-200/90 p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <h3 id="password-dialog-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('修改面板密码') }}</h3>
              <p class="text-xs text-slate-500 mt-1">{{ t('更新管理员账号 admin 的登录密码，修改后当前会话保持有效。') }}</p>
            </div>
            <button
              type="button"
              @click="closePasswordModal"
              class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer"
              :aria-label="t('关闭')"
            >
              ✕
            </button>
          </div>

          <form v-if="passwordStep === 'form'" @submit.prevent="submitChangePassword" class="space-y-3.5 pt-1">
            <div>
              <label for="cp-current" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('当前密码') }}</label>
              <input
                id="cp-current"
                data-autofocus
                v-model="passwordForm.current_password"
                name="current_password"
                type="password"
                autocomplete="current-password"
                :placeholder="t('请输入当前密码')"
                required
                class="cg-input w-full h-10 px-3.5 rounded-xl border border-slate-200 bg-slate-50/50 focus:bg-white text-sm text-slate-900"
              />
            </div>
            <div>
              <label for="cp-new" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('新密码') }}</label>
              <input
                id="cp-new"
                v-model="passwordForm.new_password"
                name="new_password"
                type="password"
                autocomplete="new-password"
                :placeholder="t('请输入新密码（至少 8 位）')"
                required
                class="cg-input w-full h-10 px-3.5 rounded-xl border border-slate-200 bg-slate-50/50 focus:bg-white text-sm text-slate-900"
              />
            </div>
            <div>
              <label for="cp-confirm" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('确认新密码') }}</label>
              <input
                id="cp-confirm"
                v-model="passwordForm.confirm_password"
                name="confirm_password"
                type="password"
                autocomplete="new-password"
                :placeholder="t('请再次输入新密码')"
                required
                class="cg-input w-full h-10 px-3.5 rounded-xl border border-slate-200 bg-slate-50/50 focus:bg-white text-sm text-slate-900"
              />
            </div>
            <div class="flex items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                @click="closePasswordModal"
                class="cg-btn-sm cg-btn-secondary"
              >
                {{ t('取消') }}
              </button>
              <button
                type="submit"
                :disabled="busyKey === '/action/change-password'"
                class="cg-btn-primary cg-btn-sm"
              >
                <CgSpinner v-if="busyKey === '/action/change-password'" :size="13" light />{{ busyKey === '/action/change-password' ? t('保存中…') : t('确认修改') }}
              </button>
            </div>
          </form>

          <div v-else class="space-y-4 pt-1">
            <div class="rounded-xl bg-sky-50/90 border border-sky-200/80 px-3.5 py-3 text-xs text-sky-950 leading-relaxed space-y-1">
              <div class="font-semibold">{{ t('检测到当前集群中有 {n} 个成员', { n: state.cluster.members.length }) }}</div>
              <p>{{ t('是否同时将所有集群成员的面板密码统一修改为新密码？若有成员的原密码与本机不同，稍后会弹窗提示单独输入或跳过。') }}</p>
            </div>
            <div class="flex flex-wrap items-center justify-end gap-2 pt-1">
              <button
                type="button"
                :disabled="!!busyKey"
                @click="passwordStep = 'form'"
                class="cg-btn-sm cg-btn-secondary me-auto"
              >{{ t('返回') }}</button>
              <button
                type="button"
                :disabled="!!busyKey"
                @click="executeChangePassword(false)"
                class="cg-btn-sm cg-btn-secondary"
              >{{ t('仅修改本机') }}</button>
              <button
                type="button"
                :disabled="!!busyKey"
                @click="executeChangePassword(true)"
                class="cg-btn-primary cg-btn-sm"
              ><CgSpinner v-if="busyKey === '/action/change-password' || busyKey === 'cluster-pw-sync'" :size="13" light />{{ (busyKey === '/action/change-password' || busyKey === 'cluster-pw-sync') ? t('修改中…') : t('统一修改全部') }}</button>
            </div>
          </div>
        </div>
      </div>
    </Transition>

    <!-- Cluster Member Password Sync Retry Modal -->
    <Teleport to="body">
      <Transition name="cg-modal">
        <div
          v-if="clusterPwSync.show"
          id="cluster-pw-sync-modal"
          class="fixed inset-0 z-[58] flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
        >
          <div
            v-cg-dialog
            role="dialog"
            aria-modal="true"
            aria-labelledby="cluster-pw-sync-title"
            tabindex="-1"
            class="cg-modal-panel w-full max-w-lg bg-white rounded-2xl border border-slate-200/90 p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
          >
            <div class="flex items-start justify-between gap-2">
              <div>
                <h3 id="cluster-pw-sync-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('部分集群成员密码未同步') }}</h3>
                <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                  {{ t('本机密码已修改（已同步 {ok} 个成员）。以下成员原密码校验失败或暂不可用，可输入该成员的原密码继续修改，或直接跳过。', { ok: clusterPwSync.okCount }) }}
                </p>
              </div>
              <button
                type="button"
                @click="closeClusterPwSync"
                class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer"
                :aria-label="t('关闭')"
              >✕</button>
            </div>

            <div class="space-y-2.5 max-h-[55vh] overflow-y-auto pr-0.5">
              <div
                v-for="item in clusterPwSync.items"
                :key="item.id"
                class="rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5 space-y-2.5"
              >
                <div class="flex items-center justify-between gap-2 flex-wrap">
                  <div class="min-w-0">
                    <div class="text-sm font-bold text-slate-900 cg-wrap" dir="auto">{{ item.name }}</div>
                    <div class="text-[11px] font-mono text-slate-500 cg-wrap" dir="ltr">{{ item.url }}</div>
                  </div>
                  <span
                    v-if="item.state === 'done'"
                    class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200/80"
                  >{{ t('已修改') }}</span>
                  <span
                    v-else-if="item.state === 'skipped'"
                    class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-slate-100 text-slate-600 border border-slate-200/80"
                  >{{ t('已跳过') }}</span>
                  <span
                    v-else
                    class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-amber-50 text-amber-800 border border-amber-200/80"
                  >{{ item.status === 'bad_password' ? t('原密码校验失败') : t('同步失败') }}</span>
                </div>
                <p v-if="item.state === 'pending' && item.msg" class="text-xs text-amber-700 cg-wrap">{{ item.msg }}</p>
                <div v-if="item.state === 'pending'" class="flex flex-wrap sm:flex-nowrap items-center gap-2">
                  <input
                    v-model="item.oldPassword"
                    type="password"
                    autocomplete="off"
                    :placeholder="t('请输入该成员当前的旧密码')"
                    @keydown.enter.prevent="retryMemberPassword(item)"
                    class="cg-input flex-1 min-w-0 h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs text-slate-900"
                  />
                  <button
                    type="button"
                    :disabled="item.busy"
                    @click="retryMemberPassword(item)"
                    class="cg-btn-primary cg-btn-sm shrink-0"
                  ><CgSpinner v-if="item.busy" :size="13" light />{{ item.busy ? t('修改中…') : t('验证并修改') }}</button>
                  <button
                    type="button"
                    :disabled="item.busy"
                    @click="skipMemberPassword(item)"
                    class="cg-btn-sm cg-btn-secondary shrink-0"
                  >{{ t('跳过') }}</button>
                </div>
              </div>
            </div>

            <div class="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                @click="closeClusterPwSync"
                class="cg-btn-sm cg-btn-secondary"
              >{{ clusterPwSync.items.some((x) => x.state === 'pending') ? t('跳过剩余并关闭') : t('完成') }}</button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

    <!-- Subscription QR Code Modal (only for sub_url) -->
    <Transition name="cg-modal">
      <div
        v-if="showSubQrModal && state.sub_url && state.sub_qr_data_url"
        id="sub-qr-modal"
        class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
        @click.self="showSubQrModal = false"
      >
        <div
          v-cg-dialog
          role="dialog"
          aria-modal="true"
          aria-labelledby="subqr-dialog-title"
          tabindex="-1"
          class="cg-modal-panel w-full max-w-sm bg-white rounded-2xl border border-slate-200/90 p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
        >
          <div class="flex items-center justify-between gap-2">
            <h3 id="subqr-dialog-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('订阅二维码') }}</h3>
            <button
              type="button"
              @click="showSubQrModal = false"
              class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer"
              :aria-label="t('关闭')"
            >
              ✕
            </button>
          </div>
          <div class="flex flex-col items-center gap-3 py-2">
            <img
              id="sub-qr"
              :src="state.sub_qr_data_url"
              :alt="t('订阅二维码')"
              class="cg-qr-box w-48 h-48 rounded-2xl p-2.5 border border-slate-200/90 shadow-xs"
            />
            <p class="text-xs text-slate-500 text-center">{{ t('扫码导入 Clash / Mihomo 订阅') }}</p>
          </div>
          <div class="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              @click="showSubQrModal = false"
              class="cg-btn-sm cg-btn-secondary"
            >
              {{ t('关闭') }}
            </button>
          </div>
        </div>
      </div>
    </Transition>

    <XmasArt v-if="isXmas" kind="snow" />
    <div class="cg-shell">
      <aside class="cg-side">
        <div class="cg-brand">
          <span class="cg-logo-wrap"><img src="/assets/logo.png" alt="" class="cg-logo" /><XmasArt v-if="isXmas" kind="hat" /></span>
          <div class="min-w-0">
            <div class="cg-wordmark text-[18px] leading-none text-[#1a2330]">ClashGate</div>
            <div class="cg-brand-sub">{{ t('简单安全的 Mihomo 服务端') }}</div>
          </div>
        </div>
        <div class="cg-nav-label">{{ t('导航') }}</div>
        <nav class="flex flex-col gap-1" :aria-label="t('导航')">
          <button
            v-for="item in navItems"
            :key="item.tab"
            :aria-current="item.active ? 'page' : undefined"
            :id="item.id"
            type="button"
            class="cg-nav"
            :class="item.locked ? 'is-locked' : { 'is-active': item.active }"
            @click="selectTab(item.tab)"
          >
            <CgIcon :name="item.icon" />{{ item.label }}
          </button>
        </nav>
        <div v-if="isXmas" class="cg-xmas-side" aria-hidden="true"><XmasArt kind="scene" /></div>
      </aside>

      <div class="cg-column">
    <!-- Topbar -->
    <header class="sticky top-0 z-30 cg-top">
      <div class="cg-topbar px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
        <div class="flex items-center gap-2.5 min-w-0 lg:hidden">
          <span class="cg-logo-wrap"><img src="/assets/logo.png" alt="" class="cg-logo" /><XmasArt v-if="isXmas" kind="hat" /></span>
          <span class="cg-wordmark text-[18px] text-slate-900">ClashGate</span>
        </div>
        <div class="hidden lg:block min-w-0">
          <div class="cg-page-title">{{ pageTitle }}</div>
        </div>

        <div class="cg-actions justify-end">
          <button
            type="button"
            :disabled="busyKey === '/action/reload'"
            @click="applyConfig"
            class="cg-tool px-3 py-1.5 rounded-lg text-xs font-semibold border disabled:opacity-50 transition cursor-pointer inline-flex items-center gap-1.5"
            :class="
              state.pending_reload_count > 0
                ? 'bg-amber-50 hover:bg-amber-100/80 border-amber-300/90 text-amber-900'
                : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-800'
            "
          >
            <CgSpinner v-if="busyKey === '/action/reload'" :size="13" inherit /><span>{{ busyKey === '/action/reload' ? t('应用中…') : t('应用配置') }}</span>
            <span
              v-if="state.pending_reload_count > 0"
              class="px-1.5 py-0.5 text-[10px] font-bold rounded-full bg-amber-500 text-white tabular-nums"
            >
              {{ state.pending_reload_count }}
            </span>
          </button>
          <button
            type="button"
            :disabled="busyKey === '/action/check-update' || busyKey === '/action/upgrade-self' || upgradeInProgress"
            @click="checkUpdateAndPrompt"
            class="cg-tool px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-slate-50 border border-slate-200 disabled:opacity-50 text-slate-700 transition cursor-pointer inline-flex items-center gap-1.5"
            :class="{ 'is-update': panelHasUpdate }"
            :title="panelHasUpdate ? updateHint(panelUpdate.latest) : undefined"
          >
            <CgSpinner v-if="busyKey === '/action/upgrade-self' || upgradeInProgress || busyKey === '/action/check-update'" :size="13" />
            <span>{{
              busyKey === '/action/upgrade-self' || upgradeInProgress
                ? t('升级中…')
                : busyKey === '/action/check-update'
                  ? t('检查中…')
                  : t('检查更新')
            }}</span>
            <CgIcon v-if="panelHasUpdate && busyKey !== '/action/check-update' && busyKey !== '/action/upgrade-self'" name="up" :size="13" />
          </button>
          <div class="cg-lang">
            <button
              type="button"
              class="cg-lang-btn"
              :aria-expanded="langOpen ? 'true' : 'false'"
              :aria-label="t('语言')"
              @click="toggleLangMenu"
            >
              <CgIcon name="lang" :size="14" />
              <span>{{ langLabel(lang) }}</span>
              <svg class="cg-lang-caret" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </button>
          </div>
          <form method="post" action="/logout" class="inline">
            <input type="hidden" name="csrf" :value="state.csrf" />
            <button
              type="submit"
              class="cg-tool px-2.5 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-rose-50 hover:text-rose-700 hover:border-rose-200 border border-slate-200 text-slate-600 transition cursor-pointer inline-flex items-center gap-1"
            >
              <CgIcon name="logout" :size="14" />
              {{ t('退出') }}
            </button>
          </form>
        </div>
      </div>
    </header>

    <!-- Main Container -->
    <main class="max-w-7xl w-full mx-auto px-4 sm:px-6 py-6 sm:py-7 space-y-6 flex-1">
      <!-- Status strip: homepage only -->
      <div v-show="activeTab === 'inbounds'" class="space-y-3">
        <div class="cg-rail" :class="{ 'is-3': !(state.pending_reload_count > 0) }">
          <!-- Runtime status: core state, nodes the core serves, uptime -->
          <div id="stat-card-status" class="cg-rail-cell" :class="`tone-${coreTone}`">
            <div class="cg-rail-head">
              <span class="cg-rail-title">
                <span class="cg-rail-icon" :class="`is-${coreTone}`"><CgIcon name="activity" :size="14" /></span>
                <span class="cg-rail-label">{{ t('运行状态') }}</span>
              </span>
              <span
                class="cg-stat-mode"
                :title="state.custom_config_mode ? t('自定义服务端') : t('默认服务端模板')"
              >{{ state.custom_config_mode ? t('自定义') : t('默认模板') }}</span>
            </div>
            <div class="cg-rail-main">
              <span class="cg-live" :class="`is-${coreTone}`"></span>
              <span class="cg-rail-big">{{ t(state.status.state_txt || '未知') }}</span>
            </div>
            <div class="cg-rail-sub">
              <span class="cg-rail-sub-key">{{ nodesOnlineText }}</span>
              <span v-if="uptimeText" class="cg-rail-sep" aria-hidden="true"></span>
              <span v-if="uptimeText" class="truncate">{{ uptimeText }}</span>
            </div>
          </div>

          <!-- Pending apply: hidden when empty; shown only when drafts are waiting to be applied -->
          <article
            v-if="state.pending_reload_count > 0"
            id="stat-card-pending-reload"
            role="button"
            tabindex="0"
            @click="togglePendingDiff"
            @keydown.enter.prevent="togglePendingDiff"
            @keydown.space.prevent="togglePendingDiff"
            class="cg-rail-cell is-pending is-action"
            :aria-expanded="showPendingDiff ? 'true' : 'false'"
          >
            <div class="cg-rail-head">
              <span class="cg-rail-title">
                <span class="cg-rail-icon is-warn"><CgIcon name="clock" :size="14" /></span>
                <span class="cg-rail-label">{{ t('待应用') }}</span>
              </span>
              <span class="cg-rail-chev" :class="{ 'is-open': showPendingDiff }">
                <CgIcon name="chevron" :size="14" />
              </span>
            </div>
            <div class="cg-rail-main">
              <span id="pending-reload-count" class="cg-rail-big tabular-nums">{{ state.pending_reload_count }}</span>
              <span class="cg-rail-unit">{{ t('项修改') }}</span>
            </div>
            <div class="cg-rail-sub">
              <span class="truncate">{{ showPendingDiff ? t('收起明细') : t('点开查看，点顶部「应用配置」生效') }}</span>
            </div>
          </article>

          <!-- Traffic: total since install, the split, and the speed between two refreshes -->
          <div id="stat-card-traffic" class="cg-rail-cell">
            <div class="cg-rail-head">
              <span class="cg-rail-title">
                <span class="cg-rail-icon is-blue"><CgIcon name="convert" :size="14" /></span>
                <span class="cg-rail-label">{{ t('流量') }}</span>
              </span>
              <bdi v-if="trafficRate" class="cg-rail-rate" dir="ltr" :title="t('最近 15 秒的平均速度')">
                ↓ {{ trafficRate.down }}/s · ↑ {{ trafficRate.up }}/s
              </bdi>
            </div>
            <div class="cg-rail-main">
              <bdi class="cg-rail-big tabular-nums" dir="ltr">{{ trafficDisplay }}</bdi>
            </div>
            <div class="cg-rail-sub tabular-nums">
              <bdi class="cg-rail-chip" dir="ltr"><span class="cg-dir-down">↓</span> {{ trafficDown }}</bdi>
              <bdi class="cg-rail-chip" dir="ltr"><span class="cg-dir-up">↑</span> {{ trafficUp }}</bdi>
            </div>
          </div>

          <!-- Version: core + panel, each with its own update shortcut -->
          <div id="stat-card-version" class="cg-rail-cell">
            <div class="cg-rail-head">
              <span class="cg-rail-title">
                <span class="cg-rail-icon is-slate"><CgIcon name="layers" :size="14" /></span>
                <span class="cg-rail-label">{{ t('版本') }}</span>
              </span>
              <span v-if="state.update_channel === 'test'" class="cg-chan">{{ t('测试通道') }}</span>
            </div>
            <div class="cg-ver-stack">
              <div class="cg-ver-row">
                <span class="cg-ver-k">{{ t('内核') }}</span>
                <bdi class="cg-ver-v" dir="ltr">{{ versionLabel(state.mihomo_version) || '—' }}</bdi>
                <button
                  v-if="coreHasUpdate"
                  type="button"
                  class="cg-ver-up"
                  :disabled="!!busyKey"
                  :title="updateHint(coreUpdate.latest)"
                  @click="confirmUpdateCore"
                ><CgIcon name="up" :size="12" /><bdi dir="ltr">{{ versionLabel(coreUpdate.latest) || t('可更新') }}</bdi></button>
              </div>
              <div class="cg-ver-row">
                <span class="cg-ver-k">{{ t('面板') }}</span>
                <bdi class="cg-ver-v" dir="ltr">{{ versionLabel(state.version) || '—' }}</bdi>
                <button
                  v-if="panelHasUpdate"
                  type="button"
                  class="cg-ver-up"
                  :disabled="!!busyKey || upgradeInProgress"
                  :title="updateHint(panelUpdate.latest)"
                  @click="checkUpdateAndPrompt"
                ><CgIcon name="up" :size="12" /><bdi dir="ltr">{{ versionLabel(panelUpdate.latest) || t('可更新') }}</bdi></button>
              </div>
            </div>
          </div>
        </div>

        <!-- Certificate problem only (temporary / missing / expiring): the fix is on the HTTPS Certs page. -->
        <button
          v-if="certAlert"
          id="cert-alert"
          type="button"
          class="w-full flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-start text-sm text-amber-900 hover:bg-amber-100/70 transition cursor-pointer"
          @click="selectTab('certs')"
        >
          <span class="flex items-center gap-2 min-w-0">
            <CgIcon name="shield" :size="15" />
            <span class="cg-wrap">{{ certAlert }}</span>
          </span>
          <span class="shrink-0 inline-flex items-center gap-1 text-xs font-semibold">{{ t('去处理') }}<CgIcon name="chevron" :size="13" class="rtl:rotate-180" /></span>
        </button>

        <Transition name="cg-collapse">
          <div
            v-if="showPendingDiff && state.pending_reload_count > 0"
            id="pending-reload-diff-panel"
            class="rounded-2xl border px-4 py-3.5 text-xs space-y-2.5 bg-amber-50/90 border-amber-200/90 text-amber-950"
          >
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="font-semibold flex items-center gap-2">
                <span class="w-2 h-2 rounded-full bg-amber-500"></span>
                <span>{{ t('待生效变更明细') }}（{{ state.pending_reload_count }}）</span>
              </div>
              <button
                id="discard-pending-btn"
                type="button"
                :disabled="busyKey === '/action/discard-pending' || busyKey === '/action/reload'"
                @click="confirmDiscardPending"
                class="px-3 py-1 rounded-lg text-xs font-semibold bg-white hover:bg-rose-50 text-rose-600 border border-rose-200/90 disabled:opacity-50 transition cursor-pointer inline-flex items-center justify-center gap-1.5"
              >
                <CgSpinner v-if="busyKey === '/action/discard-pending'" :size="13" inherit />{{ busyKey === '/action/discard-pending' ? t('丢弃中…') : t('丢弃草稿') }}
              </button>
            </div>
            <div v-if="state.pending_reload_items && state.pending_reload_items.length > 0" class="space-y-1">
              <div
                v-for="(it, idx) in state.pending_reload_items"
                :key="idx"
                class="px-3 py-1.5 rounded-xl bg-white/95 border border-amber-200/60 text-slate-800"
              >
                {{ formatPendingItem(it) }}
              </div>
            </div>
            <div v-else class="text-slate-500">{{ t('暂无待生效的变更') }}</div>
          </div>
        </Transition>

      </div>

      <nav class="cg-mobile-nav lg:hidden" :aria-label="t('导航')">
        <button
          v-for="item in navItems"
          :key="'m-' + item.tab"
          :aria-current="item.active ? 'page' : undefined"
          type="button"
          class="cg-nav"
          :class="item.locked ? 'is-locked' : { 'is-active': item.active }"
          @click="selectTab(item.tab)"
        >
          <CgIcon :name="item.icon" :size="15" />{{ item.label }}
        </button>
      </nav>

      <!-- TAB 1 (HOMEPAGE): Subscription Link + Zashboard -->
      <Transition name="cg-tab" mode="out-in">
        <InboundsPage v-if="activeTab === 'inbounds'" key="inbounds" />

      <!-- TAB: Inbound Nodes & Add Node -->
        <NodesPage v-else-if="activeTab === 'nodes'" key="nodes" />

      <!-- TAB 2: Server Outbounds & External Subscriptions -->
        <OutboundsPage v-else-if="activeTab === 'outbounds'" key="outbounds" />

      <!-- TAB 3: Readable Config Converter (Dedicated Converter Page) -->

      <!-- TAB: Server Routing -->
        <RoutingPage v-else-if="activeTab === 'routing'" key="routing" />

        <!-- Cluster: other ClashGate panels as hidden outbounds -->
        <ClusterPage v-else-if="activeTab === 'cluster'" key="cluster" />
        <ReadablePage v-else-if="activeTab === 'readable'" key="readable" />

      <!-- TAB 4: Custom Mihomo Server Config -->
        <AdvancedPage v-else-if="activeTab === 'advanced'" key="advanced" />

      <!-- TAB 5: HTTPS Certificate Management -->
        <CertsPage v-else-if="activeTab === 'certs'" key="certs" />

      <!-- Settings -->
        <SettingsPage v-else-if="activeTab === 'settings'" key="settings" />
        <AboutPage v-else-if="activeTab === 'about'" key="about" />
      </Transition>
    </main>
    <div v-if="isXmas" class="cg-xmas-foot" aria-hidden="true"><XmasArt kind="scene" /></div>
      </div>
    </div>
  </div>
  <Teleport to="body">
    <div v-if="langOpen" class="cg-lang-menu" :style="langMenuStyle" role="listbox" :aria-label="t('语言')">
      <button
        v-for="code in LANGS"
        :key="code"
        type="button"
        role="option"
        class="cg-lang-item"
        :class="{ 'is-active': lang === code }"
        :aria-selected="lang === code ? 'true' : 'false'"
        @click="pickLang(code)"
      >
        <span dir="auto">{{ langLabel(code) }}</span>
        <CgIcon v-if="lang === code" name="check" :size="14" />
      </button>
    </div>
  </Teleport>
</template>
