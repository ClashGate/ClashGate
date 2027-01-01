// Panel state and actions for the core / panel update checks and upgrades.
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, computed } from 'vue'
import { t } from '../i18n.js'
import { getJson, postForm, formatFetchError, timeoutSignal } from './api.js'

export function useUpdates(p) {
  const { applyServerState, busyKey, guardBusy, openConfirmDialog, postAction, showToast, showVersionPanel, state } = p

  const coreUpdate = computed(() => state.update_check.core || {})
  const panelUpdate = computed(() => state.update_check.panel || {})

  // update-state: pure helpers (mirrored by tests/test_panel.py)
  // Versions compare as integer tuples like the backend's parse_version_tuple (1.15 > 1.14, 1.15.0 == 1.15).
  function cgVersionTuple(v) {
    const nums = (String(v || '').trim().replace(/^v/i, '').match(/\d+/g) || ['0']).map(Number)
    while (nums.length > 1 && nums[nums.length - 1] === 0) nums.pop()
    return nums
  }
  function cgVersionNewer(a, b) {
    const x = cgVersionTuple(a), y = cgVersionTuple(b)
    for (let i = 0; i < Math.max(x.length, y.length); i++) {
      const d = (x[i] || 0) - (y[i] || 0)
      if (d) return d > 0
    }
    return false
  }
  // The badge is shown only for a version strictly newer than what is installed now,
  // and never while an upgrade is running or the page is about to reload after one.
  function cgShowUpdate(slot, installed, upgrading) {
    if (upgrading || !slot || !slot.has_update) return false
    if (!slot.latest || !installed) return true
    return cgVersionNewer(slot.latest, installed)
  }
  // After an upgrade lands, the cached check result describes the old build: drop it.
  function cgSlotAfterUpgrade(slot, version) {
    return { ...(slot || {}), current: version || (slot && slot.current) || '', has_update: false }
  }
  // end update-state

  const upgradeInProgress = ref(false)
  const upgradeStage = ref('')
  const upgradeIssue = ref('')
  const resultKey = 'clashgate_upgrade_result'
  function rememberResult() {
    try {
      sessionStorage.setItem(resultKey, JSON.stringify({
        version: state.version, stage: upgradeStage.value, time: Date.now(),
      }))
    } catch { /* storage may be unavailable */ }
  }
  function restoreResult() {
    try {
      const result = JSON.parse(sessionStorage.getItem(resultKey))
      sessionStorage.removeItem(resultKey)
      if (!result || result.version !== state.version || Date.now() - result.time > 30000) return
      if (!['success', 'partial', 'failed', 'timeout'].includes(result.stage)) return
      upgradeStage.value = result.stage
      if (result.stage === 'success') {
        setTimeout(() => { if (upgradeStage.value === 'success') upgradeStage.value = '' }, 3600)
      }
    } catch { /* storage may be unavailable */ }
  }
  function showUpgradeIssue() {
    if (upgradeStage.value === 'partial') {
      showToast(t('面板已升级到 {v}，但 Mihomo 内核这次没有更新成功，可以稍后在设置中单独更新内核', { v: state.version }), false)
    } else if (upgradeStage.value === 'timeout') {
      showToast(t('升级超时，请检查当前版本'), false)
    } else {
      showToast(t('升级失败：{msg}', { msg: upgradeIssue.value || t('操作失败') }), false)
    }
    upgradeStage.value = ''
  }
  const panelHasUpdate = computed(() =>
    cgShowUpdate(panelUpdate.value, state.version, upgradeInProgress.value || busyKey.value === '/action/upgrade-self')
  )
  const coreHasUpdate = computed(() =>
    cgShowUpdate(coreUpdate.value, state.mihomo_version, upgradeInProgress.value || busyKey.value === '/action/update-core')
  )

  function versionLabel(v) {
    const s = String(v || '').trim()
    if (!s) return ''
    return /^v/i.test(s) ? s : `v${s}`
  }

  function updateHint(v) {
    const label = versionLabel(v)
    return label ? t('有新版本 {v}', { v: label }) : t('有新版本')
  }

  function applyUpdateCheck(src) {
    if (!src || typeof src !== 'object') return
    state.update_check = {
      core: mergeUpdateSlot(state.update_check.core, src.core),
      panel: mergeUpdateSlot(state.update_check.panel, src.panel),
    }
  }

  function mergeUpdateSlot(prev, next) {
    const base = {
      checked_at: 0,
      current: '',
      latest: '',
      has_update: false,
      ...(prev || {}),
    }
    if (!next || typeof next !== 'object') return base
    const prevTs = Number(base.checked_at || 0)
    const nextTs = Number(next.checked_at || 0)
    if (!nextTs || nextTs < prevTs) return base
    return {
      ...base,
      ...next,
      checked_at: nextTs,
      has_update: !!next.has_update,
    }
  }

  function confirmUpdateCore() {
    if (guardBusy()) return
    openConfirmDialog({
      title: t('更新内核'),
      message: t('将下载最新的 Mihomo 内核并重启。重启时所有连接会中断几秒钟，客户端会自动重连。'),
      confirmText: t('确认更新'),
      tone: 'amber',
      onConfirm: () => updateCoreDirect(),
    })
  }

  async function updateCoreDirect() {
    if (guardBusy()) return
    busyKey.value = '/action/update-core'
    try {
      let sawRunning = false
      let startErr = null
      try {
        const { data: startData, unauthorized } = await postForm(
          '/action/update-core',
          { async: '1' },
          { csrf: state.csrf, signal: timeoutSignal(15000) }
        )
        if (unauthorized) return
        if (startData && startData.running === false) {
          if (startData.state) applyServerState(startData.state)
          showToast(startData.msg || (startData.ok ? t('内核更新成功') : t('更新内核失败')), !!startData.ok)
          return
        }
        if (startData && startData.running === true) sawRunning = true
      } catch (e) {
        startErr = e
        // Fall through to poll /api/update-core-status in case the request reached the server
      }

      const deadline = Date.now() + 180000
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 1200))
        try {
          const { data: pollData, unauthorized } = await getJson('/api/update-core-status', { signal: timeoutSignal(10000) })
          if (unauthorized) return
          if (pollData && pollData.running === true) {
            sawRunning = true
            continue
          }
          if (pollData && pollData.running === false) {
            if (!sawRunning) {
              showToast(startErr ? formatFetchError(startErr) : t('更新内核失败'), false)
              return
            }
            if (pollData.state) applyServerState(pollData.state)
            showToast(pollData.msg || (pollData.ok ? t('内核更新成功') : t('更新内核失败')), !!pollData.ok)
            return
          }
        } catch {
          // Transient connection drop while mihomo restarts — keep polling
        }
      }
      showToast(t('更新内核等待超时，请刷新页面查看内核版本状态'), false)
    } finally {
      busyKey.value = ''
    }
  }

  function toggleVersionPanel() {
    showVersionPanel.value = !showVersionPanel.value
  }

  async function checkUpdateAndPrompt() {
    if (!upgradeInProgress.value) upgradeStage.value = ''
    const res = await postAction('/action/check-update', {}, '/action/check-update', { silentToast: true })
    if (!res) return
    if (!res.ok) {
      showToast(res.msg || t('操作失败'), false, res.detail || '')
      return
    }
    const hasUpdate = !!res.has_update
    state.update_check.panel = {
      checked_at: Math.floor(Date.now() / 1000),
      current: res.current_version || state.version,
      latest: res.latest_version || '',
      has_update: hasUpdate,
    }
    if (hasUpdate) {
      const latest = res.latest_version || t('最新版')
      const current = res.current_version || state.version
      openConfirmDialog({
        title: t('检查更新'),
        message: t('检测到新版本 v{latest}（当前版本 v{current}），是否立即升级？', { latest, current }),
        confirmText: t('立即升级'),
        tone: 'emerald',
        onConfirm: () => postAction('/action/upgrade-self', {}, '/action/upgrade-self'),
      })
      return
    }
    if (res.msg) showToast(res.msg, true)
  }

  async function resumeUpgradeIfRunning() {
    restoreResult()
    // Page opened/refreshed mid-upgrade: keep tracking it and auto-refresh when done.
    try {
      const res = await fetch('/api/upgrade-status', {
        headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' },
        credentials: 'same-origin',
        cache: 'no-store',
        signal: timeoutSignal(10000),
      })
      if (!res.ok) return
      const d = await res.json()
      const age = Date.now() / 1000 - Number(d.started_at || 0)
      if (upgradeStage.value === 'failed' && d.state === 'done') upgradeIssue.value = d.tail || `exit ${d.rc}`
      if (d && d.state === 'running' && age < 600 && upgradeStage.value !== 'timeout') reloadPanelAfterUpgrade(d.from || state.version)
    } catch {}
  }

  async function reloadPanelAfterUpgrade(previousVersion) {
    if (upgradeInProgress.value) return
    // Upgrade runs detached on the server; the panel restarts during it.
    // Poll status (tolerating connection drops) until done, then report + reload.
    // Once we decide to reload, the page stays in the "upgrading" state until the browser
    // replaces it: location.reload() returns at once and the old page keeps rendering for a
    // moment, which used to flash the stale "update available" badge.
    const deadline = Date.now() + 360000
    upgradeStage.value = 'prepare'
    upgradeIssue.value = ''
    let reloading = false
    const reloadSoon = async (ms, version) => {
      reloading = true
      if (version) {
        state.version = version
        state.update_check = { ...state.update_check, panel: cgSlotAfterUpgrade(state.update_check.panel, version) }
      }
      await new Promise((r) => setTimeout(r, ms))
      rememberResult()
      window.location.reload()
    }
    upgradeInProgress.value = true
    try {
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2000))
        let d = null
        try {
          const res = await fetch('/api/upgrade-status', {
            headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' },
            credentials: 'same-origin',
            cache: 'no-store',
            signal: timeoutSignal(10000),
          })
          if (res.status === 401) { reloading = true; window.location.reload(); return }
          if (!res.ok) throw new Error(String(res.status))
          d = await res.json()
        } catch {
          if (upgradeStage.value !== 'reconnect') showToast(t('等待重新连接'), true)
          upgradeStage.value = 'reconnect'
          continue
        }
        // A new process can serve requests before the updater writes its exit status.
        // Never discard a real failure or core warning just because the version changed.
        if (d?.state === 'running') {
          upgradeStage.value = d.stage || 'prepare'
          continue
        }
        if (d?.version && previousVersion && d.version !== previousVersion && !d.state) {
          d = { ...d, state: 'done', rc: 0 }
        }
        if (!d || d.state !== 'done') continue
        if (Number(d.rc) === 0) {
          upgradeStage.value = d.core_failed ? 'partial' : 'success'
          if (d.core_failed) {
            // 1.43: the panel was updated, the Mihomo core could not be (no version info / download failed)
            showToast(t('面板已升级到 {v}，但 Mihomo 内核这次没有更新成功，可以稍后在设置中单独更新内核', { v: d.version || '' }), false)
            await reloadSoon(4000, d.version)
            return
          }
          showToast(t('升级成功！当前版本 {v}，即将刷新页面', { v: d.version || '' }), true)
          await reloadSoon(800, d.version)
          return
        }
        upgradeStage.value = 'failed'
        upgradeIssue.value = d.tail || `exit ${d.rc}`
        showToast(t('升级失败：{msg}', { msg: d.tail || `exit ${d.rc}` }), false)
        if (d.version && previousVersion && d.version !== previousVersion) {
          await reloadSoon(2500, d.version)
        }
        return
      }
      upgradeStage.value = 'timeout'
      showToast(t('升级超时，正在刷新页面……'), false)
      await reloadSoon(1500, '')
    } finally {
      if (!reloading) upgradeInProgress.value = false
    }
  }

  return {
    coreUpdate,
    panelUpdate,
    cgVersionTuple,
    cgVersionNewer,
    cgShowUpdate,
    cgSlotAfterUpgrade,
    upgradeInProgress, upgradeStage, showUpgradeIssue,
    panelHasUpdate,
    coreHasUpdate,
    versionLabel,
    updateHint,
    applyUpdateCheck,
    mergeUpdateSlot,
    confirmUpdateCore,
    updateCoreDirect,
    toggleVersionPanel,
    checkUpdateAndPrompt,
    resumeUpgradeIfRunning,
    reloadPanelAfterUpgrade,
  }
}
