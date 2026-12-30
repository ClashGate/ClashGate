// Panel state and actions for the cluster page and this server's name.
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, reactive, computed, watch } from 'vue'
import { t, lang } from '../i18n.js'
import { getJson, postForm, formatFetchError, timeoutSignal } from './api.js'
import { CG_NODE_NAME_MAX, nodeNameError, clusterUrlError } from './validation.js'

export function useCluster(p) {
  const { activeTab, applyServerState, busyKey, guardBusy, openConfirmDialog, postAction, refreshServerStateSilent, showToast, state } = p

  const clusterAddError = ref('')
  const unknownJoin = () => ({ ok: false, msg: t('暂时无法确认是否已加入集群，请刷新页面查看成员列表。') })

  // Foreground actions share the blocking task dialog. Automatic checks stay silent.
  function report(d) {
    const message = d.msg || (d.ok ? t('操作成功') : t('操作失败'))
    if (clusterTask.show && clusterTask.kind === 'add') {
      clusterAddError.value = d.ok ? '' : [message, d.detail].filter(Boolean).join('\n')
    }
    if (clusterTask.show && clusterTask.kind === 'deploy') {
      const fullMessage = (!d.ok && d.detail) ? `${message}\n\n${d.detail}` : message
      clusterTask.show = false
      openConfirmDialog({ title: d.ok ? t('操作成功') : t('操作失败'), message: fullMessage,
        notice: true, confirmText: t('关闭'), tone: d.ok ? 'emerald' : 'rose' })
    } else showToast(message, !!d.ok, d.detail || '')
  }
  const clusterTask = reactive({ show: false, kind: '', stage: '', elapsed: 0, steps: [] })
  const clusterBusy = ref('')
  // Each run gets a number; a run that was taken over (leave cluster during check) stops polling quietly.
  let runSeq = 0
  const PREEMPTABLE = ['cluster-sync']
  const isPreemptable = (key) => PREEMPTABLE.includes(key) || key.startsWith('cl-rt-')

  async function fetchClusterTask() {
    const { data, unauthorized } = await getJson('/api/cluster-task-status', { signal: timeoutSignal(10000) })
    if (unauthorized) return { gone: true }
    return data
  }

  // expectId: the task this page started (null when the start request failed and the id is unknown).
  // quiet (the automatic check when the cluster page opens): no toasts, the list shows the result.
  async function pollClusterTask(expectId = null, quiet = false, seq = runSeq) {
    const joining = clusterBusy.value === 'cluster-add'
    let misses = 0
    const deadline = Date.now() + 15 * 60 * 1000
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 1000))
      if (seq !== runSeq) return null   // taken over by another run
      let d = null
      try {
        d = await fetchClusterTask()
      } catch {
        // A dropped status request does not stop the server task.
      }
      if (seq !== runSeq || d?.gone) return null
      if (!d) {
        if (joining && ++misses >= 3) break
        continue
      }
      misses = 0
      if (expectId !== null && d.id !== expectId) break
      if (joining && (d.kind !== 'add' || (!d.running && !d.done))) break
      if (d.running) {
        if (expectId === null) expectId = d.id   // the start request was lost but the task did start
        const next = d.stage || ''
        if (next && clusterTask.stage && next !== clusterTask.stage && !clusterTask.steps.includes(clusterTask.stage)) {
          clusterTask.steps.push(clusterTask.stage)   // the overlay lists the steps done so far
        }
        if (next) clusterTask.stage = next
        clusterTask.elapsed = Number(d.elapsed || 0)
        continue
      }
      if (d.state) applyServerState(d.state)
      if (expectId === null || d.id !== expectId) {
        // Our start request never answered and nothing is running: do not show an older task's result.
        if (!quiet) showToast(t('网络连接中断或服务正在重启，请稍后刷新页面查看状态'), false)
        return null
      }
      if (d.done && !quiet) report(d)
      return d
    }
    if (!quiet) report(joining ? unknownJoin() : { ok: false, msg: t('集群操作还没有结束，请稍后刷新页面查看') })
    return null
  }

  async function runClusterTask(url, params, key, kind, { quiet = false, overlay = !quiet, preempt = false } = {}) {
    // preempt (leave cluster): a running check / retry gives way; the server stops it at its next step
    const takeOver = preempt && clusterBusy.value && isPreemptable(clusterBusy.value)
    if ((clusterBusy.value && !takeOver) || (overlay && busyKey.value)) {
      if (!quiet) showToast(t('上一个操作还在进行，请稍候'), false)
      return null
    }
    const seq = ++runSeq
    clusterBusy.value = key
    if (overlay) {
      busyKey.value = key
      Object.assign(clusterTask, { show: true, kind, stage: '', elapsed: 0, steps: [] })
    }
    try {
      let data = null
      try {
        const r = await postForm(url, { ...params, async: '1' }, { csrf: state.csrf, signal: timeoutSignal(50000) })
        if (r.unauthorized) return null
        data = r.data
      } catch {
        data = null   // the request may still have started: follow the task status
      }
      if (seq !== runSeq) return null
      // A lost POST has no task id. Never display another operation's result as a join.
      if (kind === 'add' && (!data || (data.running && !data.id))) {
        report(unknownJoin())
        return null
      }
      if (data && !data.running) {   // refused before starting (another operation, bad input)
        if (data.state) applyServerState(data.state)
        if (!quiet) report(data)
        return data
      }
      return await pollClusterTask(data ? data.id : null, quiet, seq)
    } finally {
      if (seq === runSeq) clusterBusy.value = ''
      if (overlay && seq === runSeq) {
        clusterTask.show = false
        busyKey.value = ''
      }
    }
  }

  // Resume the same foreground or background mode after reload.
  async function resumeClusterTaskIfRunning() {
    try {
      const d = await fetchClusterTask()
      if (!d || !d.running || clusterBusy.value || busyKey.value) return
      const overlay = !d.quiet
      const seq = ++runSeq
      clusterBusy.value = ({ add: 'cluster-add', deploy: 'cluster-deploy', sync: 'cluster-sync', retry: 'cluster-sync', leave: 'cluster-leave' })[d.kind] || 'cluster-task'
      if (overlay) {
        busyKey.value = clusterBusy.value
        Object.assign(clusterTask, { show: true, kind: d.kind, stage: d.stage || '', elapsed: Number(d.elapsed || 0), steps: [] })
      }
      try {
        await pollClusterTask(d.id, !overlay, seq)
      } finally {
        if (seq === runSeq) clusterBusy.value = ''
        if (overlay && seq === runSeq) {
          clusterTask.show = false
          busyKey.value = ''
        }
      }
    } catch {}
  }

  // node-name validators live in validation.js

  const nodeNameInput = ref(state.cluster.node_name)
  const nodeNameSaved = ref(state.cluster.node_name)
  const nodeNameLength = computed(() => Array.from(String(nodeNameInput.value || '').trim()).length)
  // Only the over-limit hint is shown while typing; other errors appear on save.
  const nodeNameOverLimit = computed(() => nodeNameLength.value > CG_NODE_NAME_MAX)
  const nodeNameHint = computed(() => (
    nodeNameOverLimit.value ? t('本机名称最多 {n} 个字符', { n: CG_NODE_NAME_MAX }) : ''
  ))

  async function saveNodeName() {
    if (guardBusy()) return
    if (nodeNameOverLimit.value) return
    const err = nodeNameError(nodeNameInput.value)
    if (err) {
      showToast(err, false)
      return
    }
    await postAction('/action/settings', { node_name: nodeNameInput.value.trim() }, 'save-node-name')
  }

  const clusterAddMode = ref('existing')
  const clusterForm = reactive({ url: '', password: '' })
  const clusterTouched = reactive({ url: false, password: false })

  const deployCertTouched = ref(false)
  const deployForm = reactive({
    host: '',
    ssh_port: '22',
    ssh_user: 'root',
    auth_type: 'password',
    ssh_password: '',
    ssh_key: '',
    cert_mode: state.cluster.deploy_recommended_cert || 'ip',
    domain: '',
    cf_token: '',
    use_local_cf_token: !!state.cluster.has_cf_token,
    auto_dns: true,
    copy_config: true,
    node_name: '',
  })
  watch(() => state.cluster.deploy_recommended_cert, (rec) => {
    if (!deployCertTouched.value && rec) deployForm.cert_mode = rec
  })
  watch(() => state.cluster.has_cf_token, (has) => {
    if (!deployForm.cf_token) deployForm.use_local_cf_token = !!has
  })
  function selectDeployCertMode(mode) {
    deployCertTouched.value = true
    deployForm.cert_mode = mode
  }

  async function submitDeployCluster() {
    if (busyKey.value || clusterBusy.value) return
    const host = deployForm.host.trim()
    const user = deployForm.ssh_user.trim() || 'root'
    const portNum = Number(deployForm.ssh_port || 22)
    if (!host) {
      showToast(t('请填写目标服务器 IP 或主机名'), false)
      return
    }
    if (!Number.isInteger(portNum) || portNum < 1 || portNum > 65535) {
      showToast(t('SSH 端口范围须为 1-65535'), false)
      return
    }
    if (deployForm.auth_type === 'password' && !deployForm.ssh_password) {
      showToast(t('请填写 SSH 密码'), false)
      return
    }
    if (deployForm.auth_type === 'key' && !deployForm.ssh_key.trim()) {
      showToast(t('请粘贴 SSH 私钥'), false)
      return
    }
    if ((deployForm.cert_mode === 'dns' || deployForm.cert_mode === 'port') && !deployForm.domain.trim()) {
      showToast(t('请填写域名'), false)
      return
    }
    if (deployForm.cert_mode === 'dns' && !deployForm.cf_token.trim() && !(deployForm.use_local_cf_token && state.cluster.has_cf_token)) {
      showToast(t('请填写 Cloudflare API Token'), false)
      return
    }
    if (deployForm.node_name.trim()) {
      const nErr = nodeNameError(deployForm.node_name)
      if (nErr) {
        showToast(nErr, false)
        return
      }
    }
    const payload = {
      host,
      ssh_port: String(portNum),
      ssh_user: user,
      auth_type: deployForm.auth_type,
      ssh_password: deployForm.auth_type === 'password' ? deployForm.ssh_password : '',
      ssh_key: deployForm.auth_type === 'key' ? deployForm.ssh_key : '',
      cert_mode: deployForm.cert_mode,
      domain: deployForm.domain.trim(),
      cf_token: deployForm.cert_mode === 'dns' && !(deployForm.use_local_cf_token && state.cluster.has_cf_token) ? deployForm.cf_token.trim() : '',
      use_local_cf_token: deployForm.cert_mode === 'dns' && deployForm.use_local_cf_token && state.cluster.has_cf_token ? '1' : '0',
      auto_dns: deployForm.cert_mode === 'dns' && deployForm.auto_dns ? '1' : '0',
      copy_config: deployForm.copy_config ? '1' : '0',
      node_name: deployForm.node_name.trim(),
    }
    openConfirmDialog({
      title: t('开始 SSH 部署'), message: user + '@' + host + ' · SSH ' + portNum,
      confirmText: t('确认'), onConfirm: async () => {
        const res = await runClusterTask(
          '/cluster/deploy',
          payload,
          'cluster-deploy',
          'deploy',
          { overlay: true }
        )
        if (!res) return
        if (res.ok) {
          if (deployForm.host.trim() === host) deployForm.host = ''
          if (deployForm.domain.trim() === payload.domain) deployForm.domain = ''
          if (deployForm.node_name.trim() === payload.node_name) deployForm.node_name = ''
        }
        deployForm.ssh_password = ''
        deployForm.ssh_key = ''
        deployForm.cf_token = ''
      },
    })
  }

  const clusterUrlErr = computed(() => clusterUrlError(clusterForm.url))
  const clusterPwErr = computed(() => (clusterForm.password ? '' : t('请填写对方面板密码')))

  async function submitAddCluster() {
    if (busyKey.value || clusterBusy.value) return
    clusterAddError.value = ''
    clusterTouched.url = true
    clusterTouched.password = true
    const err = clusterUrlErr.value || clusterPwErr.value
    if (err) {
      showToast(err, false)
      return
    }
    const url = clusterForm.url.trim()
    openConfirmDialog({
      title: t('确认加入集群？'),
      message: t('加入后，两台服务器会双向互联，并将对方添加到服务端出站。'),
      confirmText: t('确认加入'),
      onConfirm: async () => {
        if (clusterForm.url.trim() !== url) return
        if (clusterBusy.value || busyKey.value) {
          clusterAddError.value = t('上一个操作还在进行，请稍候')
          return
        }
        const res = await runClusterTask(
          '/cluster/add',
          { url: clusterForm.url.trim(), password: clusterForm.password },
          'cluster-add',
          'add',
          { overlay: true }
        )
        clusterForm.password = ''
        clusterTouched.password = false
        if (res?.ok) {
          clusterForm.url = ''
          clusterTouched.url = false
        }
      },
    })
  }

  function removeClusterMember(m) {
    openConfirmDialog({
      title: t('移出集群'),
      message: t('确定把「{name}」移出集群？集群里所有面板都会删除和它的互联，它自己也会退出集群。', { name: m.name }),
      confirmText: t('确认移出'),
      tone: 'rose',
      onConfirm: () => runClusterTask('/cluster/remove', { id: m.id }, `cl-rm-${m.id}`, 'remove'),
    })
  }

  async function openClusterMember(m) {
    if (busyKey.value || clusterBusy.value) return
    const key = `cl-open-${m.id}`
    const win = window.open('', '_blank')
    if (win) {
      try { win.opener = null } catch {}
    }
    busyKey.value = key
    try {
      const { data, unauthorized } = await postForm('/cluster/open', { id: m.id }, { csrf: state.csrf, signal: timeoutSignal(20000) })
      if (unauthorized) {
        if (win && !win.closed) win.close()
        return
      }
      if (data && data.ok && data.url) {
        if (win && !win.closed) {
          win.location.replace(data.url)
        } else {
          window.open(data.url, '_blank', 'noopener')
        }
        return
      }
      if (win && !win.closed) win.close()
      showToast((data && data.msg) || t('打开面板失败'), false, data && data.detail)
    } catch (e) {
      if (win && !win.closed) win.close()
      showToast(formatFetchError(e), false)
    } finally {
      if (busyKey.value === key) busyKey.value = ''
    }
  }

  function upgradeClusterMember(m) {
    openConfirmDialog({
      title: t('更新成员面板'),
      message: t('确定让「{name}」自动更新面板与内核？更新期间对方会短暂重启（约 1 分钟）。', { name: m.name }),
      confirmText: t('确认更新'),
      tone: 'amber',
      onConfirm: () => postAction('/cluster/upgrade', { id: m.id }, `cl-up-${m.id}`),
    })
  }

  const listSep = computed(() => ({ zh: '、', fa: '، ' })[lang.value] || ', ')

  // Check. Also with no members: another panel may have added this one since the page was loaded.
  function syncCluster() {
    return runClusterTask('/cluster/sync', {}, 'cluster-sync', 'sync')
  }

  // Opening the cluster page checks once by itself (quietly, the button shows checking state), at most
  // every 30 minutes (1.45, was 30 s; remembered across reloads) and never while something else runs.
  const AUTO_CHECK_MS = 30 * 60 * 1000
  const AUTO_CHECK_KEY = 'clashgate_cluster_autocheck'
  function readLastAutoCheck() {
    try {
      return Number(localStorage.getItem(AUTO_CHECK_KEY)) || 0
    } catch {
      return 0
    }
  }
  let lastAutoCheck = readLastAutoCheck()
  function autoCheckCluster() {
    if (busyKey.value || clusterBusy.value || document.hidden) return null
    const now = Date.now()
    if (now - Math.max(lastAutoCheck, readLastAutoCheck()) < AUTO_CHECK_MS) return null
    lastAutoCheck = now
    try {
      localStorage.setItem(AUTO_CHECK_KEY, String(now))
    } catch {
      /* private mode: in-memory only */
    }
    return runClusterTask('/cluster/sync', { quiet: '1' }, 'cluster-sync', 'sync', { quiet: true })
  }

  // Retry on a member that failed (or whose links are incomplete).
  function retryClusterMember(m) {
    return runClusterTask('/cluster/retry', { id: m.id }, `cl-rt-${m.id}`, 'retry')
  }

  // Hide a pending-link entry; the next check tries that panel again.
  function dismissPending(p) {
    return postAction('/cluster/dismiss', { id: p.id }, `cl-dm-${p.id}`)
  }

  // Leave cluster stays clickable during check / retry (it takes over); only other operations block it.
  const leaveBlocked = computed(() => !!clusterBusy.value && !isPreemptable(clusterBusy.value))

  function leaveCluster() {
    openConfirmDialog({
      title: t('退出集群'),
      message: t('确定让本机退出集群？本机和所有成员之间的互联都会删除，其他成员之间的互联保持不变。'),
      confirmText: t('确认退出'),
      tone: 'rose',
      onConfirm: () => runClusterTask('/cluster/leave', {}, 'cluster-leave', 'leave', { preempt: true }),
    })
  }

  // One-click cluster config sync (overwrites selected members except certs & cluster links).
  const configSync = reactive({
    show: false,
    step: 'form', // 'form' | 'confirm' | 'result'
    busy: false,
    batchPassword: '',
    items: [], // [{ id, name, url, selected, password, status, msg, port_changes, warnings, busy }]
  })

  function openConfigSyncModal() {
    const members = (state.cluster && Array.isArray(state.cluster.members)) ? state.cluster.members.filter(m => m.product !== 'singgate') : []
    if (!members.length || busyKey.value || clusterBusy.value) return
    configSync.step = 'form'
    configSync.busy = false
    configSync.batchPassword = ''
    configSync.items = members.map((m) => ({
      id: m.id,
      name: m.name,
      url: m.url,
      selected: true,
      password: '',
      status: '',
      msg: '',
      port_changes: [],
      warnings: [],
      busy: false,
    }))
    configSync.show = true
  }

  function closeConfigSyncModal() {
    if (configSync.busy || configSync.items.some((x) => x.busy)) return
    configSync.show = false
    configSync.step = 'form'
    configSync.batchPassword = ''
    configSync.items = []
  }

  function applyBatchSyncPassword() {
    const pw = configSync.batchPassword
    if (!pw) return
    for (const it of configSync.items) {
      if (it.selected) it.password = pw
    }
  }

  function proceedConfigSyncConfirm() {
    const chosen = configSync.items.filter((x) => x.selected)
    if (!chosen.length) {
      showToast(t('请至少选择一个集群成员'), false)
      return
    }
    for (const it of chosen) {
      if (!it.password) {
        showToast(t('请输入「{name}」当前的面板密码', { name: it.name }), false)
        return
      }
    }
    configSync.step = 'confirm'
  }

  async function executeConfigSync() {
    if (configSync.busy) return
    const chosen = configSync.items.filter((x) => x.selected)
    if (!chosen.length) return
    configSync.busy = true
    try {
      const targets = chosen.map((x) => ({ id: x.id, password: x.password }))
      const { data, unauthorized } = await postForm(
        '/cluster/sync-config',
        { targets: JSON.stringify(targets) },
        { csrf: state.csrf, signal: timeoutSignal(120000) }
      )
      if (unauthorized) {
        configSync.busy = false
        closeConfigSyncModal()
        return
      }
      if (!data || !data.ok || !Array.isArray(data.results)) {
        showToast((data && data.msg) || t('同步配置失败'), false)
        configSync.step = 'form'
        return
      }
      const byId = new Map(data.results.map((r) => [r.id, r]))
      configSync.items = chosen.map((it) => {
        const r = byId.get(it.id) || { status: 'error', msg: t('同步配置失败'), port_changes: [], warnings: [] }
        return {
          ...it,
          password: '',
          status: r.status || 'error',
          msg: r.msg || '',
          port_changes: Array.isArray(r.port_changes) ? r.port_changes : [],
          warnings: Array.isArray(r.warnings) ? r.warnings : [],
          busy: false,
        }
      })
      configSync.batchPassword = ''
      configSync.step = 'result'
      const okCount = configSync.items.filter((x) => x.status === 'ok').length
      if (okCount > 0 && typeof refreshServerStateSilent === 'function') {
        refreshServerStateSilent()
      }
    } catch (e) {
      showToast(formatFetchError(e), false)
      configSync.step = 'form'
    } finally {
      configSync.busy = false
    }
  }

  async function retryConfigSyncMember(item) {
    if (!item || item.busy || item.status === 'ok') return
    if (!item.password) {
      showToast(t('请输入「{name}」当前的面板密码', { name: item.name }), false)
      return
    }
    item.busy = true
    try {
      const { data, unauthorized } = await postForm(
        '/cluster/sync-config',
        { targets: JSON.stringify([{ id: item.id, password: item.password }]) },
        { csrf: state.csrf, signal: timeoutSignal(60000) }
      )
      if (unauthorized) {
        item.busy = false
        closeConfigSyncModal()
        return
      }
      const r = (data && data.ok && Array.isArray(data.results) && data.results[0]) || null
      if (r && r.status === 'ok') {
        item.status = 'ok'
        item.msg = ''
        item.password = ''
        item.port_changes = Array.isArray(r.port_changes) ? r.port_changes : []
        item.warnings = Array.isArray(r.warnings) ? r.warnings : []
        if (typeof refreshServerStateSilent === 'function') refreshServerStateSilent()
      } else {
        item.password = ''
        item.status = (r && r.status) || 'error'
        item.msg = (r && r.msg) || (data && data.msg) || t('同步配置失败')
        showToast(item.msg, false)
      }
    } catch (e) {
      showToast(formatFetchError(e), false)
    } finally {
      item.busy = false
    }
  }

  // Read-only overview of inbound nodes on connected cluster members (cached across tab switches).
  const clusterNodes = ref([])
  const clusterNodesLoading = ref(false)
  const clusterNodesError = ref('')
  let clusterNodesSeq = 0
  const clusterMemberCount = computed(() => (
    state.cluster && Array.isArray(state.cluster.members) ? state.cluster.members.length : 0
  ))
  const clusterMemberSig = computed(() => (
    state.cluster && Array.isArray(state.cluster.members)
      ? state.cluster.members.map((m) => `${m.id || ''}:${m.url || ''}:${m.name || ''}:${m.ok !== false ? '1' : '0'}:${m.version || ''}`).join('|')
      : ''
  ))

  async function loadClusterNodes() {
    const seq = ++clusterNodesSeq
    if (!clusterMemberCount.value) {
      clusterNodes.value = []
      clusterNodesError.value = ''
      clusterNodesLoading.value = false
      return
    }
    clusterNodesLoading.value = true
    clusterNodesError.value = ''
    try {
      const { data, error, unauthorized } = await getJson('/api/cluster/nodes', { signal: timeoutSignal(25000) })
      if (unauthorized || seq !== clusterNodesSeq) return
      if (data && data.ok && Array.isArray(data.members)) {
        clusterNodes.value = data.members
        if (Array.isArray(data.cluster_client_nodes)) {
          state.cluster_client_nodes = data.cluster_client_nodes
        }
        if (data.client_nodes_changed && typeof refreshServerStateSilent === 'function') {
          refreshServerStateSilent()
        }
      } else {
        clusterNodesError.value = (data && data.msg) || (error && error.msg) || t('加载集群节点失败')
      }
    } catch {
      if (seq === clusterNodesSeq) clusterNodesError.value = t('加载集群节点失败')
    } finally {
      if (seq === clusterNodesSeq) clusterNodesLoading.value = false
    }
  }

  watch(clusterMemberSig, (sig, prev) => {
    if (!sig) {
      clusterNodesSeq += 1
      clusterNodes.value = []
      clusterNodesError.value = ''
      clusterNodesLoading.value = false
      return
    }
    if (sig !== prev && activeTab.value === 'nodes') {
      loadClusterNodes()
    }
  })

  const addedClusterNodeIds = computed(() => new Set((state.cluster_client_nodes || []).map((n) => n.id)))

  function isClusterNodeAdded(member, item) {
    if (!member || !item || !member.instance || !item.key) return false
    return addedClusterNodeIds.value.has(`${member.instance}:${item.key}`)
  }

  async function addClusterNodeToClient(member, item) {
    if (guardBusy()) return
    if (!member || !item || !member.instance || !item.key) return
    if (item.pending_reload || item.pending_delete) {
      showToast(t('该节点尚未在对方生效，请先在对方面板点「应用配置」后再添加'), false)
      return
    }
    if (!item.has_client_config && !item.single_config) {
      showToast(t('对方版本过低，请先将其升级至 v1.61 及以上后再添加节点到客户端配置'), false)
      return
    }
    const id = `${member.instance}:${item.key}`
    await postAction('/cluster/client-nodes/add', { instance: member.instance, node_key: item.key }, `cl-add-${id}`)
  }

  async function removeClusterNodeFromClient(memberOrEntry, item = null) {
    if (guardBusy()) return
    const id = item
      ? `${memberOrEntry.instance}:${item.key}`
      : String((memberOrEntry && memberOrEntry.id) || '')
    if (!id) return
    await postAction('/cluster/client-nodes/remove', { id }, `cl-del-${id}`)
  }

  return {
    nodeNameInput,
    nodeNameSaved,
    nodeNameLength,
    nodeNameOverLimit,
    nodeNameHint,
    saveNodeName,
    clusterAddMode,
    clusterForm,
    clusterAddError,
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
    clusterTask,
    clusterBusy,
    leaveBlocked,
    resumeClusterTaskIfRunning,
    dismissPending,
    retryClusterMember,
    autoCheckCluster,
    clusterNodes,
    clusterNodesLoading,
    clusterNodesError,
    clusterMemberCount,
    loadClusterNodes,
    addedClusterNodeIds,
    isClusterNodeAdded,
    addClusterNodeToClient,
    removeClusterNodeFromClient,
    configSync,
    openConfigSyncModal,
    closeConfigSyncModal,
    applyBatchSyncPassword,
    proceedConfigSyncConfirm,
    executeConfigSync,
    retryConfigSyncMember,
  }
}
