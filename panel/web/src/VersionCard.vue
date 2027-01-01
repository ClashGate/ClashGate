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
      <svg viewBox="0 0 360 130" preserveAspectRatio="none" fill="none">
        <defs>
          <linearGradient id="cg-thread" x1="0" x2="1">
            <stop stop-color="var(--near)" stop-opacity="0" />
            <stop offset=".38" stop-color="var(--near)" />
            <stop offset=".7" stop-color="var(--far)" />
            <stop offset="1" stop-color="var(--edge)" />
          </linearGradient>
        </defs>
        <g v-for="layer in 2" :key="layer" stroke="url(#cg-thread)" class="silk">
          <path v-for="i in 16" :key="i" :d="`M 90 ${136 - i * 2}
            C 160 ${165 - i * 5}, 194 ${14 + i * 6}, 258 ${58 + i * 3}
            S 348 ${168 - i * 9}, 406 ${58 - i * 3}`" />
        </g>
      </svg>
    </div>
    <div class="cg-rail-head">
      <span class="cg-rail-title">
        <span class="cg-rail-icon is-blue">
          <CgIcon :name="issue ? 'alert' : phase === 'success' ? 'check' : 'layers'" :size="15" />
        </span>
        <span class="cg-rail-label">{{ t('面板版本') }}</span>
      </span>
      <span class="branch" dir="ltr" :title="state.update_channel === 'test' ? t('测试通道') : t('正式通道')">
        <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
          <circle cx="4" cy="3" r="2"/><circle cx="4" cy="13" r="2"/><circle cx="12" cy="4" r="2"/>
          <path d="M4 5V11M12 6C12 10 5 8 4 11"/>
        </svg>
        {{ state.update_channel === 'test' ? 'test' : 'main' }}
      </span>
    </div>
    <div class="version-body" aria-live="polite" aria-atomic="true">
      <bdi :key="state.version" class="cg-rail-big tabular-nums" dir="ltr">{{ versionLabel(state.version) || '—' }}</bdi>
      <div class="feedback">
        <button v-if="phase === 'available'" type="button" :disabled="!!busyKey" @click="checkUpdateAndPrompt">
          {{ panelUpdate.latest ? updateHint(panelUpdate.latest) : t('可更新') }}
        </button>
        <button v-else-if="issue" type="button" @click="showUpgradeIssue">{{ caption }} · {{ t('查看详情') }}</button>
        <span v-else-if="caption" :key="phase">{{ caption }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
#stat-card-version {
  --near: #36b8e9;
  --far: #7472ea;
  --edge: #da90d0;
  --status: #2461b3;
  grid-template-rows: 26px 60px;
  gap: 4px;
}
#stat-card-version:is([data-phase="available"],[data-phase="success"]) {
  --near: #25b891; --far: #22a5cd; --edge: #5781d8; --status: #067961;
}
#stat-card-version:is([data-phase="partial"],[data-phase="timeout"]) {
  --near: #e7a143; --far: #eb8d64; --edge: #da7382; --status: #a45112;
}
#stat-card-version[data-phase="failed"] {
  --near: #f17f8c; --far: #dc4367; --edge: #bb60ad; --status: #bc294c;
}
.cg-ver-art {
  mask-image: linear-gradient(transparent, black 40%);
  background: radial-gradient(ellipse 59% 80% at 83% 82%, color-mix(in srgb, var(--far) 13%, transparent), transparent),
              radial-gradient(ellipse 50% 70% at 56% 100%, color-mix(in srgb, var(--near) 14%, transparent), transparent);
}
.cg-ver-art svg { width: 100%; height: 100%; }
.silk { stroke-width: 1; opacity: .54; transform-origin: 75% 62%; }
.silk + .silk { opacity: .28; transform: translateY(7px) rotate(-11deg); }
.branch {
  display: inline-flex;
  gap: 5px;
  align-items: center;
  font: 500 12px/1.3 ui-monospace, monospace;
  color: #63748e;
}
[data-theme="dark"] .branch { color: #afbed6; }
.version-body { position: relative; align-self: stretch; min-width: 0; }
.version-body .cg-rail-big {
  display: block;
  width: fit-content;
  max-width: 100%;
  font-size: 30px;
  font-weight: 650;
  letter-spacing: -.045em;
  line-height: 36px;
  white-space: nowrap;
}
[data-phase="idle"] .cg-rail-big { transform: translateY(10px); }
.feedback {
  color: var(--status);
  font-size: 12px;
  font-weight: 550;
  line-height: 22px;
}
[data-theme="dark"] .feedback { color: color-mix(in srgb, var(--status) 39%, white); }
.feedback button { cursor: pointer; text-decoration: underline; text-underline-offset: 4px; text-decoration-color: color-mix(in srgb, currentColor 40%, transparent); }
.feedback button:hover { text-decoration-color: currentColor; }
.feedback button:disabled { cursor: default; opacity: .65; }
.feedback > * { display: block; max-width: 100%; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
@media (prefers-reduced-motion: no-preference) {
  .silk { animation: drift 10s ease-in-out infinite alternate; }
  .silk + .silk { animation: drift 13s ease-in-out -5s infinite alternate-reverse; }
  .is-busy .silk + .silk {
    opacity: .8;
    stroke-dasharray: 48 330;
    stroke-linecap: round;
    stroke-width: 1.4;
    animation: stream 1.9s linear infinite;
  }
  [data-phase="checking"] .silk + .silk { animation-duration: 1.1s; }
  .cg-rail-big { transition: transform .26s ease-out; }
  .feedback > *, [data-phase="success"] .cg-rail-big { animation: rise .32s ease-out; }
}
@keyframes drift {
  from { transform: translateY(8px) rotate(-12deg); }
  to { transform: translateY(-5px) rotate(9deg); }
}
@keyframes stream { from { stroke-dashoffset: 378; } to { stroke-dashoffset: 0; } }
@keyframes rise { from { opacity: 0; transform: translateY(5px); } }
</style>
