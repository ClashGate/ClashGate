<script setup>
import { computed } from 'vue'
import { t } from '../i18n.js'
import CgSpinner from '../CgSpinner.vue'
import { vCgRadioGroup } from '../radio-group.js'
import { vCgDialog } from '../dialog.js'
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
  clusterAddMode,
  clusterForm,
  clusterTouched,
  clusterUrlErr,
  clusterPwErr,
  submitAddCluster,
  deployForm,
  selectDeployCertMode,
  submitDeployCluster,
  removeClusterMember,
  openClusterMember,
  upgradeClusterMember,
  listSep,
  syncCluster,
  leaveCluster,
  dismissPending,
  retryClusterMember,
  configSync,
  openConfigSyncModal,
  closeConfigSyncModal,
  applyBatchSyncPassword,
  proceedConfigSyncConfirm,
  executeConfigSync,
  retryConfigSyncMember,
} = usePanel()

// 1.56: like the inbound list, the header counts the members (healthy / problem, pending when there are
// some) and only a member with a problem has a tag in its row.
const memberProblem = (m) => m.ok === false || !!(m.missing && m.missing.length)
const memberCounts = computed(() => {
  const c = { ok: 0, bad: 0, waiting: state.cluster.pending.length }
  for (const m of state.cluster.members) c[memberProblem(m) ? 'bad' : 'ok'] += 1
  return c
})
const selectedSyncItems = computed(() => configSync.items.filter((x) => x.selected))
const syncOkCount = computed(() => configSync.items.filter((x) => x.status === 'ok').length)
const syncFailCount = computed(() => configSync.items.filter((x) => x.status && x.status !== 'ok').length)
</script>

