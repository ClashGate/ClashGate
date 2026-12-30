// v-cg-dialog: on the panel of a modal (mounted when it opens, unmounted when it closes).
// Moves focus into the dialog ([data-autofocus] first, else the first control), keeps Tab inside it,
// and gives focus back to the control that opened it.
const FOCUSABLE = 'button:not([disabled], [tabindex="-1"]), [href]:not([tabindex="-1"]), input:not([disabled], [type="hidden"], [tabindex="-1"]), select:not([disabled], [tabindex="-1"]), textarea:not([disabled], [tabindex="-1"]), [tabindex]:not([tabindex="-1"])'
const dialogs = []
let previousOverflow = ''

function focusables(el) {
  return Array.from(el.querySelectorAll(FOCUSABLE)).filter((x) => x.offsetParent !== null || x === document.activeElement)
}

export const vCgDialog = {
  mounted(el) {
    if (!dialogs.length) {
      previousOverflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
    }
    dialogs.push(el)
    el.__cgPrev = document.activeElement
    const first = el.querySelector('[data-autofocus]') || focusables(el)[0] || el
    try { first.focus({ preventScroll: true }) } catch { first.focus() }
    el.__cgTrap = (ev) => {
      if (ev.key !== 'Tab' || dialogs.at(-1) !== el) return
      const list = focusables(el)
      if (!list.length) { ev.preventDefault(); return }
      const head = list[0]
      const tail = list[list.length - 1]
      const inside = el.contains(document.activeElement)
      if (ev.shiftKey && (document.activeElement === head || !inside)) {
        ev.preventDefault(); tail.focus()
      } else if (!ev.shiftKey && (document.activeElement === tail || !inside)) {
        ev.preventDefault(); head.focus()
      }
    }
    document.addEventListener('keydown', el.__cgTrap)
  },
  unmounted(el) {
    document.removeEventListener('keydown', el.__cgTrap)
    const index = dialogs.indexOf(el)
    if (index !== -1) dialogs.splice(index, 1)
    if (!dialogs.length) document.body.style.overflow = previousOverflow
    const prev = el.__cgPrev
    el.__cgPrev = null
    if (prev && typeof prev.focus === 'function' && document.contains(prev)) {
      try { prev.focus({ preventScroll: true }) } catch { prev.focus() }
    }
  },
}
