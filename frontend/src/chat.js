// Reusable chat panel: used on the landing page demo, the dashboard "Test" tab and the embeddable widget.
import { escapeHtml, renderAnswer } from './render.js'

const SUGGESTIONS = ['How much is teeth whitening?', 'Are you open on Sunday?', 'Do you take insurance?', 'Book a check-up']

export function mountChat(root, { api, slug, suggestions = SUGGESTIONS, title = 'Assistant' }) {
  const key = `askwise_session_${slug}`
  root.classList.add('aw-chat')
  root.innerHTML = `
    <header class="aw-head"><span class="aw-dot" aria-hidden="true"></span><div><strong class="aw-title">${escapeHtml(title)}</strong><small class="aw-status">Online · answers from the business's own documents</small></div></header>
    <div class="aw-log" role="log" aria-live="polite" aria-label="Conversation"></div>
    <div class="aw-suggest"></div>
    <form class="aw-form"><label class="sr-only" for="aw-in-${slug}">Your message</label>
      <input id="aw-in-${slug}" name="q" autocomplete="off" maxlength="1000" placeholder="Ask about services, prices, hours…" required>
      <button type="submit" aria-label="Send">➤</button></form>`
  const log = root.querySelector('.aw-log')
  const form = root.querySelector('.aw-form')
  const input = form.q
  const suggest = root.querySelector('.aw-suggest')

  const add = (role, html) => {
    const el = document.createElement('div')
    el.className = `aw-msg aw-${role}`
    el.innerHTML = html
    log.append(el)
    log.scrollTop = log.scrollHeight
    return el
  }

  function sources(citations) {
    if (!citations?.length) return ''
    return `<details class="aw-sources"><summary>${citations.length} source${citations.length > 1 ? 's' : ''}</summary><ol>${citations
      .map((c) => `<li><b>${escapeHtml(c.source)}${c.page ? `, p.${c.page}` : ''}</b><span>${escapeHtml(c.snippet)}…</span></li>`)
      .join('')}</ol></details>`
  }

  async function bookingForm(el) {
    const today = new Date()
    const days = [...Array(10)].map((_, i) => new Date(today.getFullYear(), today.getMonth(), today.getDate() + i + 1)).filter((d) => d.getDay() !== 0)
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    const f = document.createElement('form')
    f.className = 'aw-book'
    f.innerHTML = `<label>Service<input name="service" required value="Check-up"></label>
      <label>Day<select name="day">${days.map((d) => `<option value="${iso(d)}">${d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })}</option>`).join('')}</select></label>
      <label>Time<select name="time" required></select></label>
      <label>Name<input name="name" required minlength="2" autocomplete="name"></label>
      <label>Phone or email<input name="contact" required minlength="5" autocomplete="email"></label>
      <button>Confirm booking</button><p class="aw-err" role="alert"></p>`
    el.append(f)
    const loadSlots = async () => {
      const { slots } = await api.req(`/api/slots/${slug}?day=${f.day.value}`)
      f.time.innerHTML = slots.length ? slots.map((s) => `<option>${s}</option>`).join('') : '<option value="">Fully booked</option>'
    }
    f.day.onchange = loadSlots
    await loadSlots().catch(() => {})
    f.onsubmit = async (e) => {
      e.preventDefault()
      try {
        const b = await api.req(`/api/book/${slug}`, { method: 'POST', body: { name: f.name.value, contact: f.contact.value, service: f.service.value, start: `${f.day.value}T${f.time.value}` } })
        f.replaceWith(Object.assign(document.createElement('p'), { className: 'aw-ok', textContent: `Booked: ${b.service} on ${new Date(b.start).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}. See you then!` }))
      } catch (err) {
        f.querySelector('.aw-err').textContent = err.message
        loadSlots().catch(() => {})
      }
    }
  }

  async function send(text) {
    suggest.hidden = true
    add('user', `<p>${escapeHtml(text)}</p>`)
    const typing = add('bot', '<span class="aw-typing" aria-label="Assistant is typing"><i></i><i></i><i></i></span>')
    form.querySelector('button').disabled = true
    try {
      const r = await api.req(`/api/chat/${slug}`, { method: 'POST', body: { message: text, session_id: localStorage.getItem(key) } })
      localStorage.setItem(key, r.session_id)
      typing.innerHTML = renderAnswer(r.answer) + sources(r.citations)
      typing.dataset.mode = r.mode
      if (r.mode === 'booking' && !r.booking) await bookingForm(typing)
    } catch (err) {
      typing.innerHTML = `<p class="aw-err">${escapeHtml(err.message)}</p>`
    } finally {
      form.querySelector('button').disabled = false
      log.scrollTop = log.scrollHeight
    }
  }

  form.onsubmit = (e) => {
    e.preventDefault()
    const text = input.value.trim()
    if (text) send(text), (input.value = '')
  }
  suggest.innerHTML = suggestions.map((s) => `<button type="button">${escapeHtml(s)}</button>`).join('')
  suggest.onclick = (e) => e.target.matches('button') && send(e.target.textContent)

  api.req(`/api/public/${slug}`).then((info) => {
    root.querySelector('.aw-title').textContent = info.name
    add('bot', renderAnswer(info.greeting))
    if (!info.ai) root.querySelector('.aw-status').textContent = 'Demo mode · shows cited excerpts (AI key not configured)'
  }).catch(() => add('bot', '<p class="aw-err">This assistant is unavailable right now.</p>'))

  return { send }
}
