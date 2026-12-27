// Panel state and actions for the HTTPS certificate page.
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, reactive, computed } from 'vue'
import { t } from '../i18n.js'
import { getJson, postForm } from './api.js'

export function useCerts(p) {
  const { applyServerState, busyKey, guardBusy, maskAllSensitive, openConfirmDialog, postAction, showToast, state } = p

  // HTTPS Certificate management state
  const certModeForm = reactive({
    mode: state.cert_mode === 'dns' || state.cert_mode === 'manual' ? state.cert_mode : 'port',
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
  const certWarnDays = computed(() => (certIsIp.value ? 2 : 14))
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
  const certIsTemp = computed(() => /clashgate temporary/i.test(certIssuerDisplay.value))
  // Shown on the home page only when the certificate needs attention (domain renewal runs 30 days ahead,
  // so < 14 days means it is failing; short-lived ~6-day IP certs renew via ARI around day 4, so < 2 days).
  const certAlert = computed(() => {
    if (state.mode === 'no-cert') return ''
    if (state.certs_present === false) return t('没有找到证书，客户端无法更新订阅')
    if (certIsTemp.value) return t('证书还没有签发成功，当前是临时证书，客户端可能无法更新订阅')
    const d = certDaysValue.value
    if (d === null || !Number.isFinite(d)) return ''
    if (d < 0) return t('证书已过期，客户端无法更新订阅')
    if (d < certWarnDays.value) {
      return certModeValue.value === 'manual'
        ? t('证书 {n} 天后过期，请更换手动证书', { n: d })
        : t('证书 {n} 天后过期，自动续期可能没有成功', { n: d })
    }
    return ''
  })
  const certBaselineMode = computed(() => (certModeValue.value === 'dns' && !certIsIp.value ? 'dns' : 'port'))
  const certModeDirty = computed(() => {
    // Manual: always clickable, so replaced files can be re-checked and loaded.
    if (certModeForm.mode === 'manual') return true
    if (certModeValue.value === 'manual') return certModeForm.mode === 'dns' || certModeForm.mode === 'port'
    if (certModeForm.mode !== certBaselineMode.value) return true
    if (certModeForm.mode === 'dns' && (certModeForm.cf_token || '') !== (state.cf_token || '')) return true
    return false
  })
  // 1.47: already DNS mode and only the token changed: "Update Cloudflare API Token" saves the token
  // without asking Let's Encrypt for a new certificate (the next renewal uses it).
  const certTokenOnly = computed(
    () =>
      !certIsIp.value &&
      certModeValue.value === 'dns' &&
      certModeForm.mode === 'dns' &&
      (certModeForm.cf_token || '') !== (state.cf_token || '')
  )
  const certRegenDisabled = computed(
    () =>
      !certModeDirty.value ||
      certRegenLock.value ||
      busyKey.value === '/action/cert-mode' ||
      busyKey.value === '/action/cert-token'
  )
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

  async function pollCertTask(expected) {
    const deadline = Date.now() + 300000
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 1500))
      let d = null
      try {
        const { data, unauthorized } = await getJson('/api/cert-task-status', { signal: AbortSignal.timeout(10000) })
        if (unauthorized) return
        if (!data) continue
        d = data
      } catch {
        continue
      }
      if (!expected && d.running) expected = d.id
      if (!expected || d.id !== expected) break
      if (d.running) {
        certTaskElapsed.value = Number(d.elapsed || 0)
        continue
      }
      if (d.state) applyServerState(d.state)
      if (d.done && !d.ok) {
        openConfirmDialog({ title: t('操作失败'), message: d.msg || d.state?.cert_failure?.reason,
          notice: true, tone: 'rose', confirmText: t('关闭') })
      } else if (d.done) showToast(d.msg || (d.ok ? t('操作成功') : t('操作失败')), !!d.ok, d.detail)
      else showToast(t('没能拿到证书任务的结果，请刷新页面查看证书状态'), false)
      return
    }
    showToast(t('没能拿到证书任务的结果，请刷新页面查看证书状态'), false)
  }

  async function runCertTask(url, params, key) {
    if (guardBusy()) return
    busyKey.value = key
    certRegenLock.value = true
    certTaskElapsed.value = 0
    try {
      let data = null
      try {
        const r = await postForm(url, { ...params, async: '1' }, { csrf: state.csrf, signal: AbortSignal.timeout(15000) })
        if (r.unauthorized) return
        data = r.data
      } catch {
        data = null   // the request may still have started: follow the task status
      }
      if (data && !data.running) {
        if (data.state) applyServerState(data.state)
        showToast(data.msg || (data.ok ? t('操作成功') : t('操作失败')), !!data.ok, data.detail)
        return
      }
      await pollCertTask(data?.id)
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
      const tok = certModeForm.cf_token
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
      maskAllSensitive()
      postAction('/action/cert-token', { cf_token: certModeForm.cf_token }, '/action/cert-token').finally(maskAllSensitive)
      return
    }
    if (certModeForm.mode === 'manual') {
      openConfirmDialog({
        title: certModeValue.value === 'manual' ? t('重新校验证书') : t('切换到手动证书'),
        message: t('将检查 /etc/clashgate/certs/ 里的证书和私钥，通过后启用，内核会重启几秒钟。检查不通过时保持原来的证书不变。'),
        confirmText: t('开始校验'),
        tone: 'amber',
        onConfirm: () => doSubmitCertMode(),
      })
      return
    }
    openConfirmDialog({
      title: t('切换并重新生成证书'),
      message: t("将马上向 Let's Encrypt 重新申请证书。同一域名每周最多签发 5 张，失败几次后可能要等一周，请确认设置无误再继续。申请失败时保持原来的证书和模式不变。"),
      confirmText: t('确认切换'),
      tone: 'amber',
      onConfirm: () => doSubmitCertMode(),
    })
  }

  async function doSubmitCertMode() {
    if (busyKey.value || certRegenLock.value || !certModeDirty.value) return
    maskAllSensitive()
    try {
      await runCertTask(
        '/action/cert-mode',
        {
          cert_mode: certModeForm.mode,
          cf_token: certModeForm.cf_token,
        },
        '/action/cert-mode'
      )
    } finally {
      maskAllSensitive()
    }
  }

  const certSwitchDomain = ref('')
  const certSwitchCmd = computed(() => {
    const d = String(certSwitchDomain.value || '').trim().replace(/^\[|\]$/g, '') || 'example.com'
    return `clashgate cert ${d}`
  })

  return {
    certModeForm,
    certRegenLock,
    certModeValue,
    certIsIp,
    certWarnDays,
    certSwitchDomain,
    certSwitchCmd,
    certModeLabel,
    certDomainDisplay,
    certIssuerDisplay,
    certExpiresDisplay,
    certDaysValue,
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
