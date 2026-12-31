<script setup>
// 1.44: About — version, the latest important changes (short), and the projects ClashGate is built on.
import { t } from '../i18n.js'
import { usePanel } from '../composables/usePanel.js'
import CgIcon from '../CgIcon.vue'

const { state, selectTab } = usePanel()

// Newest first; one line each. The current version is marked.
const CHANGELOG = [
  { v: '1.94', desc: '统一证书公钥校验并补齐闭环测试，修复 SSH 部署 Python 兼容与国际化域名、自定义 Trojan 解析及证书后台锁阻塞问题' },
  { v: '1.93', desc: '首页新增运行状态波纹、实时下行速度和趋势图，版本卡片只显示面板版本与更新通道，并加入动态渐变背景' },
  { v: '1.92', desc: '升级后自动检查证书并恢复已暂停的自动续期，简化加入集群的确认提示，保留失败原因' },
  { v: '1.91', desc: '修复证书部署失败仍显示续期成功的问题，写入失败时恢复原私钥，恢复证书时重新校验' },
  { v: '1.90', desc: '紧急修复 certctl.sh 证书与私钥公钥校验因重定向 /dev/null 导致必报不匹配的问题' },
  { v: '1.89', desc: '关于页 SingGate 图标改为代码内联 SVG 实现并补全后端 SVG 静态资源 MIME 类型，修复图片不显示问题' },
  { v: '1.88', desc: '更新 SingGate 新版黑胶图标，为首页顶部三张状态卡片增加错峰入场、状态脉冲与悬停微动效' },
  { v: '1.87', desc: '美化首页卡片排版与状态栏视觉细节，关于页友链补齐 SingGate 官方图标' },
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
      <a href="https://github.com/ClashGate/SingGate" target="_blank" rel="noopener noreferrer" class="cg-credit mt-4 items-center">
        <svg viewBox="0 0 64 64" width="40" height="40" aria-hidden="true" class="cg-credit-mark cg-credit-mark-svg">
          <defs>
            <linearGradient id="cg-sg-vinyl" x1=".15" y1=".05" x2=".85" y2=".95">
              <stop stop-color="#283852" />
              <stop offset=".48" stop-color="#151f30" />
              <stop offset="1" stop-color="#0d1320" />
            </linearGradient>
            <linearGradient id="cg-sg-label" x1=".15" y1=".1" x2=".85" y2=".9">
              <stop stop-color="#5ca7ff" />
              <stop offset=".52" stop-color="#2575ec" />
              <stop offset="1" stop-color="#1557c0" />
            </linearGradient>
            <linearGradient id="cg-sg-sheen" x1=".1" y1=".9" x2=".9" y2=".1">
              <stop stop-color="#e0f2fe" stop-opacity=".35" />
              <stop offset=".5" stop-color="#ffffff" stop-opacity=".95" />
              <stop offset="1" stop-color="#bae6fd" stop-opacity=".45" />
            </linearGradient>
          </defs>
          <circle cx="32" cy="32" r="30.5" fill="url(#cg-sg-vinyl)" stroke="#94a3b8" stroke-opacity=".36" stroke-width="1" />
          <circle cx="32" cy="32" r="25" fill="none" stroke="#93c5fd" stroke-opacity=".13" stroke-width=".9" />
          <circle cx="32" cy="32" r="19" fill="none" stroke="#93c5fd" stroke-opacity=".1" stroke-width=".9" />
          <path d="M13.5 32a18.5 18.5 0 0 1 18.5-18.5" fill="none" stroke="url(#cg-sg-sheen)" stroke-width="3.4" stroke-linecap="round" />
          <path d="M50.5 32a18.5 18.5 0 0 1-18.5 18.5" fill="none" stroke="#93c5fd" stroke-opacity=".28" stroke-width="2.4" stroke-linecap="round" />
          <circle cx="32" cy="32" r="10.5" fill="url(#cg-sg-label)" stroke="#bfdbfe" stroke-opacity=".45" stroke-width=".8" />
          <circle cx="32" cy="32" r="3.2" fill="#f8fafc" stroke="#0f172a" stroke-opacity=".28" stroke-width=".8" />
        </svg>
        <span class="min-w-0 flex-1">
          <span class="flex items-center gap-1.5">
            <span class="text-sm font-bold text-slate-900">SingGate</span>
            <CgIcon name="external" :size="13" class="cg-credit-go" />
          </span>
          <span class="block text-xs text-slate-500 font-mono mt-0.5" dir="ltr">github.com/ClashGate/SingGate</span>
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