<template>
<div class="space-y-4">
          <div class="space-y-4">
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
              <div class="space-y-4 min-w-0">
                <section class="cg-surface rounded-2xl p-5 sm:p-6 space-y-4" data-cg-card="cluster-add">
                  <div class="flex flex-wrap items-start justify-between gap-3">
                    <div class="min-w-0">
                      <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('添加面板到集群') }}</h2>
                      <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                        {{ clusterAddMode === 'deploy'
                          ? t('通过 SSH 在新 VPS 上一键安装 ClashGate、同步本机配置并自动加入集群。')
                          : t('输入另一台已安装面板的地址与密码，自动建立双向加密互联并加入服务端出站。') }}
                      </p>
                    </div>
                  </div>

                  <div v-cg-radio-group class="cg-segmented grid grid-cols-2 rounded-xl border border-slate-200 p-1 bg-slate-50/80" role="radiogroup" :aria-label="t('添加方式')">
                    <button
                      type="button"
                      role="radio"
                      :aria-checked="clusterAddMode === 'deploy' ? 'true' : 'false'"
                      class="px-3 py-1.5 rounded-lg text-xs font-semibold transition cursor-pointer"
                      :class="clusterAddMode === 'deploy' ? 'bg-white text-slate-900 shadow-xs border border-slate-200/80' : 'text-slate-600 hover:text-slate-900'"
                      @click="clusterAddMode = 'deploy'"
                    >{{ t('部署新服务器') }}</button>
                    <button
                      type="button"
                      role="radio"
                      :aria-checked="clusterAddMode === 'existing' ? 'true' : 'false'"
                      class="px-3 py-1.5 rounded-lg text-xs font-semibold transition cursor-pointer"
                      :class="clusterAddMode === 'existing' ? 'bg-white text-slate-900 shadow-xs border border-slate-200/80' : 'text-slate-600 hover:text-slate-900'"
                      @click="clusterAddMode = 'existing'"
                    >{{ t('添加已有面板') }}</button>
                  </div>

                  <form v-if="clusterAddMode === 'deploy'" @submit.prevent="submitDeployCluster" class="space-y-3.5" novalidate>
                    <div class="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
                      <div class="sm:col-span-6">
                        <label for="dep-host" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('目标服务器 IP / 主机') }}</label>
                        <input
                          id="dep-host"
                          v-model="deployForm.host"
                          dir="ltr"
                          autocomplete="off"
                          spellcheck="false"
                          placeholder="1.2.3.4"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        />
                      </div>
                      <div class="sm:col-span-3">
                        <label for="dep-port" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('SSH 端口') }}</label>
                        <input
                          id="dep-port"
                          v-model="deployForm.ssh_port"
                          dir="ltr"
                          inputmode="numeric"
                          placeholder="22"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900 tabular-nums"
                        />
                      </div>
                      <div class="sm:col-span-3">
                        <label for="dep-user" class="block text-xs font-semibold text-slate-700 mb-1.5">{{ t('用户名') }}</label>
                        <input
                          id="dep-user"
                          v-model="deployForm.ssh_user"
                          dir="ltr"
                          autocomplete="off"
                          spellcheck="false"
                          placeholder="root"
                          class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                        />
                      </div>
                    </div>

                    <div class="space-y-2">
                      <div class="flex items-center justify-between gap-2">
                        <span class="text-xs font-semibold text-slate-700">{{ t('SSH 认证方式') }}</span>
                        <div v-cg-radio-group class="cg-segmented inline-flex rounded-lg border border-slate-200 p-0.5 bg-white" role="radiogroup" :aria-label="t('SSH 认证方式')">
                          <button
                            type="button"
                            role="radio"
                            :aria-checked="deployForm.auth_type === 'password' ? 'true' : 'false'"
                            class="px-2.5 py-0.5 rounded-md text-xs font-semibold transition cursor-pointer"
                            :class="deployForm.auth_type === 'password' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                            @click="deployForm.auth_type = 'password'"
                          >{{ t('密码') }}</button>
                          <button
                            type="button"
                            role="radio"
                            :aria-checked="deployForm.auth_type === 'key' ? 'true' : 'false'"
                            class="px-2.5 py-0.5 rounded-md text-xs font-semibold transition cursor-pointer"
                            :class="deployForm.auth_type === 'key' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-50'"
                            @click="deployForm.auth_type = 'key'"
                          >{{ t('SSH 私钥') }}</button>
                        </div>
                      </div>
                      <input
                        v-if="deployForm.auth_type === 'password'"
                        id="dep-pw"
                        v-model="deployForm.ssh_password"
                        type="password"
                        autocomplete="new-password"
                        :placeholder="t('输入目标服务器 SSH 登录密码')"
                        class="cg-input w-full h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm text-slate-900"
                      />
                      <textarea
                        v-else
                        id="dep-key"
                        v-model="deployForm.ssh_key"
                        rows="3"
                        dir="ltr"
                        spellcheck="false"
                        placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                        class="cg-input w-full px-3 py-2 rounded-xl border border-slate-200 bg-white font-mono text-xs text-slate-900"
                      ></textarea>
                      <p class="text-[11px] text-slate-500">{{ t('SSH 凭证仅用于本次远程安装，不会被保存。') }}</p>
                    </div>

                    <div class="space-y-2">
                      <span class="block text-xs font-semibold text-slate-700">{{ t('HTTPS 证书方式') }}</span>
                      <div v-cg-radio-group class="grid grid-cols-3 gap-2" role="radiogroup" :aria-label="t('HTTPS 证书方式')">
                        <button
                          v-for="opt in [
                            { value: 'ip', label: t('IP 证书') },
                            { value: 'dns', label: t('Cloudflare DNS') },
                            { value: 'port', label: t('端口模式') },
                          ]"
                          :key="opt.value"
                          type="button"
                          role="radio"
                          :aria-checked="deployForm.cert_mode === opt.value ? 'true' : 'false'"
                          @click="selectDeployCertMode(opt.value)"
                          class="px-2.5 py-2 rounded-xl border text-xs font-semibold transition cursor-pointer flex items-center justify-center gap-1.5 flex-wrap"
                          :class="deployForm.cert_mode === opt.value
                            ? 'bg-emerald-50 border-emerald-400 text-emerald-800'
                            : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300'"
                        >
                          <span>{{ opt.label }}</span>
                          <span
                            v-if="state.cluster.deploy_recommended_cert === opt.value"
                            class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-600 text-white leading-none"
                          >{{ t('推荐') }}</span>
                        </button>
                      </div>

                      <div v-if="deployForm.cert_mode === 'ip'" class="rounded-xl bg-sky-50/80 border border-sky-200/70 px-3 py-2 text-xs text-sky-900 leading-relaxed">
                        {{ t('免域名、免 Cloudflare，直接用目标服务器公网 IP 申请短期证书；请确保云防火墙放行 TCP 80 端口。') }}
                      </div>

                      <div v-else-if="deployForm.cert_mode === 'dns'" class="space-y-2.5 rounded-xl bg-slate-50/80 border border-slate-200/80 p-3">
                        <div>
                          <label for="dep-domain-dns" class="block text-xs font-semibold text-slate-700 mb-1">{{ t('新服务器域名') }}</label>
                          <input
                            id="dep-domain-dns"
                            v-model="deployForm.domain"
                            dir="ltr"
                            autocomplete="off"
                            spellcheck="false"
                            placeholder="jp.example.com"
                            class="cg-input w-full h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs text-slate-900"
                          />
                        </div>
                        <label class="flex items-start gap-2 text-xs text-slate-700 cursor-pointer select-none">
                          <input v-model="deployForm.auto_dns" type="checkbox" class="mt-0.5 rounded border-slate-300" />
                          <span>{{ t('自动写入 Cloudflare A/AAAA 解析记录（灰云仅 DNS，无需手动配置）') }}</span>
                        </label>
                        <p v-if="!deployForm.auto_dns" class="text-[11px] text-amber-800 bg-amber-50 border border-amber-200/80 rounded-lg px-2.5 py-1.5">
                          {{ t('请确保已手动将该域名解析到目标服务器 IP（Cloudflare 请关闭小黄云），否则安装后无法自动互联。') }}
                        </p>
                        <label v-if="state.cluster.has_cf_token" class="flex items-center gap-2 text-xs text-slate-700 cursor-pointer select-none">
                          <input v-model="deployForm.use_local_cf_token" type="checkbox" class="rounded border-slate-300" />
                          <span>{{ t('沿用本机已保存的 Cloudflare API Token') }}</span>
                        </label>
                        <div v-if="!state.cluster.has_cf_token || !deployForm.use_local_cf_token">
                          <label for="dep-cf-token" class="block text-xs font-semibold text-slate-700 mb-1">Cloudflare API Token</label>
                          <input
                            id="dep-cf-token"
                            v-model="deployForm.cf_token"
                            type="password"
                            dir="ltr"
                            autocomplete="off"
                            :placeholder="t('需具备该域名的 Zone.DNS 编辑权限')"
                            class="cg-input w-full h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs text-slate-900"
                          />
                        </div>
                      </div>

                      <div v-else class="space-y-2 rounded-xl bg-slate-50/80 border border-slate-200/80 p-3">
                        <div>
                          <label for="dep-domain-port" class="block text-xs font-semibold text-slate-700 mb-1">{{ t('新服务器域名') }}</label>
                          <input
                            id="dep-domain-port"
                            v-model="deployForm.domain"
                            dir="ltr"
                            autocomplete="off"
                            spellcheck="false"
                            placeholder="jp.example.com"
                            class="cg-input w-full h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs text-slate-900"
                          />
                        </div>
                        <p class="text-[11px] text-amber-800 bg-amber-50 border border-amber-200/80 rounded-lg px-2.5 py-1.5 leading-relaxed">
                          {{ t('端口模式需要提前手动将域名 A/AAAA 记录解析到目标服务器 IP（Cloudflare 请关闭小黄云），并确保云防火墙放行 TCP 80 端口。') }}
                        </p>
                      </div>
                    </div>

                    <div class="grid grid-cols-1 gap-2.5">
                      <div>
                        <label for="dep-name" class="block text-xs font-semibold text-slate-700 mb-1">{{ t('新服务器名称（可选）') }}</label>
                        <input
                          id="dep-name"
                          v-model="deployForm.node_name"
                          dir="auto"
                          autocomplete="off"
                          :placeholder="t('留空默认使用目标服务器主机名')"
                          class="cg-input w-full h-9 px-3 rounded-xl border border-slate-200 bg-white text-xs text-slate-900"
                        />
                      </div>
                      <label class="flex items-start gap-2 text-xs text-slate-700 cursor-pointer select-none">
                        <input v-model="deployForm.copy_config" type="checkbox" class="mt-0.5 rounded border-slate-300" />
                        <span>{{ t('复制本机配置（面板登录密码、入站协议、服务端出站、分流规则与设置）') }}</span>
                      </label>
                    </div>

                    <button
                      type="submit"
                      :disabled="!!busyKey || !!clusterBusy || !state.cluster.self_url"
                      class="cg-btn-primary h-10 px-5 rounded-xl disabled:opacity-50 text-sm font-semibold cursor-pointer inline-flex items-center gap-2"
                    ><CgSpinner v-if="clusterBusy === 'cluster-deploy'" :size="13" light />{{ clusterBusy === 'cluster-deploy' ? t('正在部署并加入集群…') : t('一键部署并加入集群') }}</button>
                  </form>

                  <form v-else @submit.prevent="submitAddCluster" class="space-y-3" novalidate>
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
                            v-if="m.product === 'singgate'"
                            class="px-2 py-0.5 text-[11px] font-semibold rounded-md border"
                            :class="m.ok === false || (m.missing && m.missing.length) ? 'bg-amber-50 text-amber-800 border-amber-200/80' : 'bg-emerald-50 text-emerald-700 border-emerald-200/80'"
                          >SingGate</span>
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
                        <button v-if="m.product !== 'singgate'"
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

                <section v-if="state.cluster.members.some(m => m.product !== 'singgate')" id="cluster-sync-config-card" class="cg-surface rounded-2xl p-5 sm:p-6" data-cg-card="cluster-config-sync">
                  <div class="flex flex-wrap sm:flex-nowrap items-center justify-between gap-4">
                    <div class="min-w-0 flex-1">
                      <h2 class="text-base font-bold text-slate-900 tracking-tight">{{ t('同步集群配置') }}</h2>
                      <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                        {{ state.cluster.members.length
                          ? t('将本机当前的 ClashGate 配置一键覆盖到所选集群成员（除证书与集群互联外，含面板登录密码、节点、出站、分流与设置）；端口冲突将自动解决并提示。')
                          : t('暂无集群成员，请先添加面板到集群') }}
                      </p>
                    </div>
                    <button
                      id="cluster-sync-config-open"
                      type="button"
                      :disabled="!state.cluster.members.length || !!busyKey || !!clusterBusy"
                      @click="openConfigSyncModal"
                      class="cg-btn-primary h-10 px-5 rounded-xl disabled:opacity-50 text-sm font-semibold cursor-pointer shrink-0 inline-flex items-center justify-center"
                    >{{ t('同步本机配置') }}</button>
                  </div>
                </section>
              </div>
            </div>
          </div>

          <!-- Cluster Config Sync Modal -->
          <Teleport to="body">
            <Transition name="cg-modal">
              <div
                v-if="configSync.show"
                id="cluster-config-sync-modal"
                class="fixed inset-0 z-[58] flex items-center justify-center p-4 bg-slate-900/25 backdrop-blur-[2px]"
                @click.self="closeConfigSyncModal"
              >
                <div
                  v-cg-dialog
                  role="dialog"
                  aria-modal="true"
                  aria-labelledby="cluster-config-sync-title"
                  tabindex="-1"
                  class="cg-modal-panel w-full max-w-lg bg-white rounded-2xl border border-slate-200/90 p-6 shadow-[0_20px_50px_-12px_rgba(15,23,42,0.18)] space-y-4"
                >
                  <div class="flex items-start justify-between gap-2">
                    <div>
                      <h3 id="cluster-config-sync-title" class="text-base font-bold text-slate-900 tracking-tight">{{ t('同步本机配置到集群成员') }}</h3>
                      <p class="text-xs text-slate-500 mt-1 leading-relaxed">
                        {{ configSync.step === 'form'
                          ? t('选择要覆盖的集群成员并验证各自的面板登录密码')
                          : configSync.step === 'confirm'
                            ? t('二次确认覆盖范围与风险')
                            : t('同步结果明细') }}
                      </p>
                    </div>
                    <button
                      type="button"
                      :disabled="configSync.busy"
                      @click="closeConfigSyncModal"
                      class="text-slate-400 hover:text-slate-600 hover:bg-slate-100 text-sm w-7 h-7 flex items-center justify-center rounded-lg transition cursor-pointer disabled:opacity-50"
                      :aria-label="t('关闭')"
                    >✕</button>
                  </div>

                  <!-- Step 1: Select members & verify each member's current panel password -->
                  <form v-if="configSync.step === 'form'" @submit.prevent="proceedConfigSyncConfirm" class="space-y-3.5">
                    <div class="rounded-xl bg-amber-50/90 border border-amber-200/90 px-3.5 py-2.5 text-xs text-amber-950 leading-relaxed">
                      {{ t('注意：除 HTTPS 证书配置、服务器地址与集群互联关系外，包括面板登录密码、节点、出站、分流与设置在内的全部配置都会被本机配置覆盖；若对方节点端口冲突将自动调整。') }}
                    </div>

                    <div v-if="selectedSyncItems.length >= 2" class="flex items-center gap-2">
                      <input
                        v-model="configSync.batchPassword"
                        type="password"
                        autocomplete="off"
                        :placeholder="t('若各成员密码相同，可在此一键填入')"
                        class="cg-input flex-1 min-w-0 h-9 px-3 rounded-lg border border-slate-200 bg-slate-50/60 focus:bg-white text-xs text-slate-900"
                      />
                      <button
                        type="button"
                        :disabled="!configSync.batchPassword"
                        @click="applyBatchSyncPassword"
                        class="cg-btn-sm cg-btn-secondary shrink-0"
                      >{{ t('填入全部已选') }}</button>
                    </div>

                    <div class="space-y-2.5 max-h-[42vh] overflow-y-auto pr-0.5">
                      <div
                        v-for="item in configSync.items"
                        :key="item.id"
                        class="rounded-xl border p-3 space-y-2 transition"
                        :class="item.selected ? 'border-slate-200/90 bg-slate-50/50' : 'border-slate-200/60 bg-slate-50/20 opacity-65'"
                      >
                        <label class="flex items-start gap-2.5 cursor-pointer select-none">
                          <input v-model="item.selected" type="checkbox" class="mt-0.5 rounded border-slate-300" />
                          <span class="min-w-0 flex-1">
                            <span class="block text-sm font-bold text-slate-900 cg-wrap" dir="auto">{{ item.name }}</span>
                            <span class="block text-[11px] font-mono text-slate-500 cg-wrap" dir="ltr">{{ item.url }}</span>
                          </span>
                        </label>
                        <input
                          v-if="item.selected"
                          v-model="item.password"
                          type="password"
                          autocomplete="off"
                          :placeholder="t('请输入「{name}」当前的面板密码', { name: item.name })"
                          class="cg-input w-full h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs text-slate-900"
                        />
                      </div>
                    </div>

                    <div class="flex items-center justify-end gap-2 pt-1">
                      <button type="button" @click="closeConfigSyncModal" class="cg-btn-sm cg-btn-secondary">{{ t('取消') }}</button>
                      <button type="submit" :disabled="!selectedSyncItems.length" class="cg-btn-primary cg-btn-sm">{{ t('下一步') }}</button>
                    </div>
                  </form>

                  <!-- Step 2: Explicit second confirmation -->
                  <div v-else-if="configSync.step === 'confirm'" class="space-y-4">
                    <div class="rounded-xl bg-rose-50/90 border border-rose-200/90 px-4 py-3.5 text-xs text-rose-950 leading-relaxed space-y-2">
                      <div class="font-bold text-sm text-rose-800">
                        {{ t('确定将本机配置覆盖到以下 {n} 个集群成员？', { n: selectedSyncItems.length }) }}
                      </div>
                      <div class="flex flex-wrap gap-1.5">
                        <span
                          v-for="it in selectedSyncItems"
                          :key="it.id"
                          class="px-2 py-0.5 rounded-md bg-white/90 border border-rose-200/80 font-semibold text-rose-900"
                          dir="auto"
                        >{{ it.name }}</span>
                      </div>
                      <p>
                        {{ t('除证书配置（HTTPS 证书、域名与集群互联）外，包括面板登录密码、节点、出站、分流规则、客户端分流和面板设置在内的所有配置都会被覆盖，且无法一键撤销。同步完成后，这些成员需使用本机当前的面板密码登录。') }}
                      </p>
                      <p class="text-rose-800/90">
                        {{ t('若目标 VPS 存在节点端口冲突，将自动分配可用端口并在完成后告知。') }}
                      </p>
                    </div>

                    <div class="flex flex-wrap items-center justify-end gap-2 pt-1">
                      <button
                        type="button"
                        :disabled="configSync.busy"
                        @click="configSync.step = 'form'"
                        class="cg-btn-sm cg-btn-secondary me-auto"
                      >{{ t('返回') }}</button>
                      <button
                        type="button"
                        :disabled="configSync.busy"
                        @click="closeConfigSyncModal"
                        class="cg-btn-sm cg-btn-secondary"
                      >{{ t('取消') }}</button>
                      <button
                        id="cluster-sync-config-confirm"
                        type="button"
                        :disabled="configSync.busy"
                        @click="executeConfigSync"
                        class="px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer bg-rose-600 hover:bg-rose-500 text-white shadow-xs disabled:opacity-50 inline-flex items-center gap-1.5"
                      ><CgSpinner v-if="configSync.busy" :size="13" light />{{ configSync.busy ? t('同步中…') : t('确认覆盖同步') }}</button>
                    </div>
                  </div>

                  <!-- Step 3: Per-member sync results with port conflict details & retry -->
                  <div v-else class="space-y-3.5">
                    <div class="flex flex-wrap items-center gap-2 text-xs font-semibold">
                      <span class="px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200/80">
                        {{ t('成功 {n} 个', { n: syncOkCount }) }}
                      </span>
                      <span v-if="syncFailCount" class="px-2.5 py-1 rounded-lg bg-amber-50 text-amber-800 border border-amber-200/80">
                        {{ t('失败 {n} 个', { n: syncFailCount }) }}
                      </span>
                    </div>

                    <div class="space-y-2.5 max-h-[50vh] overflow-y-auto pr-0.5">
                      <div
                        v-for="item in configSync.items"
                        :key="item.id"
                        class="rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5 space-y-2"
                      >
                        <div class="flex items-center justify-between gap-2 flex-wrap">
                          <div class="min-w-0">
                            <div class="text-sm font-bold text-slate-900 cg-wrap" dir="auto">{{ item.name }}</div>
                            <div class="text-[11px] font-mono text-slate-500 cg-wrap" dir="ltr">{{ item.url }}</div>
                          </div>
                          <span
                            v-if="item.status === 'ok'"
                            class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200/80"
                          >{{ t('已同步') }}</span>
                          <span
                            v-else
                            class="px-2 py-0.5 text-[11px] font-semibold rounded-md bg-amber-50 text-amber-800 border border-amber-200/80"
                          >{{ item.status === 'bad_password' ? t('密码校验失败') : t('同步失败') }}</span>
                        </div>

                        <div
                          v-if="item.status === 'ok' && item.port_changes && item.port_changes.length"
                          class="rounded-lg bg-amber-50/90 border border-amber-200/80 px-3 py-2 text-xs text-amber-950 space-y-1"
                        >
                          <div class="font-semibold">{{ t('检测到端口冲突，已自动更换端口（{n} 处）：', { n: item.port_changes.length }) }}</div>
                          <div v-for="(pc, idx) in item.port_changes" :key="idx" class="font-mono text-[11px] cg-wrap">
                            {{ t('节点「{name}」：{oldPort} → {newPort}（{reason}）', { name: pc.name, oldPort: pc.old_port, newPort: pc.new_port, reason: pc.reason }) }}
                          </div>
                        </div>

                        <div
                          v-if="item.status === 'ok' && item.warnings && item.warnings.length"
                          class="rounded-lg bg-sky-50/90 border border-sky-200/80 px-3 py-2 text-xs text-sky-950 space-y-1"
                        >
                          <div v-for="(w, idx) in item.warnings" :key="idx" class="cg-wrap">{{ w }}</div>
                        </div>

                        <p v-if="item.status !== 'ok' && item.msg" class="text-xs text-amber-700 cg-wrap">{{ item.msg }}</p>

                        <div v-if="item.status !== 'ok'" class="flex flex-wrap sm:flex-nowrap items-center gap-2 pt-0.5">
                          <input
                            v-model="item.password"
                            type="password"
                            autocomplete="off"
                            :placeholder="t('重新输入「{name}」的面板密码', { name: item.name })"
                            @keydown.enter.prevent="retryConfigSyncMember(item)"
                            class="cg-input flex-1 min-w-0 h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs text-slate-900"
                          />
                          <button
                            type="button"
                            :disabled="item.busy"
                            @click="retryConfigSyncMember(item)"
                            class="cg-btn-primary cg-btn-sm shrink-0"
                          ><CgSpinner v-if="item.busy" :size="13" light />{{ item.busy ? t('同步中…') : t('重试') }}</button>
                        </div>
                      </div>
                    </div>

                    <div class="flex items-center justify-end gap-2 pt-1">
                      <button type="button" @click="closeConfigSyncModal" class="cg-btn-sm cg-btn-secondary">{{ t('完成') }}</button>
                    </div>
                  </div>
                </div>
              </div>
            </Transition>
          </Teleport>
        </div>
</template>
