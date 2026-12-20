// Panel state and actions for the settings page (password, custom server, auto update, channel).
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, reactive, watch } from 'vue'
import { t } from '../i18n.js'
import { postForm, formatFetchError } from './api.js'

export function useSettings(p) {
  const { activeTab, busyKey, openConfirmDialog, postAction, selectTab, showToast, state } = p

  const showMcpModal = ref(false)
  function openMcpModal() {
    if (state.mcp_enabled && state.mcp_token) showMcpModal.value = true
  }
  function closeMcpModal() {
    showMcpModal.value = false
  }
  watch(() => Boolean(state.mcp_enabled && state.mcp_token), (ok) => {
    if (!ok) showMcpModal.value = false
  })
  watch(activeTab, () => {
    showMcpModal.value = false
  })

  // Change Password Modal state
  const showPasswordModal = ref(false)
  const passwordStep = ref('form') // 'form' | 'confirm-cluster'
  const passwordForm = reactive({
    current_password: '',
    new_password: '',
    confirm_password: '',
  })
  const clusterPwSync = reactive({
    show: false,
    newPassword: '',
    okCount: 0,
    items: [],
  })

  function openPasswordModal() {
    passwordForm.current_password = ''
    passwordForm.new_password = ''
    passwordForm.confirm_password = ''
    passwordStep.value = 'form'
    showPasswordModal.value = true
  }

  function closePasswordModal() {
    showPasswordModal.value = false
    passwordStep.value = 'form'
    passwordForm.current_password = ''
    passwordForm.new_password = ''
    passwordForm.confirm_password = ''
  }

  function closeClusterPwSync() {
    clusterPwSync.show = false
    clusterPwSync.newPassword = ''
    clusterPwSync.okCount = 0
    clusterPwSync.items = []
  }

  async function executeChangePassword(syncCluster) {
    if (busyKey.value) return
    const curPw = passwordForm.current_password
    const newPw = passwordForm.new_password
    const confirmPw = passwordForm.confirm_password
    const res = await postAction(
      '/action/change-password',
      {
        current_password: curPw,
        new_password: newPw,
        confirm_password: confirmPw,
      },
      '/action/change-password'
    )
    if (!res || !res.ok) {
      passwordStep.value = 'form'
      return
    }
    if (!syncCluster || !(state.cluster && state.cluster.members && state.cluster.members.length)) {
      closePasswordModal()
      return
    }
    busyKey.value = 'cluster-pw-sync'
    try {
      const { data, unauthorized } = await postForm(
        '/cluster/sync-password',
        { current_password: curPw, new_password: newPw },
        { csrf: state.csrf }
      )
      if (unauthorized) {
        closePasswordModal()
        return
      }
      const results = (data && Array.isArray(data.results)) ? data.results : []
      const okCount = results.filter((r) => r.status === 'ok').length
      const failed = results.filter((r) => r.status !== 'ok')
      closePasswordModal()
      if (!failed.length) {
        showToast(t('本机及全部 {n} 个集群成员的密码已统一修改', { n: okCount }), true)
        return
      }
      clusterPwSync.newPassword = newPw
      clusterPwSync.okCount = okCount
      clusterPwSync.items = failed.map((r) => ({
        id: r.id,
        name: r.name,
        url: r.url,
        status: r.status,
        msg: r.msg || t('原密码不正确'),
        oldPassword: '',
        state: 'pending',
        busy: false,
      }))
      clusterPwSync.show = true
    } catch (e) {
      closePasswordModal()
      showToast(formatFetchError(e), false)
    } finally {
      if (busyKey.value === 'cluster-pw-sync') busyKey.value = ''
    }
  }

  async function submitChangePassword() {
    if (busyKey.value) return
    if (!passwordForm.current_password) {
      showToast(t('请输入当前密码'), false)
      return
    }
    if (!passwordForm.new_password || passwordForm.new_password.length < 8) {
      showToast(t('新密码长度至少 8 位'), false)
      return
    }
    if (passwordForm.new_password !== passwordForm.confirm_password) {
      showToast(t('两次输入的新密码不一致'), false)
      return
    }
    if (state.cluster && state.cluster.members && state.cluster.members.length > 0 && passwordStep.value === 'form') {
      passwordStep.value = 'confirm-cluster'
      return
    }
    await executeChangePassword(false)
  }

  async function retryMemberPassword(item) {
    if (!item || item.busy || item.state !== 'pending') return
    if (!item.oldPassword) {
      showToast(t('请输入该成员当前的旧密码'), false)
      return
    }
    item.busy = true
    try {
      const { data, unauthorized } = await postForm(
        '/cluster/member-change-password',
        {
          id: item.id,
          current_password: item.oldPassword,
          new_password: clusterPwSync.newPassword,
        },
        { csrf: state.csrf }
      )
      if (unauthorized) {
        closeClusterPwSync()
        return
      }
      if (data && data.ok) {
        item.state = 'done'
        item.oldPassword = ''
        item.msg = ''
        clusterPwSync.okCount += 1
        showToast(data.msg || t('密码已修改'), true)
      } else {
        item.oldPassword = ''
        item.msg = (data && data.msg) || t('原密码不正确')
        showToast(item.msg, false)
      }
    } catch (e) {
      showToast(formatFetchError(e), false)
    } finally {
      item.busy = false
    }
  }

  function skipMemberPassword(item) {
    if (!item || item.busy) return
    item.state = 'skipped'
    item.oldPassword = ''
  }

  async function toggleCustomServer() {
    const next = !state.custom_server_enabled
    if (!next) {
      // 1.44: always ask; with a custom config in use, turning off also restores the default template
      // (1.47: the two modes are separate: the default mode comes back as it was before custom mode)
      openConfirmDialog({
        title: t('关闭自定义服务端'),
        message: state.custom_config_mode
          ? t('关闭后会切换回默认模式并立即生效，默认模式恢复成开启自定义服务端之前的样子，自定义模式里的改动不会带过去；自定义配置单独保存，重新开启后可以重新载入。')
          : t('关闭后「自定义服务端」页面会隐藏，服务端继续使用默认服务端模板，节点不变。'),
        confirmText: state.custom_config_mode ? t('关闭并切回默认模式') : t('关闭'),
        tone: 'amber',
        onConfirm: () => applyCustomServer(false),
      })
      return
    }
    await applyCustomServer(next)
  }

  async function applyCustomServer(next) {
    const res = await postAction(
      '/action/settings',
      { custom_server_enabled: next ? '1' : '0' },
      '/action/settings'
    )
    if (res && res.ok && !next && activeTab.value === 'advanced') selectTab('inbounds')
    if (res && res.ok && next && activeTab.value === 'routing') selectTab('inbounds')
  }

  async function toggleAutoUpdate() {
    const next = !state.auto_update
    await postAction(
      '/action/settings',
      { auto_update: next ? '1' : '0' },
      '/action/settings'
    )
  }

  async function toggleTelemetry() {
    const next = !state.telemetry_enabled
    await postAction(
      '/action/settings',
      { telemetry_enabled: next ? '1' : '0' },
      'telemetry-toggle'
    )
  }

  function setUpdateChannel(channel) {
    const next = channel === 'test' ? 'test' : 'stable'
    if (next === 'test' && state.update_channel !== 'test') {
      openConfirmDialog({
        title: t('切换到测试通道'),
        message: t('测试版可能不稳定，可能出现功能异常或兼容性问题。切换后将立即更新到测试通道最新版本，确定切换？'),
        confirmText: t('确认切换'),
        tone: 'amber',
        onConfirm: () => applyUpdateChannel(next),
      })
      return
    }
    if (next === 'stable' && state.update_channel !== 'stable') {
      openConfirmDialog({
        title: t('切换到正式通道'),
        message: t('切换到正式通道并立即更新到正式版最新版本，确定切换？'),
        confirmText: t('确认切换'),
        tone: 'amber',
        onConfirm: () => applyUpdateChannel(next),
      })
      return
    }
    return applyUpdateChannel(next)
  }

  async function applyUpdateChannel(next) {
    const prev = state.update_channel
    // Always POST so legacy Beat installs migrate env to ClashGate/ClashGate@branch even if UI already shows test.
    const res = await postAction(
      '/action/settings',
      { update_channel: next },
      '/action/settings'
    )
    if (res && res.ok) {
      state.update_channel = next
      state.update_channel_label = next === 'test' ? t('测试') : t('正式')
      // Every real channel switch pulls that channel's latest build right away.
      if (prev !== next) {
        showToast(t('已切换通道，正在更新到该通道最新版本……'), true)
        await postAction('/action/upgrade-self', {}, '/action/upgrade-self')
      }
    }
  }

  const restoreInputEl = ref(null)

  async function downloadBackup() {
    if (busyKey.value) return
    busyKey.value = 'backup-export'
    try {
      const resp = await fetch('/api/backup', { credentials: 'same-origin' })
      if (resp.status === 401) {
        window.location.href = '/login'
        return
      }
      if (!resp.ok) {
        let msg = t('导出备份失败')
        try {
          const d = await resp.json()
          if (d && d.msg) msg = d.msg
        } catch {}
        showToast(msg, false)
        return
      }
      const disp = resp.headers.get('Content-Disposition') || ''
      const m = /filename="([^"]+)"/.exec(disp)
      const name = m ? m[1] : 'clashgate-backup.tar.gz'
      const blob = await resp.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      showToast(t('备份已开始下载'), true)
    } catch {
      showToast(t('导出备份失败，请检查网络连接'), false)
    } finally {
      busyKey.value = ''
    }
  }

  function triggerRestoreBackup() {
    if (busyKey.value || !restoreInputEl.value) return
    restoreInputEl.value.value = ''
    restoreInputEl.value.click()
  }

  function _bytesToBase64(bytes) {
    const chunks = []
    const step = 0x8000
    for (let i = 0; i < bytes.length; i += step) {
      chunks.push(String.fromCharCode(...bytes.subarray(i, i + step)))
    }
    return btoa(chunks.join(''))
  }

  async function onRestoreFileChange(ev) {
    const file = ev && ev.target && ev.target.files && ev.target.files[0]
    if (!file) return
    if (file.size > 10 * 1024 * 1024) {
      showToast(t('备份文件过大（超过 10MB 限制）'), false)
      return
    }
    let b64 = ''
    try {
      const buf = new Uint8Array(await file.arrayBuffer())
      b64 = _bytesToBase64(buf)
    } catch {
      showToast(t('无法读取备份文件'), false)
      return
    }
    openConfirmDialog({
      title: t('恢复配置备份'),
      message: t('确定从「{name}」恢复配置？当前节点、分流与集群将被替换（保留现有证书），验证失败会自动回滚。', { name: file.name }),
      confirmText: t('确认恢复'),
      tone: 'amber',
      onConfirm: async () => {
        await postAction('/api/backup/restore', { data: b64 }, 'backup-restore')
      },
    })
  }

  async function toggleMcp() {
    const next = !state.mcp_enabled
    if (next) {
      openConfirmDialog({
        title: t('开启 MCP 接口'),
        message: t('开启后，持有 Token 的 AI 客户端可完整管理节点、分流、配置与备份。确定开启？'),
        confirmText: t('确认开启'),
        tone: 'amber',
        onConfirm: async () => {
          await postAction('/action/settings', { mcp_enabled: '1' }, 'mcp-toggle')
        },
      })
      return
    }
    await postAction('/action/settings', { mcp_enabled: '0' }, 'mcp-toggle')
  }

  function resetMcpToken() {
    openConfirmDialog({
      title: t('重置 MCP Token'),
      message: t('重置后旧 Token 立即失效，需要更新 AI 客户端配置。确定重置？'),
      confirmText: t('确认重置'),
      tone: 'amber',
      onConfirm: async () => {
        await postAction('/action/mcp-reset-token', {}, 'mcp-reset')
      },
    })
  }

  function mcpConfigJson() {
    return JSON.stringify({
      mcpServers: {
        clashgate: {
          type: 'http',
          url: state.mcp_url || `${window.location.origin}/mcp`,
          headers: {
            Authorization: `Bearer ${state.mcp_token}`,
          },
        },
      },
    }, null, 2)
  }

  return {
    showPasswordModal,
    passwordStep,
    clusterPwSync,
    showMcpModal,
    openMcpModal,
    closeMcpModal,
    passwordForm,
    restoreInputEl,
    openPasswordModal,
    closePasswordModal,
    closeClusterPwSync,
    executeChangePassword,
    submitChangePassword,
    retryMemberPassword,
    skipMemberPassword,
    toggleCustomServer,
    applyCustomServer,
    toggleAutoUpdate,
    toggleTelemetry,
    setUpdateChannel,
    applyUpdateChannel,
    downloadBackup,
    triggerRestoreBackup,
    onRestoreFileChange,
    toggleMcp,
    resetMcpToken,
    mcpConfigJson,
  }
}
