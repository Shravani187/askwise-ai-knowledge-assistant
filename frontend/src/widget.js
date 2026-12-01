// Embeddable widget: <script src="https://HOST/widget.js" data-workspace="slug" defer></script>
// Renders inside a shadow root so the host site's CSS can't break it (and ours can't leak out).
import { createApi } from './api.js'
import { mountChat } from './chat.js'
import css from './styles/widget.scss?inline'

const script = document.currentScript
const slug = script?.dataset.workspace
const base = script ? new URL(script.src).origin : ''

if (slug) {
  const host = document.createElement('div')
  host.id = 'askwise-widget'
  document.body.append(host)
  const root = host.attachShadow({ mode: 'open' })
  root.innerHTML = `<style>${css}</style>
    <button class="aw-launch" aria-expanded="false" aria-label="Chat with us"><svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path fill="#04121a" d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm3 6.5a1.5 1.5 0 1 0 0 .01zm5 0a1.5 1.5 0 1 0 0 .01zm5 0a1.5 1.5 0 1 0 0 .01z"/></svg></button>
    <div class="aw-panel" hidden></div>`
  const launch = root.querySelector('.aw-launch')
  const panel = root.querySelector('.aw-panel')
  let mounted = false
  launch.onclick = () => {
    panel.hidden = !panel.hidden
    launch.setAttribute('aria-expanded', String(!panel.hidden))
    if (!mounted) mountChat(panel, { api: createApi(base), slug, suggestions: ['What do you offer?', 'Opening hours?', 'Book an appointment'] }), (mounted = true)
    if (!panel.hidden) panel.querySelector('input')?.focus()
  }
}
