import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'
import 'vue'
import { nextTick, ref } from 'vue'
import { readFile } from 'node:fs/promises'
import { parse, compileScript } from '@vue/compiler-sfc'
import { vCgRadioGroup } from '../src/radio-group.js'
import { vCgDialog } from '../src/dialog.js'

globalThis.window = { localStorage: { getItem: () => 'en', setItem() {} }, location: {} }
globalThis.document = { cookie: '', documentElement: {}, body: { style: { overflow: 'auto' } } }
const server = await createServer({
  cacheDir: 'node_modules/.vite-tests',
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true },
  appType: 'custom',
})
after(() => server.close())
const { postForm } = await server.ssrLoadModule('/src/composables/api.js')

test('file import handlers keep the actual Vue ref for both editors', async () => {
  for (const [page, field, handler] of [
    ['AdvancedPage', 'customConfigText', 'loadCustomFile'],
    ['OutboundsPage', 'proxiesRaw', 'loadProxyFile'],
  ]) {
    const source = await readFile(new URL(`../src/pages/${page}.vue`, import.meta.url), 'utf8')
    const { descriptor } = parse(source)
    const script = compileScript(descriptor, { id: page }).content
    const value = ref('')
    const panel = { [field]: value, loadFileInto: (event, target) => { target.value = event.text } }
    const component = new Function('usePanel', 't', 'CgSpinner', 'CgIcon', 'YamlFormat',
      script.replace(/^import .*$/gm, '').replace('export default', 'return'))(() => panel, (key) => key, {}, {}, {})
    const bindings = component.setup({}, { expose() {} })
    bindings[handler]({ text: 'proxies: []' })
    assert.equal(value.value, 'proxies: []', page)
  }
})

test('POST rejects HTML, empty, null and primitive responses instead of reporting success', async () => {
  for (const body of ['{"ok":"false"}', '<html>Sign in</html>', '', 'null', 'true', '[]', '"ok"']) {
    globalThis.fetch = async () => new Response(body)
    assert.equal((await postForm('/save', {})).data.ok, false, body)
  }
})

test('POST respects HTTP failure even when JSON claims success, and preserves server details', async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ ok: true, msg: 'Cannot save', detail: 'disk full' }), { status: 500 })
  const { data } = await postForm('/save', {})
  assert.equal(data.ok, false)
  assert.equal(data.detail, 'disk full')
})

test('POST preserves valid success and redirects an expired session', async () => {
  globalThis.fetch = async () => new Response('{"ok":true,"state":{"saved":1}}')
  assert.deepEqual((await postForm('/save', {})).data, { ok: true, state: { saved: 1 } })
  globalThis.fetch = async () => new Response('', { status: 401 })
  assert.equal((await postForm('/save', {})).unauthorized, true)
  assert.equal(window.location.href, '/login')
})

test('radio groups wrap, skip disabled options, follow RTL and clean up listeners', () => {
  let selected = 0
  let focused = -1
  const options = [0, 1, 2].map((index) => ({
    disabled: index === 1,
    getAttribute: () => String(selected === index),
    focus: () => { focused = index },
    click: () => { selected = index },
  }))
  let handler
  const el = {
    querySelectorAll: () => options,
    addEventListener: (_, fn) => { handler = fn },
    removeEventListener: (_, fn) => { assert.equal(fn, handler); handler = null },
  }
  globalThis.getComputedStyle = () => ({ direction: 'ltr' })
  vCgRadioGroup.mounted(el)
  assert.deepEqual(options.map((item) => item.tabIndex), [0, -1, -1])
  const press = (key) => handler({ key, target: options[selected], preventDefault() {} })
  press('ArrowRight')
  assert.equal(selected, 2)
  assert.equal(focused, 2)
  press('ArrowRight')
  assert.equal(selected, 0)
  globalThis.getComputedStyle = () => ({ direction: 'rtl' })
  press('ArrowRight')
  assert.equal(selected, 2)
  press('Home')
  assert.equal(selected, 0)
  press('End')
  vCgRadioGroup.updated(el)
  assert.deepEqual(options.map((item) => item.tabIndex), [-1, -1, 0])
  vCgRadioGroup.unmounted(el)
  assert.equal(handler, null)
})

