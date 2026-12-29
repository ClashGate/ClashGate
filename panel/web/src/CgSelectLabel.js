import { h } from 'vue'

// The native picker mirrors its selected option here. A real element lets long
// labels shrink and ellipsize without moving the arrow or widening the page.
export function CgSelectLabel() {
  if (!('HTMLSelectedContentElement' in window)) return null
  return h('button', { type: 'button', tabindex: -1 }, [h('selectedcontent')])
}
