// One Tab stop per group; arrow keys select the next available option.
function radios(el) {
  return Array.from(el.querySelectorAll('[role="radio"]')).filter((item) => !item.disabled)
}

function syncTabStops(el) {
  const items = radios(el)
  const selected = items.find((item) => item.getAttribute('aria-checked') === 'true') || items[0]
  for (const item of el.querySelectorAll('[role="radio"]')) {
    item.tabIndex = item === selected ? 0 : -1
  }
}

export const vCgRadioGroup = {
  mounted(el) {
    syncTabStops(el)
    el.__cgRadioKey = (event) => {
      const items = radios(el)
      const index = items.indexOf(event.target)
      if (index < 0 || event.altKey || event.ctrlKey || event.metaKey) return
      const rtl = getComputedStyle(el).direction === 'rtl'
      let next
      switch (event.key) {
        case 'ArrowRight': next = index + (rtl ? -1 : 1); break
        case 'ArrowLeft': next = index + (rtl ? 1 : -1); break
        case 'ArrowDown': next = index + 1; break
        case 'ArrowUp': next = index - 1; break
        case 'Home': next = 0; break
        case 'End': next = items.length - 1; break
        default: return
      }
      event.preventDefault()
      const item = items[(next + items.length) % items.length]
      item.focus()
      item.click()
    }
    el.addEventListener('keydown', el.__cgRadioKey)
  },
  updated: syncTabStops,
  unmounted(el) {
    el.removeEventListener('keydown', el.__cgRadioKey)
    delete el.__cgRadioKey
  },
}