test('stacked dialogs trap Tab only in the top dialog and restore page scrolling', () => {
  const handlers = new Set()
  document.addEventListener = (_, fn) => handlers.add(fn)
  document.removeEventListener = (_, fn) => handlers.delete(fn)
  document.contains = () => false
  const dialog = () => ({
    querySelector: () => null, querySelectorAll: () => [], focus() {}, contains: () => false,
  })
  const first = dialog()
  const second = dialog()
  vCgDialog.mounted(first)
  vCgDialog.mounted(second)
  assert.equal(document.body.style.overflow, 'hidden')
  let prevented = 0
  for (const handler of handlers) handler({ key: 'Tab', preventDefault: () => prevented++ })
  assert.equal(prevented, 1)
  vCgDialog.unmounted(second)
  assert.equal(document.body.style.overflow, 'hidden')
  vCgDialog.unmounted(first)
  assert.equal(document.body.style.overflow, 'auto')
  assert.equal(handlers.size, 0)
})

test('blank node names reach the server and typed names survive protocol changes', async () => {
  const { useInbounds } = await server.ssrLoadModule('/src/composables/useInbounds.js')
  const names = []
  const { inboundForm, submitAddInbound } = useInbounds({
    activeTab: ref('nodes'), state: {}, guardBusy: () => false,
    postAction: async (_, payload) => { names.push(payload.name); return { ok: true } },
  })
  assert.equal(inboundForm.name, '')
  inboundForm.kind = 'hysteria2'
  await nextTick()
  await submitAddInbound()
  inboundForm.name = 'Hysteria2'
  inboundForm.kind = 'tuic'
  await nextTick()
  await submitAddInbound()
  assert.deepEqual(names, ['', 'Hysteria2'])
  assert.equal(inboundForm.name, '')
})

test('only unchanged add-node retries reuse the request ID and a late save preserves edits', async () => {
  const { useInbounds } = await server.ssrLoadModule('/src/composables/useInbounds.js')
  const ids = []
  let finish
  const { inboundForm, submitAddInbound, openAddInboundModal, showAddInboundModal } = useInbounds({
    activeTab: ref('nodes'), state: {}, guardBusy: () => false,
    postAction: (_, payload) => {
      ids.push(payload.req_id)
      if (ids.length === 4) return new Promise(resolve => { finish = resolve })
      return null
    },
  })
  openAddInboundModal()
  await submitAddInbound()
  await submitAddInbound()
  assert.equal(ids[0], ids[1])
  inboundForm.sni = 'example.org'
  await submitAddInbound()
  assert.notEqual(ids[1], ids[2])
  inboundForm.kind = 'http'
  await nextTick()
  const saving = submitAddInbound()
  inboundForm.http_tls = '1'
  inboundForm.name = 'new-draft'
  finish({ ok: true })
  await saving
  assert.equal(inboundForm.name, 'new-draft')
  assert.equal(showAddInboundModal.value, true)
  await submitAddInbound()
  assert.notEqual(ids[3], ids[4])
})

test('clearing the converter discards late output even if the same text is pasted again', async () => {
  const { useConverter } = await server.ssrLoadModule('/src/composables/useConverter.js')
  let respond
  globalThis.fetch = () => new Promise(resolve => { respond = resolve })
  const busyKey = ref('')
  const form = useConverter({ busyKey, state: {}, showToast: assert.fail })
  form.converterInput.value = 'proxies: []'
  const request = form.convertConfigFormat()
  form.converterInput.value = ''
  form.converterInput.value = 'proxies: []'
  respond(new Response('{"ok":true,"readable":"stale"}'))
  await request
  assert.equal(form.converterOutput.value, '')
  assert.equal(form.converterError.value, '')
  assert.equal(busyKey.value, '')
})

