// Shared panel HTTP helpers. postAction in usePanel.js wraps postForm with UI state.
import { t } from '../i18n.js'

export function timeoutSignal(ms) {
  return typeof globalThis.AbortSignal?.timeout === 'function' ? globalThis.AbortSignal.timeout(ms) : undefined
}

export function formatFetchError(err) {
  const raw = String((err && err.message) || err || '')
  if (/NetworkError|Failed to fetch|Load failed|network/i.test(raw)) {
    return t('网络连接中断或服务正在重启，请稍后刷新页面查看状态')
  }
  return t('请求异常：{raw}', { raw })
}

export async function postForm(url, params, { csrf, signal } = {}) {
  const body = new URLSearchParams({ csrf, ...params }).toString()
  const res = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
      'X-Requested-With': 'fetch',
      Accept: 'application/json',
    },
    body,
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  })
  if (res.status === 401) {
    window.location.href = '/login'
    return { res, data: null, text: '', unauthorized: true }
  }
  const text = await res.text()
  let data = null
  try {
    data = JSON.parse(text)
  } catch {
    // A proxy or expired session can return HTML with HTTP 200. Never report it as a saved change.
    data = null
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    data = { ok: false, msg: t('请求异常：{raw}', { raw: `HTTP ${res.status}` }) }
  } else if (!res.ok || ('ok' in data && data.ok !== true)) {
    data.ok = false
  }
  return { res, data, text }
}

export async function getJson(url, { signal } = {}) {
  const res = await fetch(url, {
    headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' },
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  })
  if (res.status === 401) {
    window.location.href = '/login'
    return { res, data: null, unauthorized: true }
  }
  const parsed = await res.json().catch(() => null)
  return { res, data: res.ok ? parsed : null, error: res.ok ? null : parsed, unauthorized: false }
}
