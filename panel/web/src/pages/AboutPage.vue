<script setup>
// 1.44: About — version, the latest important changes (short), and the projects ClashGate is built on.
import { t } from '../i18n.js'
import { usePanel } from '../composables/usePanel.js'
import CgIcon from '../CgIcon.vue'

const { state, selectTab } = usePanel()

// Newest first; one line each. The current version is marked.
const CHANGELOG = [
  { v: '1.66', desc: '新增 SingGate 双向对接、免登录和兼容节点导入，关于页新增友链' },
  { v: '1.65', desc: '修复备份恢复、SSH 部署与集群配置同步的提示在英文、俄文、波斯文界面下仍显示中文的问题；备份不再包含本机的集群身份，恢复到其他服务器不会顶替原服务器；SSH 部署会记住并校验服务器的主机密钥' },
  { v: '1.64', desc: '新增集群配置一键同步（二次确认、逐机密码校验与节点端口冲突自动解决）；优化集群页面布局，修改密码恢复仅修改本机；移除首页状态栏待应用卡片（固定三列，有草稿时下方直接提示）；精简首页服务器信息卡片与设置页文案' },
  { v: '1.63', desc: '集群成员支持一键免密打开面板（退群自动失效）；新增通过 SSH 一键部署新 VPS 并同步配置加入集群（支持证书智能推荐与 Cloudflare 自动解析）；首页新增服务器信息卡片，优化顶部状态栏卡片 UI' },
  { v: '1.62', desc: '已加入客户端的集群节点在对方退群或删节点后自动清理（离线成员仍保留）；备份与恢复不再包含 HTTPS 证书并兼容旧备份；新增隐私优先的服务端匿名统计（TelemetryDeck，不含敏感信息，可在设置页一键关闭）' },
  { v: '1.61', desc: '集群成员节点支持一键复制配置与添加到本机客户端订阅（支持自动同步最新凭证与随时移出）；修复升级 1.60 后集群缓存旧版本导致节点不可见，以及备份回滚、IPv6 证书、弹框层级与深色/玻璃/圣诞主题等多处问题' },
  { v: '1.60', desc: '新增内置 MCP 接口（50 个工具，含服务端/客户端分流）、一键备份恢复、添加节点弹框与单节点流量统计；节点页只读展示集群成员节点（低于 1.60 提示版本过低）；集群成员支持一键远程更新，设置页卡片高度统一' },
  { v: '1.59', desc: '修复 1.58 懒加载分包缺少 type="module" 导致的白屏问题，并拆分共享分包避免切换页面时重复挂载入口' },
]

// Bundled under /assets: the page's CSP only loads images from this panel.
const REPO_URL = 'https://github.com/ClashGate/ClashGate'

const CREDITS = [
  {
    name: 'mihomo',
    logo: '/assets/mihomo.png',   // MetaCubeX's own logo (its GitHub organisation picture)
    repo: 'MetaCubeX/mihomo',
    url: 'https://github.com/MetaCubeX/mihomo',
    desc: 'ClashGate 的代理内核：入站、出站、分流和集群互联都由它运行',
  },
  {
    name: 'Xray',
    logo: '/assets/xray.png',     // XTLS's own logo (its GitHub organisation picture)
    repo: 'XTLS/Xray-core',
    url: 'https://github.com/XTLS/Xray-core',
    desc: 'VLESS、Reality 与 XTLS Vision 等协议的开创者',
  },
]
</script>

