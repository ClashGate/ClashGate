// ClashGate panel skins. 'default' is the standard blue look, 'dark' its dark version (theme-dark.css), 'glass'
// frosted translucent cards (theme-glass.css, 1.46); the choice is kept in localStorage
// (per browser) and applied to <html data-theme> by an inline <head> script before first paint.
import { ref } from 'vue'

const KEY = 'clashgate_theme'
export const THEMES = ['default', 'dark', 'glass', 'christmas']

function isChristmasSeason(now = new Date()) {
  // Dec 22–28 (Christmas Day ±3 days): festive Easter egg default when no manual skin is saved.
  return now.getMonth() === 11 && now.getDate() >= 22 && now.getDate() <= 28
}

function detect() {
  const fallback = isChristmasSeason() ? 'christmas' : 'default'
  try {
    const v = window.localStorage.getItem(KEY) || ''
    return THEMES.includes(v) ? v : fallback
  } catch {
    return fallback
  }
}

function apply(v) {
  const el = document.documentElement
  if (v === 'default') delete el.dataset.theme
  else el.dataset.theme = v
}

export const theme = ref(detect())
apply(theme.value)

export function setTheme(v) {
  theme.value = THEMES.includes(v) ? v : 'default'
  try {
    // Store explicit 'default' too so opting out of the Christmas Easter egg persists during Dec 22–28.
    window.localStorage.setItem(KEY, theme.value)
  } catch {}
  apply(theme.value)
}
