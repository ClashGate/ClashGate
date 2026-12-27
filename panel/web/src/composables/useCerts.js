// Panel state and actions for the HTTPS certificate page.
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, reactive, computed, watch } from 'vue'
import { t } from '../i18n.js'
import { getJson, postForm } from './api.js'

export function useCerts(p) {
  const { applyServerState, busyKey, guardBusy, maskAllSensitive, openConfirmDialog, postAction, showToast, state } = p

  // HTTPS Certificate management state
  const certModeForm = reactive({
    mode: state.cert_mode === 'dns' || state.cert_mode === 'manual' ? state.cert_mode : (/^[0-9.]+$/.test(state.domain) || state.domain?.includes(':')) ? 'ip' : 'port',
    cf_token: state.cf_token || '',
  })
  const certRegenLock = ref(false)

  const IPV4_RE = /^(\d{1,3}\.){3}\d{1,3}$/
  function isIpHost(raw) {
    const h = String(raw || '').trim().replace(/^\*\./, '').replace(/^\[|\]$/g, '')
    if (!h) return false
    if (IPV4_RE.test(h)) return h.split('.').every((o) => Number(o) <= 255)
    return h.includes(':') && /^[0-9a-fA-F:]+$/.test(h) && !h.includes(':::')
  }

  const certModeValue = computed(() => state.cert_mode || (state.status && state.status.cert_mode) || 'port')
  const certIsIp = computed(() => isIpHost(state.domain || (state.status && state.status.domain) || ''))
  const certWarnDays = computed(() => (certIsIp.value ? 1 : 14))
  const certModeLabel = computed(() => {
    if (state.mode === 'no-cert' && !state.certs_present && !state.domain) {
      return t('无证书模式')
    }
    const m = certModeValue.value
    if (m === 'dns') return t('Cloudflare DNS')
    if (m === 'manual') return t('手动证书')
    if (certIsIp.value) return t('IP 证书（端口模式）')
    return t('端口模式')
  })
  const certDomainDisplay = computed(() => state.domain || (state.status && state.status.domain) || '—')
  const certIssuerDisplay = computed(() => (state.status && state.status.cert_issuer) || state.cert_issuer || '—')
  const certExpiresDisplay = computed(() => (state.status && state.status.cert_expires) || state.cert_expires || '—')
  const certDaysValue = computed(() => {
    const d = state.status && state.status.cert_days !== undefined ? state.status.cert_days : state.cert_days
    return d === null || d === undefined || d === '' ? null : Number(d)
  })
  const certHoursValue = computed(() => {
    const h = state.status && state.status.cert_hours !== undefined ? state.status.cert_hours : state.cert_hours
    return h === null || h === undefined || h === '' ? null : Number(h)
  })
  const certIsTemp = computed(() => /clashgate temporary/i.test(certIssuerDisplay.value))
  // Shown on the home page only when the certificate needs attention (domain renewal runs 30 days ahead,
  // so < 14 days means it is failing; short-lived ~6-day IP certs renew via ARI around day 4, so < 1 day).
  const certAlert = computed(() => {
    if (state.mode === 'no-cert') return ''
    if (state.certs_present === false) return t('没有找到证书，客户端无法更新订阅')
    if (certIsTemp.value) return t('证书还没有签发成功，当前是临时证书，客户端可能无法更新订阅')
    const d = certDaysValue.value
    if (d === null || !Number.isFinite(d)) return ''
    if (d < 0) return t('证书已过期，客户端无法更新订阅')
    if (d < certWarnDays.value) {
      const h = certHoursValue.value
      if (d === 0 && h !== null && Number.isFinite(h) && h > 0) {
        return certModeValue.value === 'manual'
          ? t('证书仅剩 {n} 小时过期，请更换手动证书', { n: h })
          : t('证书仅剩 {n} 小时过期，自动续期可能没有成功', { n: h })
      }
      return certModeValue.value === 'manual'
        ? t('证书 {n} 天后过期，请更换手动证书', { n: d })
        : t('证书 {n} 天后过期，自动续期可能没有成功', { n: d })
    }
    return ''
  })
  const manual = reactive({
    source: 'external', cert: state.manual_source?.cert || '', key: state.manual_source?.key || '',
    chainFile: null, keyFile: null, preview: null, reading: false, host: '', revision: 0, uploadId: 0,
  })
  const normHost = (v) => String(v || '').trim().toLowerCase().replace(/^\[|\]$/g, '')
  const target = ref(isIpHost(state.domain) ? '' : (state.domain || ''))
  const selectedHost = computed(() => certModeForm.mode === 'manual' ? manual.host.trim().toLowerCase()
    : certModeForm.mode === 'ip' ? state.server_ip : target.value.trim().toLowerCase())
  const changed = computed(() => normHost(selectedHost.value) !== normHost(state.domain))
  function formatPanelURL(value) {
    const host = normHost(String(value || '').replace(/^\*\./, ''))
    const port = Number(state.panel_port)
    const hostPart = host.includes(':') ? '[' + host + ']' : host
    return 'https://' + hostPart + (port === 443 ? '' : ':' + state.panel_port)
  }
  const panelURL = computed(() => formatPanelURL(selectedHost.value))
  watch(() => [manual.source, manual.cert, manual.key, manual.chainFile, manual.keyFile, certModeForm.mode], () => {
    manual.revision++
    manual.preview = null
    manual.host = ''
  }, { flush: 'sync' })
  watch(() => certModeForm.mode, (mode, prev) => {
    if ((mode === 'port' || mode === 'dns') && prev !== 'port' && prev !== 'dns') {
      if (!target.value.trim() && !isIpHost(state.domain)) target.value = state.domain || ''
    } else if (mode !== 'port' && mode !== 'dns') {
      target.value = isIpHost(state.domain) ? '' : (state.domain || '')
    }
    if (mode !== 'manual') manual.chainFile = manual.keyFile = null
  })
  watch(() => manual.source, () => { manual.chainFile = manual.keyFile = null })
  async function manualPayload() {
    if (manual.source === 'external') return { source: manual.source, cert_file: manual.cert.trim(), key_file: manual.key.trim() }
    if (!manual.chainFile || !manual.keyFile || Math.max(manual.chainFile.size, manual.keyFile.size) > 1048576)
      throw Error(t('请选择证书链和私钥，每个文件不超过 1 MB。'))
    const [chain, key] = await Promise.all([manual.chainFile.text(), manual.keyFile.text()])
    return { source: 'upload', chain, key }
  }
  async function inspectManual() {
    if (manual.reading) return
    const rev = manual.revision
    manual.reading = true
    try {
      const { data, unauthorized } = await postForm('/action/cert-select', {
        cert_mode: 'manual', preview: '1', ...await manualPayload(),
      }, { csrf: state.csrf, signal: AbortSignal.timeout(15000) })
      if (unauthorized || rev !== manual.revision) return
      if (!data?.ok) return showToast(data?.msg || t('操作失败'), false)
      manual.preview = data
      manual.host = data.host
    } catch (e) { showToast(e.message, false) }
    finally { manual.reading = false }
  }
  const certBaselineMode = computed(() => certModeValue.value === 'port' && certIsIp.value ? 'ip' : certModeValue.value)
  const certTokenOnly = computed(() => !changed.value && certModeForm.mode === 'dns' && certModeValue.value === 'dns' && certModeForm.cf_token.trim() !== String(state.cf_token || '').trim())
  const certModeDirty = computed(() => certModeForm.mode === 'manual' || changed.value || certModeForm.mode !== certBaselineMode.value || certTokenOnly.value)
  const certRegenDisabled = computed(() => !!busyKey.value || certRegenLock.value || manual.reading || !certModeDirty.value ||
    (certModeForm.mode === 'manual' && !manual.preview
      ? manual.source === 'external' ? !manual.cert.trim() || !manual.key.trim() : !manual.chainFile || !manual.keyFile
      : !selectedHost.value))
  // 1.47: why the last automatic request failed (certctl.sh keeps it until a request succeeds).
  const certFailureTime = computed(() => {
    const at = state.cert_failure && Number(state.cert_failure.at)
    if (!at) return ''
    try {
      return new Date(at * 1000).toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
    } catch {
      return ''
    }
  })

  // Certificate jobs run in the background on the server (up to ~3 minutes): start, then poll.
  const certTaskElapsed = ref(0)

  async function pollCertTask(expected, nextURL = '') {
    const deadline = Date.now() + 300000
    let misses = 0
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 1500))
      let d = null
      try {
        const { data, unauthorized } = await getJson('/api/cert-task-status', { signal: AbortSignal.timeout(10000) })
        if (unauthorized) return false
        if (!data) continue
        d = data
        misses = 0
      } catch {
        if (nextURL && ++misses >= 4) {
          certRegenLock.value = false
          busyKey.value = ''
          openConfirmDialog({
            title: t('连接已中断'),
            message: t('请尝试打开新面板地址 {url}，若无法访问请检查原地址。', { url: nextURL }),
            confirmText: t('打开新面板'),
            cancelText: t('关闭'),
            notice: false,
            onConfirm: () => location.assign(nextURL),
          })
          return false
        }
        continue
      }
      if (!expected && d.running) expected = d.id
      if (!expected || d.id !== expected) break
      if (d.running) {
        certTaskElapsed.value = Number(d.elapsed || 0)
        continue
      }
      if (d.state) applyServerState(d.state)
      certRegenLock.value = false
      busyKey.value = ''
      if (d.done && !d.ok) {
        const message = [d.msg || d.state?.cert_failure?.reason, d.detail].filter(Boolean).join('\n\n')
        openConfirmDialog({ title: t('操作失败'), message,
          notice: true, tone: 'rose', confirmText: t('关闭') })
        return false
      } else if (d.done && nextURL) {
        openConfirmDialog({ title: t('证书已更新'), message: nextURL, confirmText: t('打开新面板'), onConfirm: () => location.assign(nextURL) })
        return true
      } else if (d.done) {
        showToast(d.msg || (d.ok ? t('操作成功') : t('操作失败')), !!d.ok, d.detail)
        return !!d.ok
      } else {
        showToast(t('没能拿到证书任务的结果，请刷新页面查看证书状态'), false)
        return false
      }
    }
    showToast(t('没能拿到证书任务的结果，请刷新页面查看证书状态'), false)
    return false
  }

  async function runCertTask(url, params, key, nextURL = '') {
    if (guardBusy()) return false
    busyKey.value = key
    certRegenLock.value = true
    certTaskElapsed.value = 0
    try {
      let data = null
      try {
        const r = await postForm(url, { ...params, async: '1' }, { csrf: state.csrf, signal: AbortSignal.timeout(15000) })
        if (r.unauthorized) return false
        data = r.data
      } catch {
        data = null   // the request may still have started: follow the task status
      }
      if (data && !data.running) {
        if (data.state) applyServerState(data.state)
        certRegenLock.value = false
        busyKey.value = ''
        showToast(data.msg || (data.ok ? t('操作成功') : t('操作失败')), !!data.ok, data.detail)
        return !!data.ok
      }
      return await pollCertTask(data?.id, nextURL)
    } finally {
      busyKey.value = ''
      certRegenLock.value = false
      certTaskElapsed.value = 0
    }
  }

  // After a page reload while a certificate job is still running, keep showing it.
  async function resumeCertTaskIfRunning() {
    try {
      const res = await fetch('/api/cert-task-status', {
        headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' },
        credentials: 'same-origin',
        cache: 'no-store',
      })
      if (!res.ok) return
      const d = await res.json()
      if (!d || !d.running || busyKey.value) return
      busyKey.value = '/action/cert'
      certRegenLock.value = true
      certTaskElapsed.value = Number(d.elapsed || 0)
      try {
        await pollCertTask(d.id)
      } finally {
        busyKey.value = ''
        certRegenLock.value = false
        certTaskElapsed.value = 0
      }
    } catch {}
  }

  function confirmCertRenew() {
    if (busyKey.value || certRegenLock.value) return
    openConfirmDialog({
      title: t('立即申请 / 续期'),
      message: t("将马上向 Let's Encrypt 申请证书（证书还有效且不急着续期时会直接跳过）。同一域名每周最多签发 5 张，请不要反复点击。"),
      confirmText: t('立即申请'),
      tone: 'amber',
      onConfirm: () => runCertTask('/action/cert', {}, '/action/cert'),
    })
  }

  function submitCertMode() {
    if (busyKey.value || certRegenLock.value || !certModeDirty.value) return
    if (certModeForm.mode === 'dns') {
      const tok = certModeForm.cf_token.trim() || String(state.cf_token || '').trim()
      if (!tok) {
        showToast(t('请输入 Cloudflare API Token'), false)
        return
      }
      if (/[\s"'`$\\]/.test(tok)) {
        showToast(t('API Token 不能包含空格或引号'), false)
        return
      }
    }
    if (certTokenOnly.value) {
      const tok = certModeForm.cf_token.trim()
      maskAllSensitive()
      certRegenLock.value = true
      postAction('/action/cert-token', { cf_token: tok }, '/action/cert-token').finally(() => {
        certRegenLock.value = false
        maskAllSensitive()
      })
      return
    }
    const isManual = certModeForm.mode === 'manual'
    if (isManual && !manual.preview) return inspectManual()
    if (!selectedHost.value) return
    const host = selectedHost.value
    const mode = certModeForm.mode
    const url = panelURL.value
    const revision = manual.revision
    const moving = changed.value
    const tok = certModeForm.cf_token.trim() || String(state.cf_token || '').trim()
    openConfirmDialog({
      title: t('确认更换证书'),
      message: t('面板地址为 {url}。节点和订阅令牌保持不变。', { url }) +
        (moving ? ' ' + t('换址后请在客户端更新订阅地址。') : ''),
      confirmText: t('确认切换'), tone: 'amber',
      onConfirm: async () => {
        if (busyKey.value || manual.revision !== revision || host !== selectedHost.value) return
        maskAllSensitive()
        try {
          const params = { cert_mode: mode, host }
          if (isManual) Object.assign(params, { fingerprint: manual.preview.fingerprint }, await manualPayload())
          if (mode === 'dns') params.cf_token = tok
          if (manual.revision !== revision) return
          const ok = await runCertTask('/action/cert-select', params, isManual ? 'cert-manual' : '/action/cert-mode', moving ? url : '')
          if (isManual && ok) {
            manual.preview = null
            manual.host = ''
            manual.chainFile = manual.keyFile = null
            manual.uploadId++
            manual.revision++
          }
        } catch (e) { showToast(e.message, false) }
        finally { maskAllSensitive() }
      },
    })
  }

  return {
    isIpHost,
    certModeForm,
    certRegenLock,
    certModeValue,
    certIsIp,
    certWarnDays,
    manual, target, panelURL, selectedHost, formatPanelURL,
    certModeLabel,
    certDomainDisplay,
    certIssuerDisplay,
    certExpiresDisplay,
    certDaysValue,
    certHoursValue,
    certIsTemp,
    certAlert,
    certBaselineMode,
    certModeDirty,
    certRegenDisabled,
    certTokenOnly,
    certFailureTime,
    certTaskElapsed,
    resumeCertTaskIfRunning,
    confirmCertRenew,
    submitCertMode,
  }
}
