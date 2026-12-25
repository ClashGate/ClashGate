// Panel state and actions for the home page inbound list and add-node form.
// Split out of usePanel.js: `p` carries the shared state and helpers usePanel creates first.
import { ref, reactive, computed, watch } from 'vue'
import { t } from '../i18n.js'

export function useInbounds(p) {
  const { activeTab, busyKey, guardBusy, openConfirmDialog, postAction, state } = p

  // 1.44, custom server: the options the safe defaults lock, as optional fields of the add-node form.
  // Blank = the default (random secret, default cipher ...), so nothing changes for users who skip
  // them. Sent as adv_<key>; the server reads them only in custom server mode.
  const PW = { key: 'password', desc: '密码' }
  const USER = { key: 'username', desc: '用户名' }
  const ADV_FIELDS = {
    'vless-reality': [
      { key: 'uuid', desc: 'UUID', wide: true },
      { key: 'short_id', desc: 'Short ID' },
      { key: 'vless_enc', desc: '量子加密', options: [{ value: '', desc: '开启（默认）' }, { value: 'off', desc: '关闭' }] },
      { key: 'reality_key', desc: 'Reality 私钥', wide: true },
    ],
    'vless-enc': [{ key: 'uuid', desc: 'UUID', wide: true }],
    // 1.45: plain options; blank host = this server's domain, blank path = random
    'vless-xhttp': [
      { key: 'host', desc: 'Host' },
      { key: 'path', desc: '路径' },
      {
        key: 'mode',
        desc: 'XHTTP 模式',
        options: [{ value: '', desc: 'auto（默认）' }].concat(
          ['stream-one', 'stream-up', 'packet-up'].map((v) => ({ value: v, desc: v }))
        ),
      },
      { key: 'vless_enc', desc: '量子加密', options: [{ value: '', desc: '开启（默认）' }, { value: 'off', desc: '关闭' }] },
      { key: 'uuid', desc: 'UUID', wide: true },
    ],
    hysteria2: [
      { ...PW, wide: true },
      { key: 'obfs', desc: '混淆', options: [{ value: '', desc: '关闭（默认）' }, { value: 'salamander', desc: 'Salamander' }] },
      { key: 'obfs_password', desc: '混淆密码' },
    ],
    shadowsocks: [
      {
        key: 'cipher',
        desc: '加密方式',
        wide: true,
        options: [{ value: '', desc: 'aes-256-gcm（默认）' }].concat(
          ['aes-128-gcm', 'chacha20-ietf-poly1305', 'xchacha20-ietf-poly1305',
            '2022-blake3-aes-128-gcm', '2022-blake3-aes-256-gcm', '2022-blake3-chacha20-poly1305'].map((v) => ({ value: v, desc: v }))
        ),
      },
      { ...PW, wide: true },
    ],
    snell: [{ key: 'psk', desc: 'PSK', wide: true }],
    anytls: [USER, PW],
    shadowquic: [USER, PW],
    naive: [USER, PW],
    sudoku: [
      { key: 'conns', desc: '连接池大小', min: 1, max: 64, step: 1 },
      { key: 'padding_rate', desc: '填充率', min: 0, max: 1, step: 'any' },
      { key: 'table', desc: '表格类型', options: [{ value: '', desc: '随机选择' }, { value: 'prefer_ascii', desc: 'prefer_ascii' }, { value: 'prefer_entropy', desc: 'prefer_entropy' }] },
      { key: 'fallback', desc: '回落地址' },
      { key: 'httpmask_host', desc: 'HTTPMask Host', wide: true },
    ],
    tuic: [{ key: 'uuid', desc: 'UUID', wide: true }, { ...PW, wide: true }],
    trusttunnel: [USER, PW],
    mieru: [USER, PW],
    http: [USER, PW],
    socks: [USER, PW],
  }

  const PROTOCOLS = [
    { value: 'vless-reality', label: 'VLESS Reality', defaultName: 'VlessReality', desc: '免证书，伪装真实 HTTPS 流量' },
    { value: 'vless-enc', label: 'VLESS Encryption', defaultName: 'VlessEnc', desc: '免证书 TCP，内置后量子加密' },
    // 1.45: listed only with the custom server mode on (customOnly)
    { value: 'vless-xhttp', label: 'VLESS XHTTP', defaultName: 'VlessXhttp', desc: 'XHTTP 传输，内置后量子加密，支持 CDN', customOnly: true },
    { value: 'hysteria2', label: 'Hysteria2', defaultName: 'Hysteria2', desc: '高速 QUIC / UDP 协议，需证书' },
    { value: 'shadowsocks', label: 'Shadowsocks', defaultName: 'Shadowsocks', desc: '轻量兼容协议，默认 aes-256-gcm' },
    { value: 'snell', label: 'Snell V6', defaultName: 'SnellV6', desc: '轻量私有协议，内置 PSK 流量整形' },
    { value: 'anytls', label: 'AnyTLS', defaultName: 'AnyTLS', desc: '随机填充与指纹伪装 TLS 协议，需证书' },
    { value: 'shadowquic', label: 'ShadowQUIC', defaultName: 'ShadowQUIC', desc: '免证书 QUIC 协议，内置 JLS 伪装' },
    { value: 'naive', label: 'NaiveProxy', defaultName: 'NaiveProxy', desc: 'HTTPS 代理，支持 UDP over TCP，需证书' },
    { value: 'sudoku', label: 'Sudoku v2', defaultName: 'Sudoku', desc: '数独流量变换抗审查协议' },
    { value: 'tuic', label: 'TUIC', defaultName: 'TUIC', desc: '低延迟 QUIC 协议，需证书' },
    { value: 'trusttunnel', label: 'TrustTunnel', defaultName: 'TrustTunnel', desc: 'HTTP/2 与 HTTP/3 隐蔽隧道，需证书' },
    { value: 'mieru', label: 'Mieru', defaultName: 'Mieru', desc: '抗 DPI 流量混淆协议' },
    { value: 'http', label: 'HTTP', defaultName: 'HTTP', desc: '通用 HTTP / HTTPS 代理' },
    { value: 'socks', label: 'SOCKS5', defaultName: 'SOCKS5', desc: '通用 SOCKS5 代理，支持 UDP' },
  ]

  // A select shows blank until its model matches an option: start every select on its '' (default) option.
  // '' is never sent (see submitAddInbound), so the server still applies its default.
  function advDefaults(kind) {
    return Object.fromEntries((ADV_FIELDS[kind] || []).filter((f) => f.options).map((f) => [f.key, '']))
  }

  const DEFAULT_NAMES = Object.fromEntries(PROTOCOLS.map((p) => [p.value, p.defaultName]))
  const PROTOCOL_MAP = Object.fromEntries(PROTOCOLS.map((p) => [p.value, p]))

  const inboundForm = reactive({
    kind: 'vless-reality',
    name: 'VlessReality',
    port: '',
    tuic_cc: 'bbr',
    tt_cc: 'bbr',
    mieru_transport: 'TCP',
    naive_protocol: 'https',
    sudoku_udp_mode: 'on',
    sudoku_httpmask: '0',
    // 1.45: TLS on by default when there is a certificate (else the password goes over the wire in clear)
    http_tls: state.certs_present ? '1' : '0',
    socks_tls: state.certs_present ? '1' : '0',
    sni: '',
    adv: advDefaults('vless-reality'),
  })

  const visibleFields = computed(() => (ADV_FIELDS[inboundForm.kind] || []).filter((f) => {
    if (f.key === 'httpmask_host') return inboundForm.sudoku_udp_mode !== 'force' && inboundForm.sudoku_httpmask === '1'
    if (f.key === 'fallback') return inboundForm.sudoku_udp_mode !== 'force'
    return true
  }))
  watch(() => inboundForm.sudoku_udp_mode, (mode) => {
    if (mode === 'force') inboundForm.sudoku_httpmask = '0'
  })

  const currentProtocol = computed(() => PROTOCOL_MAP[inboundForm.kind] || PROTOCOLS[0])
  const currentDefaultName = computed(() => DEFAULT_NAMES[inboundForm.kind] || 'VlessReality')
  // Protocols that show one extra option field (SNI or a select) in the add-node form.
  const PROTOCOL_HAS_OPTION = new Set(['vless-reality', 'shadowquic', 'tuic', 'trusttunnel', 'mieru', 'naive', 'sudoku', 'http', 'socks'])
  const sniEditable = computed(() =>
    inboundForm.kind === 'vless-reality' || inboundForm.kind === 'shadowquic'
  )

  watch(
    () => inboundForm.kind,
    (newKind, oldKind) => {
      const oldDefault = DEFAULT_NAMES[oldKind] || ''
      const newDefault = DEFAULT_NAMES[newKind] || newKind
      if (!inboundForm.name.trim() || inboundForm.name.trim() === oldDefault) {
        inboundForm.name = newDefault
      }
      inboundForm.adv = advDefaults(newKind)   // the optional fields belong to one protocol
    }
  )

  watch(
    () => state.certs_present,
    (has) => {
      inboundForm.http_tls = has ? '1' : '0'
      inboundForm.socks_tls = has ? '1' : '0'
    }
  )

  // A custom-only protocol (VLESS XHTTP) leaves the form when the custom server mode is turned off.
  watch(
    () => state.custom_server_enabled,
    (on) => {
      if (!on && (PROTOCOL_MAP[inboundForm.kind] || {}).customOnly) inboundForm.kind = 'vless-reality'
    }
  )

  const showAddInboundModal = ref(false)
  function openAddInboundModal() {
    showAddInboundModal.value = true
  }
  function closeAddInboundModal() {
    if (busyKey.value === 'add-inbound') return
    showAddInboundModal.value = false
  }
  watch(activeTab, () => {
    showAddInboundModal.value = false
  })

  let pendingAddReqId = ''
  watch(
    () => [inboundForm.kind, inboundForm.name, inboundForm.port, inboundForm.naive_protocol,
      inboundForm.sudoku_udp_mode, inboundForm.sudoku_httpmask, ...Object.values(inboundForm.adv)],
    () => { pendingAddReqId = '' }
  )

  async function submitAddInbound() {
    if (guardBusy()) return
    if (!pendingAddReqId) {
      pendingAddReqId = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
    }
    const payload = {
      kind: inboundForm.kind,
      name: inboundForm.name.trim() || currentDefaultName.value,
      port: inboundForm.port.trim(),
      tuic_cc: inboundForm.tuic_cc,
      tt_cc: inboundForm.tt_cc,
      mieru_transport: inboundForm.mieru_transport,
      http_tls: inboundForm.http_tls,
      socks_tls: inboundForm.socks_tls,
      sni: sniEditable.value ? inboundForm.sni.trim() : '',
      req_id: pendingAddReqId,
    }
    if (inboundForm.kind === 'naive') payload.naive_protocol = inboundForm.naive_protocol
    if (inboundForm.kind === 'sudoku') {
      payload.sudoku_udp_mode = inboundForm.sudoku_udp_mode
      payload.sudoku_httpmask = inboundForm.sudoku_httpmask
    }
    if (state.custom_server_enabled) {
      for (const f of visibleFields.value) {
        const v = String(inboundForm.adv[f.key] ?? '').trim()
        if (v) payload['adv_' + f.key] = v
      }
    }
    const res = await postAction('/inbounds/add', payload, 'add-inbound')
    // No answer (timeout / dropped connection): keep the id so a retry is not added twice.
    if (res) pendingAddReqId = ''
    if (res && res.ok) {
      inboundForm.port = ''
      inboundForm.sni = ''
      inboundForm.adv = advDefaults(inboundForm.kind)
      inboundForm.name = currentDefaultName.value
      showAddInboundModal.value = false
    }
  }

  function resetInboundPassword(item) {
    if (!item || !item.reset_url) return
    openConfirmDialog({
      title: t('重置密码'),
      message: t('确定重置节点「{name}」的密码？点顶部「应用配置」后生效，客户端需要重新更新订阅。', { name: item.name }),
      confirmText: t('确认重置'),
      tone: 'amber',
      onConfirm: () => postAction(item.reset_url, {}, `rst-${item.key}`),
    })
  }

  function deleteInbound(item) {
    if (!item || !item.delete_url) return
    openConfirmDialog({
      title: t('删除节点'),
      message: t('确定删除节点「{name}」？点顶部「应用配置」后生效。', { name: item.name }),
      confirmText: t('确认删除'),
      tone: 'rose',
      onConfirm: () => postAction(item.delete_url, {}, `del-${item.key}`),
    })
  }

  return {
    ADV_FIELDS, visibleFields,
    PROTOCOLS,
    DEFAULT_NAMES,
    PROTOCOL_MAP,
    inboundForm,
    showAddInboundModal,
    openAddInboundModal,
    closeAddInboundModal,
    currentProtocol,
    currentDefaultName,
    PROTOCOL_HAS_OPTION,
    sniEditable,
    pendingAddReqId,
    submitAddInbound,
    resetInboundPassword,
    deleteInbound,
  }
}
