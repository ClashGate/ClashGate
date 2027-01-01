<script setup>
import { computed } from 'vue'
import CgIcon from './CgIcon.vue'
import { t } from './i18n.js'
import { usePanel } from './composables/usePanel.js'

const { state, panelUpdate, panelHasUpdate, upgradeStage, busyKey, versionLabel,
  updateHint, checkUpdateAndPrompt, showUpgradeIssue } = usePanel()

const phase = computed(() => {
  if (upgradeStage.value) return upgradeStage.value
  if (busyKey.value === '/action/check-update') return 'checking'
  if (busyKey.value === '/action/upgrade-self') return 'prepare'
  return panelHasUpdate.value ? 'available' : 'idle'
})
const issue = computed(() => ['failed', 'partial', 'timeout'].includes(phase.value))
const running = computed(() => !issue.value && !['idle', 'available', 'success'].includes(phase.value))
const caption = computed(() => ({
  checking: t('检查中…'),
  prepare: t('升级中…'),
  core: t('正在更新内核'),
  geo: t('正在检查地理数据'),
  download: t('正在下载面板'),
  install: t('正在安装面板'),
  restart: t('正在重启服务'),
  reconnect: t('等待重新连接'),
  verify: t('正在检查服务状态'),
  success: t('升级成功'),
  partial: t('内核未更新'),
  failed: t('升级失败'),
  timeout: t('升级超时'),
})[phase.value])
</script>

<template>
  <div id="stat-card-version" class="cg-rail-cell" :data-phase="phase" :class="{ 'is-busy': running }">
    <div class="cg-ver-art" aria-hidden="true">
      <div class="aurora"></div>
      <svg v-if="running || issue || phase === 'success'" class="orbit" viewBox="0 0 80 80"
        fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="4">
        <circle cx="40" cy="40" r="36" opacity=".17"/>
        <circle v-if="running" class="arc" cx="40" cy="40" r="36" stroke-dasharray="98 26 18 85"/>
        <circle v-else cx="40" cy="40" r="36"/>
        <path v-if="issue" d="M40 24V44M40 55v1"/>
        <path v-else-if="running" class="lift" d="M27 40L40 27 53 40M40 27V54"/>
        <path v-else class="tick" d="M24 40L35 51 57 29"/>
      </svg>
    </div>
    <div class="cg-rail-head">
      <span class="cg-rail-title">
        <span class="cg-rail-icon is-slate"><CgIcon name="layers" :size="14" /></span>
        <span class="cg-rail-label">{{ t('面板版本') }}</span>
      </span>
    </div>
    <div class="cg-rail-main">
      <bdi :key="state.version" class="cg-rail-big tabular-nums" dir="ltr">{{ versionLabel(state.version) || '—' }}</bdi>
      <button v-if="phase === 'available'" type="button" class="cg-ver-up" :disabled="!!busyKey"
        :title="updateHint(panelUpdate.latest)" @click="checkUpdateAndPrompt">
        <CgIcon name="up" :size="12" /><bdi dir="ltr">{{ versionLabel(panelUpdate.latest) || t('可更新') }}</bdi>
      </button>
    </div>
    <div class="cg-rail-sub" aria-live="polite" aria-atomic="true">
      <button v-if="issue" type="button" @click="showUpgradeIssue">{{ caption }} · {{ t('查看详情') }}</button>
      <span v-else-if="caption" :key="phase" class="phase">{{ caption }}</span>
      <span v-else :class="state.update_channel === 'test' ? 'cg-chan' : 'cg-rail-sub-key'">
        {{ state.update_channel === 'test' ? t('测试通道') : t('正式通道') }}
      </span>
    </div>
  </div>
</template>

<style scoped>
#stat-card-version { --accent: #3688ed; --glow: #9865ef; }
#stat-card-version:is([data-phase="available"],[data-phase="success"]) { --accent: #079e83; --glow: #45dfab; }
#stat-card-version:is([data-phase="restart"],[data-phase="reconnect"]) { --accent: #9865eb; --glow: #8687f1; }
#stat-card-version:is([data-phase="partial"],[data-phase="timeout"]) { --accent: #db811a; --glow: #ffbb28; }
#stat-card-version[data-phase="failed"] { --accent: #e34959; --glow: #ff8396; }
.aurora {
  position: absolute;
  inset: -45% -32% -45% 10%;
  opacity: .36;
  background:
    radial-gradient(ellipse 42% 22% at 55% 64%, var(--glow), transparent),
    radial-gradient(ellipse 39% 30% at 54% 36%, var(--accent), transparent),
    radial-gradient(ellipse 34% 18% at 34% 62%, #59ccef, transparent);
  transform: rotate(-22deg);
}
.orbit { position: absolute; top: 14px; right: 7%; width: min(22%, 68px); color: var(--accent); }
.cg-rail-sub button { font-weight: 600; cursor: pointer; text-decoration: underline; text-underline-offset: 3px; }
.cg-rail-sub button, .phase { color: color-mix(in srgb, var(--accent) 59%, #122037); }
[data-theme="dark"] .cg-rail-sub button, [data-theme="dark"] .phase { color: color-mix(in srgb, var(--accent) 48%, white); }
.is-busy::before {
  content: ""; position: absolute; inset: auto 0 0; height: 3px;
  background: linear-gradient(90deg, transparent, var(--accent), var(--glow), transparent);
}
@media (prefers-reduced-motion: no-preference) {
  .aurora { animation: sweep 9s ease-in-out infinite alternate; }
  .is-busy .aurora { animation-duration: 2.4s; }
  .is-busy::before { animation: scan 1.8s ease-in-out infinite; }
  [data-phase="checking"] .cg-ver-art::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(108deg, transparent 38%, #73d2ff47 50%, transparent 62%);
    animation: scan 1.4s infinite;
  }
  .arc { transform-origin: center; animation: turn 1.45s linear infinite; }
  .lift { animation: float 1.45s ease-in-out infinite; }
  [data-phase="reconnect"] .orbit { animation: breathe 1.7s ease-in-out infinite; }
  [data-phase="failed"] .orbit { animation: shake .36s ease-out; }
  [data-phase="success"] .orbit { animation: ripple .85s ease-out; border-radius: 50%; }
  .tick { stroke-dasharray: 50; animation: draw .48s ease-out; }
  .cg-rail-big, .phase { animation: enter .32s ease-out; }
}
@keyframes sweep { to { transform: translate(-8%, 7%) rotate(12deg) scale(1.12); } }
@keyframes scan { from { transform: translateX(-100%); } to { transform: translateX(100%); } }
@keyframes turn { to { transform: rotate(360deg); } }
@keyframes float { 50% { transform: translateY(-6px); } }
@keyframes breathe { 50% { transform: scale(.85); opacity: .58; } }
@keyframes shake { 25%,75% { transform: translateX(-3px); } 50% { transform: translateX(3px); } }
@keyframes ripple { from { box-shadow: 0 0 0 0 #2ecc9950; } to { box-shadow: 0 0 0 90px transparent; } }
@keyframes draw { from { stroke-dashoffset: 50; } }
@keyframes enter { from { opacity: 0; transform: translateY(9px); } }
</style>