<template>
<div id="about-page" class="cg-about space-y-4">
  <section class="cg-about-hero cg-surface rounded-2xl p-6 sm:p-8">
    <div class="flex items-center gap-4 sm:gap-5">
      <img src="/assets/logo.png" alt="" class="cg-about-logo" />
      <div class="min-w-0">
        <h2 class="text-xl sm:text-2xl font-bold text-slate-900 tracking-tight">ClashGate</h2>
        <p class="text-sm text-slate-600 mt-1">{{ t('面向新手的一键 Mihomo 代理服务端') }}</p>
        <div class="flex flex-wrap items-center gap-2 mt-3">
          <span class="cg-about-pill is-main" dir="ltr">v{{ state.version }}</span>
          <span v-if="state.mihomo_version" class="cg-about-pill" dir="ltr">mihomo {{ state.mihomo_version }}</span>
          <!-- 1.46: the project's own repository -->
          <a id="about-github" :href="REPO_URL" target="_blank" rel="noopener noreferrer" class="cg-about-pill is-link" dir="ltr">
            <svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor" aria-hidden="true"><path d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z" /></svg>
            GitHub
            <CgIcon name="external" :size="12" class="cg-credit-go" />
          </a>
        </div>
      </div>
    </div>
    <button type="button" class="cg-about-back" @click="selectTab('settings')">
      <CgIcon name="chevron" :size="14" class="rotate-180 rtl:rotate-0" />{{ t('返回设置') }}
    </button>
  </section>

  <div class="grid grid-cols-1 lg:grid-cols-5 gap-4 items-start">
    <section class="cg-surface rounded-2xl p-5 sm:p-6 lg:col-span-3">
      <h3 class="text-base font-bold text-slate-900 tracking-tight">{{ t('更新日志') }}</h3>
      <p class="text-xs text-slate-500 mt-1">{{ t('最近的重要更新') }}</p>
      <ol class="cg-timeline mt-5">
        <li v-for="(c, i) in CHANGELOG" :key="c.v" class="cg-timeline-item" :class="{ 'is-current': c.v === state.version || (i === 0 && !CHANGELOG.some((x) => x.v === state.version)) }">
          <span class="cg-timeline-dot" aria-hidden="true"></span>
          <div class="flex items-center gap-2">
            <span class="cg-timeline-ver" dir="ltr">v{{ c.v }}</span>
            <span v-if="c.v === state.version" class="cg-about-tag">{{ t('当前版本') }}</span>
          </div>
          <p class="text-sm text-slate-700 leading-relaxed mt-1">{{ t(c.desc) }}</p>
        </li>
      </ol>
    </section>

    <div class="space-y-4 lg:col-span-2">
    <section id="about-friends" class="cg-surface rounded-2xl p-5 sm:p-6">
      <h3 class="text-base font-bold text-slate-900 tracking-tight">{{ t('友链') }}</h3>
      <a href="https://github.com/ClashGate/SingGate" target="_blank" rel="noopener noreferrer" class="cg-credit mt-4">
        <CgIcon name="external" :size="18" class="cg-credit-go" />
        <span class="min-w-0 flex-1">
          <span class="block text-sm font-bold text-slate-900">SingGate</span>
          <span class="block text-xs text-slate-500 font-mono" dir="ltr">github.com/ClashGate/SingGate</span>
        </span>
      </a>
    </section>

    <section class="cg-surface rounded-2xl p-5 sm:p-6">
      <h3 class="text-base font-bold text-slate-900 tracking-tight">{{ t('鸣谢') }}</h3>
      <p class="text-xs text-slate-500 mt-1">{{ t('ClashGate 建立在这些开源项目之上') }}</p>
      <div class="mt-5 space-y-3">
        <a
          v-for="p in CREDITS"
          :key="p.name"
          :href="p.url"
          target="_blank"
          rel="noopener noreferrer"
          class="cg-credit"
        >
          <img :src="p.logo" alt="" width="40" height="40" loading="lazy" class="cg-credit-mark" />
          <span class="min-w-0 flex-1">
            <span class="flex items-center gap-1.5">
              <span class="text-sm font-bold text-slate-900">{{ p.name }}</span>
              <CgIcon name="external" :size="13" class="cg-credit-go" />
            </span>
            <span class="block text-xs text-slate-500 font-mono mt-0.5" dir="ltr">github.com/{{ p.repo }}</span>
            <span class="block text-xs text-slate-600 leading-relaxed mt-1.5">{{ t(p.desc) }}</span>
          </span>
        </a>
      </div>
    </section>
    </div>
  </div>
</div>
</template>
