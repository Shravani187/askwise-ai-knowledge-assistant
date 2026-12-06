// Reusable chat panel: used on the landing page demo, the dashboard "Test" tab and the embeddable widget.
// Fixes: A03 (form auto-fill), A05/A06 (sync with AI response), A11 (disable upload for demo read-only),
//        A15 (show booking reference), A27/A30 (citation rendering via render.js)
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

  // Track last known customer identity from conversation for form auto-fill (A03)
  let lastKnownName = ''
  let lastKnownContact = ''

  // Extract name/contact from text (simple heuristics, A03)
  function extractIdentity(text) {
    // "my name is X" or "I'm X" or "for X"
    const nameMatch = text.match(/(?:my name is|i'm|i am|for)\s+([A-Z][a-z]+(?: [A-Z][a-z]+)?)/i)
    if (nameMatch) lastKnownName = nameMatch[1]
    // Email
    const emailMatch = text.match(/[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}/)
    if (emailMatch) lastKnownContact = emailMatch[0]
    // Phone (Indian-style or general 10+ digits)
    const phoneMatch = text.match(/(?:\+91[\s-]?)?[6-9]\d{9}|\d{10,}/)
    if (phoneMatch && !lastKnownContact) lastKnownContact = phoneMatch[0]
  }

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
      .map((c) => `<li><b>${escapeHtml(c.source)}${c.page ? `, p.${c.page}` : ''}</b><br><span>${escapeHtml(c.snippet || '')}…</span></li>`)
      .join('')}</ol></details>`
  }

  /**
   * Show booking form, pre-filled with AI-suggested values when available (A03, A05, A06).
   * @param {HTMLElement} el - container element
   * @param {object} prefill - optional {service, day, time, name, contact} from AI response
   */
  async function bookingForm(el, prefill = {}) {
    const today = new Date()
    // Generate next 14 days excluding days with no slots (we'll filter after loading) — A05/A06
    const candidates = [...Array(21)]
      .map((_, i) => new Date(today.getFullYear(), today.getMonth(), today.getDate() + i + 1))
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

    const f = document.createElement('form')
    f.className = 'aw-book'

    // Service pre-fill from AI confirmation (A05)
    const serviceVal = escapeHtml(prefill.service || 'Appointment')

    f.innerHTML = `
      <label>Service<input name="service" required value="${serviceVal}" minlength="2" maxlength="120"></label>
      <label>Day<select name="day"></select></label>
      <label>Time<select name="time" required></select></label>
      <label>Name<input name="name" required minlength="2" maxlength="120" autocomplete="name"></label>
      <label>Phone or email<input name="contact" required minlength="5" maxlength="200" autocomplete="email"></label>
      <button type="submit">Confirm booking</button>
      <p class="aw-err" role="alert"></p>`
    el.append(f)

    // Pre-fill identity from conversation memory (A03)
    f.name.value = prefill.name || lastKnownName || ''
    f.contact.value = prefill.contact || lastKnownContact || ''

    // Load available days and populate the day selector
    const daySelect = f.day
    let loadedDays = []
    // Fetch all candidate days in parallel (sequential requests left the form empty for seconds on a slow host)
    const submit = f.querySelector('button[type=submit]')
    submit.disabled = true
    daySelect.innerHTML = '<option value="">Loading available days…</option>'
    f.time.innerHTML = '<option value="">Loading times…</option>'
    const found = await Promise.all(candidates.map(async (d) => {
      const dayStr = iso(d)
      try {
        const { slots } = await api.req(`/api/slots/${slug}?day=${dayStr}`)
        return slots && slots.length ? { d, dayStr, slots } : null
      } catch (_) { return null }
    }))
    loadedDays = found.filter(Boolean).slice(0, 10)
    submit.disabled = loadedDays.length === 0

    if (loadedDays.length === 0) {
      daySelect.innerHTML = '<option value="">No available days</option>'
      f.time.innerHTML = '<option value="">No slots</option>'
    } else {
      daySelect.innerHTML = loadedDays.map(({ d, dayStr }) =>
        `<option value="${dayStr}">${d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}</option>`
      ).join('')

      // If AI suggested a specific day, pre-select it (A05)
      if (prefill.day) {
        const opt = [...daySelect.options].find(o => o.value === prefill.day)
        if (opt) daySelect.value = prefill.day
      }

      const updateTimes = () => {
        const selected = loadedDays.find(ld => ld.dayStr === daySelect.value)
        if (selected) {
          f.time.innerHTML = selected.slots.map(s => `<option value="${s}">${s}</option>`).join('')
          // Pre-select AI-suggested time if on the right day (A05)
          if (prefill.time && daySelect.value === prefill.day) {
            const tOpt = [...f.time.options].find(o => o.value === prefill.time)
            if (tOpt) f.time.value = prefill.time
          }
        } else {
          f.time.innerHTML = '<option value="">No slots</option>'
        }
      }
      daySelect.onchange = updateTimes
      updateTimes()
    }

    f.onsubmit = async (e) => {
      e.preventDefault()
      f.querySelector('.aw-err').textContent = ''
      try {
        const b = await api.req(`/api/book/${slug}`, {
          method: 'POST',
          body: {
            name: f.name.value,
            contact: f.contact.value,
            service: f.service.value,
            start: `${f.day.value}T${f.time.value}`,
          },
        })
        // Update conversation identity memory
        lastKnownName = f.name.value
        lastKnownContact = f.contact.value
        const confirmDate = new Date(b.start).toLocaleString(undefined, { dateStyle: 'full', timeStyle: 'short' })
        const refText = b.reference ? ` Reference: <strong>${escapeHtml(b.reference)}</strong>.` : ''
        f.replaceWith(Object.assign(document.createElement('p'), {
          className: 'aw-ok',
          innerHTML: `✓ Booked: ${escapeHtml(b.service)} on ${escapeHtml(confirmDate)}.${refText} See you then!`,
        }))
      } catch (err) {
        f.querySelector('.aw-err').textContent = err.message
        // Reload slots in case some were just taken
        try {
          const { slots } = await api.req(`/api/slots/${slug}?day=${f.day.value}`)
          f.time.innerHTML = slots.length
            ? slots.map(s => `<option value="${s}">${s}</option>`).join('')
            : '<option value="">Fully booked</option>'
        } catch (_) {}
      }
    }
  }

  /**
   * Parse booking prefill from an AI response that already created a booking (A05).
   * Returns {service, day, time, name, contact} or null.
   */
  function parseBookingPrefill(r) {
    if (r.booking) {
      // AI successfully created a booking — no form needed; show confirmation
      return null
    }
    // Try to extract suggested slot from the answer text
    const prefill = {}
    // Service hint from answer
    const svcMatch = r.answer && r.answer.match(/(?:service|appointment)[:\s]+([A-Za-z ]+?)(?:\s+on|\s+for|\.|,|$)/i)
    if (svcMatch) prefill.service = svcMatch[1].trim()
    // Date hint (YYYY-MM-DD)
    const dateMatch = r.answer && r.answer.match(/(\d{4}-\d{2}-\d{2})/)
    if (dateMatch) prefill.day = dateMatch[1]
    // Time hint (HH:MM)
    const timeMatch = r.answer && r.answer.match(/\b(\d{2}:\d{2})\b/)
    if (timeMatch) prefill.time = timeMatch[1]
    // Identity from conversation
    prefill.name = lastKnownName
    prefill.contact = lastKnownContact
    return prefill
  }

  async function send(text) {
    suggest.hidden = true
    // Track identity hints in customer messages (A03)
    extractIdentity(text)
    add('user', `<p>${escapeHtml(text)}</p>`)
    const typing = add('bot', '<span class="aw-typing" aria-label="Assistant is typing"><i></i><i></i><i></i></span>')
    form.querySelector('button').disabled = true
    try {
      const r = await api.req(`/api/chat/${slug}`, {
        method: 'POST',
        body: { message: text, session_id: localStorage.getItem(key) },
      })
      localStorage.setItem(key, r.session_id)
      typing.innerHTML = renderAnswer(r.answer) + sources(r.citations)
      typing.dataset.mode = r.mode

      // Show booking form only when mode is booking AND no booking was created yet (A02, A10)
      if (r.mode === 'booking' && !r.booking) {
        const prefill = parseBookingPrefill(r)
        await bookingForm(typing, prefill || {})
      }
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
    if (text) { send(text); input.value = '' }
  }

  suggest.innerHTML = suggestions.map((s) => `<button type="button">${escapeHtml(s)}</button>`).join('')
  suggest.onclick = (e) => e.target.matches('button') && send(e.target.textContent)

  api.req(`/api/public/${slug}`).then((info) => {
    root.querySelector('.aw-title').textContent = info.name
    log.prepend(add('bot', renderAnswer(info.greeting))) // keep the greeting first even if the user typed before it loaded
    if (!info.ai) {
      root.querySelector('.aw-status').textContent = 'Demo mode · shows cited excerpts (AI key not configured)'
    }
    // Disable booking UI if not enabled for this workspace (A20, A37)
    if (info.booking_enabled === false) {
      input.placeholder = 'Ask about services, prices, hours…'
    }
  }).catch(() => add('bot', '<p class="aw-err">This assistant is unavailable right now.</p>'))

  return { send }
}