test('selecting a second file or typing during import preserves the latest input', async () => {
  const { useConverter } = await server.ssrLoadModule('/src/composables/useConverter.js')
  const { loadFileInto } = useConverter({})
  const reads = []
  globalThis.FileReader = class {
    readAsText(file) { reads.push(this); this.result = file }
    abort() { this.aborted = true; this.onloadend() }
  }
  try {
    const field = ref('original')
    const load = file => loadFileInto({ target: { files: [file] } }, field)
    load('first')
    load('second')
    assert.equal(reads[0].aborted, true)
    field.value = 'typed'
    reads[1].onload()
    assert.equal(field.value, 'typed')
  } finally {
    delete globalThis.FileReader
  }
})

test('cluster join omits the URL, retains failures, and clears the form only on confirmed success', async (ctx) => {
  const { useCluster } = await server.ssrLoadModule('/src/composables/useCluster.js')
  let dialog
  const busyKey = ref('')
  const cluster = useCluster({
    activeTab: ref('cluster'), state: { csrf: 'x', cluster: { members: [], node_name: 'A' } },
    busyKey, applyServerState() {}, showToast() {}, openConfirmDialog(d) { dialog = d },
  })
  const url = 'https://example.test:8443'
  cluster.clusterForm.url = url
  const replies = []
  const requests = []
  ctx.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push([path, new URLSearchParams(options.body)])
    const reply = replies.shift()
    if (!reply) throw new Error('network')
    return Response.json(reply)
  })
  async function join(...responses) {
    replies.push(...responses)
    cluster.clusterForm.password = 'secret'
    await cluster.submitAddCluster()
    assert.ok(dialog.message)
    assert.doesNotMatch(JSON.stringify(dialog), /example\.test|secret/)
    await dialog.onConfirm()
    assert.equal(busyKey.value, '')
    assert.equal(cluster.clusterTask.show, false)
    assert.equal(cluster.clusterForm.password, '')
    assert.equal(cluster.clusterTouched.password, false)
  }
  await join({ ok: false, msg: 'Busy' })
  assert.equal(cluster.clusterAddError.value, 'Busy')
  assert.equal(requests[0][1].get('url'), url)
  const running = { ok: true, running: true, id: 5 }
  const done = { ok: true, running: false, id: 5, kind: 'add', done: true }
  await join(running, { ...done, ok: false, msg: 'Wrong password' })
  assert.equal(cluster.clusterAddError.value, 'Wrong password')
  assert.equal(cluster.clusterForm.url, url)
  await join(null)
  const unknown = cluster.clusterAddError.value
  assert.ok(unknown)
  await join(running, { ...done, id: 6, kind: 'deploy', detail: 'private' })
  assert.equal(cluster.clusterAddError.value, unknown)
  await join(running, null, null, null)
  assert.equal(cluster.clusterAddError.value, unknown)
  assert.equal(cluster.clusterForm.url, url)
  await join(running, null, done)
  assert.equal(cluster.clusterForm.url, '')
  assert.equal(cluster.clusterAddError.value, '')
})

test('a restarted panel waits for the updater exit code and preserves core warnings', async (ctx) => {
  const { useUpdates } = await server.ssrLoadModule('/src/composables/useUpdates.js')
  const original = { fetch: globalThis.fetch, setTimeout: globalThis.setTimeout, reload: window.location.reload }
  ctx.after(() => {
    globalThis.fetch = original.fetch
    globalThis.setTimeout = original.setTimeout
    window.location.reload = original.reload
  })
  window.location.reload = () => {}
  globalThis.setTimeout = (fn) => { queueMicrotask(fn); return 1 }
  for (const [result, expected] of [[{ rc: 0 }, 'success'], [{ rc: 0, core_failed: 'download' }, 'partial'], [{ rc: 1 }, 'failed']]) {
    const updates = useUpdates({
      state: { version: '1.95', update_check: {} }, busyKey: ref(''), showToast() {},
    })
    const seen = []
    globalThis.fetch = async () => {
      seen.push(updates.upgradeStage.value)
      if (seen.length === 1) throw new Error('offline')
      const status = seen.length === 2 ? { state: 'running', stage: 'verify' } : { state: 'done', ...result }
      return { ok: true, json: async () => ({ ...status, version: '1.96' }) }
    }
    await updates.reloadPanelAfterUpgrade('1.95')
    assert.deepEqual(seen, ['prepare', 'reconnect', 'verify'])
    assert.equal(updates.upgradeStage.value, expected)
  }
})
