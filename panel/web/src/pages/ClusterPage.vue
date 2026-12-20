<script setup>
import { computed } from 'vue'
import { t } from '../i18n.js'
import CgSpinner from '../CgSpinner.vue'
import { usePanel } from '../composables/usePanel.js'

const {
  state,
  busyKey,
  clusterBusy,
  leaveBlocked,
  nodeNameInput,
  nodeNameOverLimit,
  nodeNameHint,
  saveNodeName,
  clusterForm,
  clusterTouched,
  clusterUrlErr,
  clusterPwErr,
  submitAddCluster,
  removeClusterMember,
  openClusterMember,
  upgradeClusterMember,
  listSep,
  syncCluster,
  leaveCluster,
  dismissPending,
  retryClusterMember,
} = usePanel()

// 1.56: like the inbound list, the header counts the members (healthy / problem, pending when there are
// some) and only a member with a problem has a tag in its row.
const memberProblem = (m) => m.ok === false || !!(m.missing && m.missing.length)
const memberCounts = computed(() => {
  const c = { ok: 0, bad: 0, waiting: state.cluster.pending.length }
  for (const m of state.cluster.members) c[memberProblem(m) ? 'bad' : 'ok'] += 1
  return c
})
</script>

<template>
<div class="space-y-4">
          <div class="space-y-4">
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
              <div class="space-y-4 min-w-0">
                <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4" data-cg-card="node-name">
                  <div>
                    <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('本机名称') }}</h2>
                    <p class="text-xs text-slate-500 mt-1 leading-relaxed">{{ t('其他面板添加本机后，会用这个名字显示本机。') }}</p>
                  </div>
                  <form @submit.prevent="saveNodeName" novalidate>
                    <div class="flex items-stretch gap-2" data-cg-row="node-name">
                      <div class="relative flex-1 min-w-0">
                        <input
                          id="node-name"
                          v-model="nodeNameInput"
                          name="node_name"
                          dir="auto"
                          autocomplete="off"
                          spellcheck="false"
                          :aria-label="t('本机名称')"
                          :aria-invalid="nodeNameOverLimit ? 'true' : undefined"
                          :aria-describedby="nodeNameHint ? 'node-name-help' : undefined"
                          class="cg-input w-full h-10 px-3 rounded-xl border bg-white text-sm text-slate-900"
                          :class="nodeNameOverLimit ? 'border-rose-300' : 'border-slate-200'"
                        />
                      </div>
                      <button
                        type="submit"
                        :disabled="!!busyKey || nodeNameOverLimit || (state.cluster.node_name_set && nodeNameInput.trim() === state.cluster.node_name)"
                        class="cg-btn-primary h-10 min-w-[5.5rem] px-5 rounded-xl disabled:opacity-50 text-sm font-semibold cursor-pointer shrink-0 inline-flex items-center justify-center gap-1.5"
                      ><CgSpinner v-if="busyKey === 'save-node-name'" :size="13" light />{{ busyKey === 'save-node-name' ? t('保存中…') : t('保存') }}</button>
                    </div>
                    <!-- Hint is omitted until the input is over the 15-character limit, so the card stays tight. -->
                    <div
                      v-if="nodeNameHint"
                      id="node-name-help"
                      class="mt-2 text-xs leading-5 text-rose-600"
                      role="alert"
                      aria-live="polite"
                    >{{ nodeNameHint }}</div>
                  </form>
                </section>

                <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4" data-cg-card="cluster-add">
                  <div>
                    <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('添加面板到集群') }}</h2>
                    <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                      {{ t('输入另一台面板的地址与密码，自动建立双向加密互联并加入服务端出站。') }}
                    </p>
                  </div>
                  <form @submit.prevent="submitAddCluster" class="space-y-3" novalidate>
                    <div>
                      <label for="cl-url" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('对方面板地址') }}</label>
                      <input
                        id="cl-url"
                        v-model="clusterForm.url"
                        name="url"
                        dir="ltr"
                        autocomplete="off"
                        spellcheck="false"
                        placeholder="https://example.com:8443"
                        @blur="clusterTouched.url = true"
                        :aria-invalid="clusterTouched.url && clusterUrlErr ? 'true' : undefined"
                        class="cg-input w-full h-10 px-3 rounded-xl border bg-white text-sm text-slate-900"
                        :class="clusterTouched.url && clusterUrlErr ? 'border-rose-300' : 'border-slate-200'"
                      />
                      <p v-if="clusterTouched.url && clusterUrlErr" class="text-xs text-rose-600 mt-1">{{ clusterUrlErr }}</p>
                    </div>
                    <div>
                      <label for="cl-pw" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('对方面板密码') }}</label>
                      <input
                        id="cl-pw"
                        v-model="clusterForm.password"
                        name="password"
                        type="password"
                        autocomplete="new-password"
                        @blur="clusterTouched.password = true"
                        :aria-invalid="clusterTouched.password && clusterPwErr ? 'true' : undefined"
                        class="cg-input w-full h-10 px-3 rounded-xl border bg-white text-sm text-slate-900"
                        :class="clusterTouched.password && clusterPwErr ? 'border-rose-300' : 'border-slate-200'"
                      />
                      <p v-if="clusterTouched.password && clusterPwErr" class="text-xs text-rose-600 mt-1">{{ clusterPwErr }}</p>
                      <p v-else class="text-xs text-slate-500 mt-1">{{ t('密码仅用于本次配对，不保存；后续修改面板密码不影响已有互联。') }}</p>
                    </div>
                    <button
                      type="submit"
                      :disabled="!!busyKey || !!clusterBusy || !state.cluster.self_url"
                      class="cg-btn-primary h-10 px-5 rounded-xl disabled:opacity-50 text-sm font-semibold cursor-pointer"
                    >{{ busyKey === 'cluster-add' ? t('正在和对方面板互联…') : t('添加到集群') }}</button>
                  </form>
                  <div class="rounded-xl border border-slate-200/80 bg-slate-50/60 px-3.5 py-3 space-y-1">
                    <div class="text-xs font-semibold text-slate-700">{{ t('本机面板地址') }}</div>
                    <div v-if="state.cluster.self_url" class="text-xs text-slate-600 font-mono cg-wrap text-start" dir="ltr">{{ state.cluster.self_url }}</div>
                    <div v-else class="text-xs text-amber-700">{{ t('本机没有可用的面板地址（域名或服务器 IP），其他面板无法连回本机') }}</div>
                    <p class="text-xs text-slate-500 leading-relaxed">{{ t('对方会通过这个地址连回本机，并校验 HTTPS 证书。') }}</p>
                  </div>
                </section>
              </div>

              <div class="space-y-4 min-w-0">
                <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4" data-cg-card="cluster-members">
                  <div class="flex items-start justify-between gap-3">
                    <div class="min-w-0">
                      <div class="flex items-center gap-2.5 flex-wrap" data-cg-title-row>
                        <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('集群成员') }}</h2>
                        <div v-if="state.cluster.members.length || memberCounts.waiting" class="cg-node-sum">
                          <span class="cg-node-count is-live" :class="{ 'is-zero': !memberCounts.ok }">
                            <span class="cg-node-dot"></span>{{ t('正常') }} <bdi dir="ltr">{{ memberCounts.ok }}</bdi>
                          </span>
                          <span v-if="memberCounts.bad" class="cg-node-count is-warn">
                            <span class="cg-node-dot"></span>{{ t('异常') }} <bdi dir="ltr">{{ memberCounts.bad }}</bdi>
                          </span>
                          <span v-if="memberCounts.waiting" class="cg-node-count is-wait">
                            <span class="cg-node-dot"></span>{{ t('等待互联') }} <bdi dir="ltr">{{ memberCounts.waiting }}</bdi>
                          </span>
                        </div>
                      </div>
                      <p class="text-xs text-slate-500 mt-1 leading-relaxed">{{ t('成员之间自动保持双向后量子加密互联。') }}</p>
                    </div>
                    <button
                      type="button"
                      :disabled="!!busyKey || !!clusterBusy"
                      :aria-busy="clusterBusy === 'cluster-sync' ? 'true' : undefined"
                      @click="syncCluster()"
                      class="-my-1 cg-btn-sm cg-btn-secondary shrink-0"
                    ><CgSpinner v-if="clusterBusy === 'cluster-sync'" :size="13" />{{ clusterBusy === 'cluster-sync' ? t('检查中…') : t('检查') }}</button>
                  </div>
                  <div
                    v-if="state.cluster.members.length === 0 && state.cluster.pending.length === 0"
                    class="cg-empty py-6 px-4 rounded-2xl border border-dashed border-slate-200 bg-slate-50/40 text-center text-xs text-slate-500"
                  >{{ t('本机还没有加入集群') }}</div>
                  <div v-else class="divide-y divide-slate-100 border border-slate-200/80 rounded-2xl overflow-hidden">
                    <div v-for="m in state.cluster.members" :key="m.id" class="p-4 flex flex-wrap items-center justify-between gap-3">
                      <div class="space-y-1 min-w-0 flex-[1_1_12rem]">
                        <div class="flex items-center gap-2 flex-wrap">
                          <span class="font-bold text-sm text-slate-900 cg-wrap" dir="auto">{{ m.name }}</span>
                          <span
                            v-if="m.ok === false"
                            class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-amber-50 text-amber-800 border border-amber-200/80"
                          >{{ t('连接失败') }}</span>
                          <span
                            v-else-if="m.missing && m.missing.length"
                            class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-amber-50 text-amber-800 border border-amber-200/80"
                          >{{ t('互联不完整') }}</span>
                        </div>
                        <div class="text-xs text-slate-500 font-mono cg-wrap text-start" dir="ltr">{{ m.url }}</div>
                        <p v-if="m.ok === false && m.error" class="text-xs text-amber-700 cg-wrap">{{ m.error }}</p>
                        <p v-else-if="m.missing && m.missing.length" class="text-xs text-amber-700 cg-wrap">
                          {{ t('还没和「{names}」互联，点「重试」再试一次', { names: m.missing.join(listSep) }) }}
                        </p>
                      </div>
                      <div class="flex flex-wrap items-center gap-2 shrink-0 max-w-full">
                        <button
                          v-if="m.ok === false || (m.missing && m.missing.length)"
                          type="button"
                          :disabled="!!busyKey || !!clusterBusy"
                          @click="retryClusterMember(m)"
                          class="cg-btn-sm cg-btn-secondary"
                        ><CgSpinner v-if="clusterBusy === `cl-rt-${m.id}`" :size="13" />{{ clusterBusy === `cl-rt-${m.id}` ? t('重试中…') : t('重试') }}</button>
                        <button
                          type="button"
                          :disabled="!!busyKey || !!clusterBusy"
                          @click="openClusterMember(m)"
                          class="cg-btn-sm cg-btn-secondary"
                        ><CgSpinner v-if="busyKey === `cl-open-${m.id}`" :size="13" />{{ busyKey === `cl-open-${m.id}` ? t('打开中…') : t('打开面板') }}</button>
                        <button
                          type="button"
                          :disabled="!!busyKey || !!clusterBusy"
                          @click="upgradeClusterMember(m)"
                          class="cg-btn-sm cg-btn-secondary"
                        ><CgSpinner v-if="busyKey === `cl-up-${m.id}`" :size="13" />{{ busyKey === `cl-up-${m.id}` ? t('更新中…') : t('更新') }}</button>
                        <button
                          type="button"
                          :disabled="!!busyKey || !!clusterBusy"
                          @click="removeClusterMember(m)"
                          class="cg-btn-sm cg-btn-danger"
                        ><CgSpinner v-if="clusterBusy === `cl-rm-${m.id}`" :size="13" inherit />{{ clusterBusy === `cl-rm-${m.id}` ? t('移除中…') : t('移除') }}</button>
                      </div>
                    </div>
                    <div v-for="p in state.cluster.pending" :key="'p-' + p.id" class="p-4 flex flex-wrap items-center justify-between gap-3">
                      <div class="space-y-1 min-w-0 flex-[1_1_12rem]">
                        <div class="flex items-center gap-2 flex-wrap">
                          <span class="font-bold text-sm text-slate-900 cg-wrap" dir="auto">{{ p.name }}</span>
                          <span class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-slate-100 text-slate-700 border border-slate-200">{{ t('等待互联') }}</span>
                        </div>
                        <div class="text-xs text-slate-500 font-mono cg-wrap text-start" dir="ltr">{{ p.url }}</div>
                        <p v-if="p.error" class="text-xs text-amber-700 cg-wrap">{{ p.error }}</p>
                      </div>
                      <div class="flex flex-wrap items-center gap-2 shrink-0 max-w-full">
                      <button
                        type="button"
                        :disabled="!!busyKey || !!clusterBusy"
                        @click="syncCluster()"
                        class="cg-btn-sm cg-btn-secondary"
                      ><CgSpinner v-if="clusterBusy === 'cluster-sync'" :size="13" />{{ clusterBusy === 'cluster-sync' ? t('重试中…') : t('重试') }}</button>
                      <button
                        type="button"
                        :disabled="!!busyKey || !!clusterBusy"
                        @click="dismissPending(p)"
                        :title="t('只是不再显示这一条；下次点「检查」时还会再试')"
                        class="cg-btn-sm cg-btn-secondary"
                      >{{ t('忽略') }}</button>
                      </div>
                    </div>
                  </div>
                  <div v-if="state.cluster.members.length" class="flex justify-end">
                    <button
                      type="button"
                      :disabled="!!busyKey || leaveBlocked"
                      @click="leaveCluster"
                      class="cg-btn-sm cg-btn-danger"
                    ><CgSpinner v-if="clusterBusy === 'cluster-leave'" :size="13" inherit />{{ clusterBusy === 'cluster-leave' ? t('正在退出…') : t('退出集群') }}</button>
                  </div>
                </section>
              </div>
            </div>
          </div>
        </div>
</template>
