<script setup>
import { ref, watch } from 'vue'
import { t } from './i18n.js'
import { usePanel } from './composables/usePanel.js'
import CgSpinner from './CgSpinner.vue'

const text = defineModel({ type: String, required: true })
const { postAction, busyKey, showToast } = usePanel()
const previous = ref('')
const formatted = ref('')
watch(text, (value) => {
  if (value !== formatted.value) previous.value = ''
})

async function formatYaml() {
  const raw = text.value
  const result = await postAction('/api/format-yaml', { raw }, 'format-yaml', { silentToast: true })
  if (!result) return
  if (!result.ok) return showToast(result.msg || t('操作失败'), false)
  if (text.value !== raw) return
  if (result.yaml === raw) return showToast(t('YAML 格式无需调整'), true)
  previous.value = raw
  formatted.value = result.yaml
  text.value = result.yaml
}
</script>

<template>
  <button type="button" class="cg-btn-sm cg-btn-secondary" :disabled="!!busyKey || !text.trim()" @click="formatYaml">
    <CgSpinner v-if="busyKey === 'format-yaml'" :size="13" inherit />{{ t('格式化 YAML') }}
  </button>
  <button v-if="previous && text === formatted" type="button" class="cg-btn-sm cg-btn-secondary" @click="text = previous">
    {{ t('撤销格式化') }}
  </button>
</template>
