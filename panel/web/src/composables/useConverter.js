// Panel state and actions for the node converter page.
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, watch } from 'vue'
import { t } from '../i18n.js'
import { formatFetchError, postForm, timeoutSignal } from './api.js'

export function useConverter(p) {
  const { busyKey, showToast, state } = p

  // Readable config converter state
  const converterInput = ref('')
  const converterOutput = ref('')
  const converterError = ref('')

  let revision = 0
  watch(converterInput, () => {
    revision++
    converterOutput.value = ''
    converterError.value = ''
  }, { flush: 'sync' })

  const readers = new WeakMap()
  function loadFileInto(ev, targetRef) {
    const f = ev.target.files && ev.target.files[0]
    if (!f) return
    readers.get(targetRef)?.abort()
    const before = targetRef.value
    const r = new FileReader()
    readers.set(targetRef, r)
    r.onloadend = () => {
      if (readers.get(targetRef) === r) readers.delete(targetRef)
    }
    r.onload = () => {
      if (targetRef.value === before) targetRef.value = r.result || ''
    }
    r.readAsText(f)
    ev.target.value = ''
  }

  function fillCurrentInboundsToConverter() {
    if (busyKey.value) return
    if (!state.all_proxies_yaml) {
      showToast(t('当前暂无入站节点可载入'), false)
      return
    }
    converterInput.value = state.all_proxies_yaml
    convertConfigFormat('readable')
  }

  async function convertConfigFormat(mode = 'readable') {
    if (busyKey.value) return
    const submitted = revision
    converterError.value = ''
    converterOutput.value = ''
    const raw = converterInput.value || ''
    if (!raw.trim()) {
      converterError.value = t('请先粘贴需要转换的节点配置（支持单行 JSON / Flow 或多行 YAML）')
      return
    }
    busyKey.value = `convert-${mode}`
    try {
      const { res, data, unauthorized } = await postForm('/api/convert-readable', { raw }, { csrf: state.csrf, signal: timeoutSignal(30000) })
      if (unauthorized || submitted !== revision) return
      if (!res.ok || !data || !data.ok) {
        converterError.value = (data && data.msg) || t('配置解析失败，请检查格式是否正确')
        return
      }
      converterOutput.value = mode === 'single' ? data.single : data.readable
      showToast(t('已成功转换 {count} 个节点为{kind}', { count: data.count, kind: mode === 'single' ? t('单行配置') : t('多行易读 YAML') }), true)
    } catch (e) {
      if (submitted === revision) converterError.value = formatFetchError(e)
    } finally {
      busyKey.value = ''
    }
  }

  return {
    converterInput,
    converterOutput,
    converterError,
    loadFileInto,
    fillCurrentInboundsToConverter,
    convertConfigFormat,
  }
}
