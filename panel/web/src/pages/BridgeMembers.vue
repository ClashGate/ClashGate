<script setup>
import { onMounted, ref } from 'vue'
import { t } from '../i18n.js'
import { usePanel } from '../composables/usePanel.js'

const { state } = usePanel()
const origin = ref('')
const key = ref('')
const links = ref([])
const views = ref({})
const pending = ref('')
const notice = ref('')
const busy = ref(false)

async function post(action, peer = '', name = '') {
  const body = new URLSearchParams({ action, origin: peer, name, csrf: state.csrf })
  if (action === 'save') body.set('key', key.value.trim())
  const r = await fetch('/api/bridge/manage', {
    method: 'POST', body, credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' },
  })
  const data = await r.json()
  if (!r.ok || !data.ok) throw Error()
  return data
}
onMounted(() => post('list').then(r => { links.value = r.links ?? [] }).catch(() => {}))
function generate() {
  key.value = Array.from(crypto.getRandomValues(new Uint8Array(32)), b => b.toString(16).padStart(2, '0')).join('')
}
async function act(action, peer, name = '') {
  if (busy.value) return
  const popup = action === 'open' ? window.open('about:blank', '_blank') : null
  if (popup) popup.opener = null
  busy.value = true
  notice.value = ''
  try {
    const r = await post(action, peer, name)
    if (r.links) links.value = r.links
    if (r.nodes) views.value[peer] = r
    if (action === 'save') { origin.value = ''; key.value = '' }
    if (action === 'remove') { pending.value = ''; delete views.value[peer] }
    if (action === 'open') {
      const url = new URL(r.url)
      if (!popup || url.origin !== peer || url.pathname !== '/bridge/v1/login') throw Error()
      popup.location.replace(url.href)
    } else notice.value = t('操作成功')
  } catch {
    popup?.close()
    notice.value = t('对接失败，请确认两个面板均已保存地址和密钥。')
  } finally { busy.value = false }
}
</script>

<template>
  <fieldset class="cg-surface rounded-2xl p-5 sm:p-6 space-y-3 min-w-0" :disabled="busy">
    <h2 class="text-base font-bold text-slate-900">{{ t('SingGate 对接') }}</h2>
    <p class="text-sm text-slate-600">{{ t('在两个面板分别填写对方 HTTPS 地址，并使用同一把对接密钥。每对面板使用不同密钥。') }}</p>
    <form class="grid gap-2 sm:grid-cols-2" @submit.prevent="act('save', origin.trim())">
      <input v-model="origin" type="url" class="cg-input" required :aria-label="t('对方面板地址')" placeholder="https://singgate.example.com" />
      <input v-model="key" type="text" class="cg-input" required pattern="[a-f0-9]{64}" autocomplete="off" spellcheck="false" :aria-label="t('对接密钥')" />
      <button type="button" class="cg-about-pill is-link" @click="generate">{{ t('生成对接密钥') }}</button>
      <button type="submit" class="cg-about-pill is-link">{{ t('保存对接') }}</button>
    </form>
    <p v-if="notice" role="status" class="text-sm">{{ notice }}</p>
    <div v-for="peer in links" :key="peer" class="border-t pt-3 space-y-2">
      <strong class="break-all" dir="ltr">{{ peer }} {{ views[peer]?.version ? '· v' + views[peer].version : '' }}</strong>
      <div class="flex flex-wrap gap-2">
        <button class="cg-about-pill is-link" type="button" @click="act('open', peer)">{{ t('免登录打开') }}</button>
        <button class="cg-about-pill is-link" type="button" @click="act('read', peer)">{{ t('刷新节点与成员') }}</button>
        <template v-if="pending === peer">
          <button class="cg-about-pill is-link" type="button" @click="act('remove', peer)">{{ t('确认解除对接和移除导入节点') }}</button>
          <button class="cg-about-pill is-link" type="button" @click="pending = ''">{{ t('取消') }}</button>
        </template>
        <button v-else class="cg-about-pill is-link" type="button" @click="pending = peer">{{ t('解除对接') }}</button>
      </div>
      <div v-for="n in views[peer]?.nodes" :key="n.name" class="flex flex-wrap items-center gap-2 text-sm">
        <span class="w-48 break-all" dir="ltr">{{ n.name }} · {{ n.kind }}</span>
        <button v-if="n.compatible" class="cg-about-pill is-link" type="button" @click="act('import', peer, n.name)">{{ t('导入订阅') }}</button>
        <span v-else>{{ t('不兼容') }}</span>
        <button class="cg-about-pill is-link" type="button" @click="act('unimport', peer, n.name)">{{ t('移出订阅') }}</button>
      </div>
      <div v-for="m in views[peer]?.members" :key="m" class="flex flex-wrap items-center gap-2 text-sm">
        <span class="break-all" dir="ltr">{{ m }}</span>
        <button class="cg-about-pill is-link" type="button" @click="origin = m; key = ''">{{ t('添加发现的成员') }}</button>
      </div>
    </div>
  </fieldset>
</template>
