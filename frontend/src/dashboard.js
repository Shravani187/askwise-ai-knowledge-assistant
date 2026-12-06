import { createApi } from './api.js'
import { mountChat } from './chat.js'
import { escapeHtml } from './render.js'
import './styles/dashboard.scss'

const api = createApi()
const $ = (s) => document.querySelector(s)
let ws = null
let mode = 'login'

const fmt = (iso) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

function showAuth(message = '') {
  $('#shell').hidden = true
  $('#auth').hidden = false
  $('#auth-form .err').textContent = message
}
window.addEventListener('askwise:signed-out', (e) => showAuth(e.detail || 'Your session has expired. Please log in again.'))

document.querySelectorAll('[data-tab]').forEach((b) => (b.onclick = () => {
  mode = b.dataset.tab
  document.querySelectorAll('[data-tab]').forEach((t) => t.setAttribute('aria-selected', t === b))
  document.querySelector('[data-only=register]').hidden = mode !== 'register'
  $('#auth-form').name.required = mode === 'register'
  $('#auth-form button[type=submit]').textContent = mode === 'register' ? 'Create workspace' : 'Log in'
}))
document.querySelector('[data-only=register]').hidden = true

$('#use-demo').onclick = () => {
  const f = $('#auth-form')
  f.email.value = 'demo@askwise.app'
  f.password.value = 'demo1234'
  f.requestSubmit()
}

$('#auth-form').onsubmit = async (e) => {
  e.preventDefault()
  const f = e.target
  f.querySelector('.err').textContent = ''
  try {
    const body = { email: f.email.value, password: f.password.value, ...(mode === 'register' && { name: f.name.value }) }
    const r = await api.req(`/api/auth/${mode}`, { method: 'POST', body })
    api.setToken(r.token)
    await start()
  } catch (err) {
    f.querySelector('.err').textContent = err.message
  }
}

$('#logout').onclick = () => (api.setToken(''), showAuth())

function view(name) {
  document.querySelectorAll('[data-panel]').forEach((p) => (p.hidden = p.dataset.panel !== name))
  document.querySelectorAll('[data-view]').forEach((b) => (b.dataset.view === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')))
  if (name === 'bookings') loadBookings()
  if (name === 'test' && !$('#test-chat').dataset.ready) {
    mountChat($('#test-chat'), { api, slug: ws.slug, title: ws.name, suggestions: ['What do you offer?', 'What are your prices?', 'Book an appointment'] })
    $('#test-chat').dataset.ready = '1'
  }
}
document.querySelectorAll('[data-view]').forEach((b) => (b.onclick = () => view(b.dataset.view)))

async function refresh() {
  ws = await api.req('/api/workspace')
  $('#ws-name').textContent = ws.name
  const s = ws.stats
  $('#stats').innerHTML = [['Documents', s.documents], ['Conversations', s.chats], ['Bookings', s.bookings]]
    .map(([k, v]) => `<div class="stat"><b>${v}</b><span>${k}</span></div>`).join('')
}

async function loadDocs() {
  const docs = await api.req('/api/documents')
  const isDemo = ws && ws.slug === 'bloom-dental'
  $('#docs').innerHTML = docs.length ? docs.map((d) => `<tr>
    <td>${escapeHtml(d.filename)}</td>
    <td>${d.kind}</td>
    <td>${d.chunks}</td>
    <td>${fmt(d.created)}</td>
    <td>${isDemo ? '<span class="muted">read-only</span>' : `<button class="link danger" data-del="${d.id}" aria-label="Delete ${escapeHtml(d.filename)}">Delete</button>`}</td>
  </tr>`).join('')
    : '<tr><td colspan="5" class="empty">No documents yet. Upload a price list or FAQ to get started.</td></tr>'
}

$('#docs').onclick = async (e) => {
  const id = e.target.dataset.del
  if (!id || !confirm('Delete this document from the knowledge base?')) return
  try {
    await api.req(`/api/documents/${id}`, { method: 'DELETE' })
    await Promise.all([loadDocs(), refresh()])
  } catch (err) {
    alert(err.message)
  }
}

async function upload(files) {
  const err = $('#doc-err')
  err.textContent = ''
  for (const file of files) {
    const form = new FormData()
    form.append('file', file)
    $('#drop strong').textContent = `Uploading ${file.name}…`
    try {
      await api.req('/api/documents', { method: 'POST', form })
    } catch (e) {
      err.textContent = `${file.name}: ${e.message}`
    }
  }
  $('#drop strong').textContent = 'Drop files here or click to upload'
  await Promise.all([loadDocs(), refresh()])
}
$('#file').onchange = (e) => upload([...e.target.files])
// A51: Accept DOCX files in file picker
$('#file').accept = '.txt,.md,.csv,.pdf,.docx,.png,.jpg,.jpeg' // .doc (legacy Word) is not supported by the backend
const drop = $('#drop')
drop.ondragover = (e) => (e.preventDefault(), drop.classList.add('over'))
drop.ondragleave = () => drop.classList.remove('over')
drop.ondrop = (e) => (e.preventDefault(), drop.classList.remove('over'), upload([...e.dataTransfer.files]))

async function loadBookings() {
  const rows = await api.req('/api/bookings')
  $('#bookings').innerHTML = rows.length ? rows.map((b) => `<tr>
    <td>${escapeHtml(b.reference || '-')}</td>
    <td>${fmt(b.start)}</td>
    <td>${escapeHtml(b.service)}</td>
    <td>${escapeHtml(b.name)}</td>
    <td>${escapeHtml(b.contact)}</td>
    <td><span class="status-badge status-${escapeHtml(b.status)}">${escapeHtml(b.status)}</span></td>
    <td>${b.status !== 'cancelled' && ws.slug !== 'bloom-dental' ? `<button class="link danger" data-cancel="${b.id}" aria-label="Cancel booking for ${escapeHtml(b.name)}">Cancel</button>` : ''}</td>
  </tr>`).join('')
    : '<tr><td colspan="7" class="empty">No bookings yet. Try booking through the test assistant.</td></tr>'
}

$('#bookings').onclick = async (e) => {
  const id = e.target.dataset.cancel
  if (!id || !confirm('Cancel this booking?')) return
  try {
    await api.req(`/api/bookings/${id}`, { method: 'DELETE' })
    await loadBookings()
  } catch (err) {
    alert(err.message)
  }
}

$('#settings').onsubmit = async (e) => {
  e.preventDefault()
  const f = e.target
  f.querySelector('.ok').textContent = ''
  f.querySelector('.err').textContent = ''
  try {
    ws = { ...ws, ...(await api.req('/api/workspace', { method: 'PUT', body: { name: f.name.value, greeting: f.greeting.value, profile: f.profile.value } })) }
    f.querySelector('.ok').textContent = 'Saved.'
    await refresh()
  } catch (err) {
    f.querySelector('.err').textContent = err.message
  }
}

// Structured booking settings form (A16–A21)
$('#booking-settings')?.addEventListener('submit', async (e) => {
  e.preventDefault()
  const f = e.target
  f.querySelector('.ok').textContent = ''
  f.querySelector('.err').textContent = ''
  try {
    const body = {
      timezone: f.timezone.value,
      hours_json: f.hours_json.value || null,
      holidays_json: f.holidays_json.value || null,
      services_json: f.services_json.value || null,
      booking_enabled: f.booking_enabled.checked,
      slot_duration_min: parseInt(f.slot_duration_min.value, 10) || 60,
      handoff_instructions: f.handoff_instructions.value || null,
    }
    ws = { ...ws, ...(await api.req('/api/workspace/settings', { method: 'PUT', body })) }
    f.querySelector('.ok').textContent = 'Booking settings saved.'
  } catch (err) {
    f.querySelector('.err').textContent = err.message
  }
})

$('#copy').onclick = async () => {
  await navigator.clipboard.writeText($('#snippet').textContent)
  $('#copy').textContent = 'Copied'
  setTimeout(() => { if ($('#copy')) $('#copy').textContent = 'Copy snippet' }, 2000)
}

function populateBookingSettingsForm() {
  const f = $('#booking-settings')
  if (!f || !ws || !ws.booking_settings) return
  const bs = ws.booking_settings
  f.timezone.value = bs.timezone || 'UTC'
  f.hours_json.value = bs.hours_json || ''
  f.holidays_json.value = bs.holidays_json || ''
  f.services_json.value = bs.services_json || ''
  f.booking_enabled.checked = bs.booking_enabled !== false
  f.slot_duration_min.value = bs.slot_duration_min || 60
  f.handoff_instructions.value = bs.handoff_instructions || ''
}

async function start() {
  try {
    await refresh()
  } catch (e) {
    if (e.status === 401) return // the api's signed-out event has already shown the login form
    throw e
  }
  $('#auth').hidden = true
  $('#shell').hidden = false
  const origin = location.origin
  $('#snippet').textContent = `<script src="${origin}/widget.js" data-workspace="${ws.slug}" defer><\/script>`
  $('#public-link').href = $('#public-link').textContent = `${origin}/?assistant=${ws.slug}#demo`
  const f = $('#settings')
  f.name.value = ws.name
  f.greeting.value = ws.greeting
  f.profile.value = ws.profile

  // Show/hide upload controls based on demo status (A11, A22)
  const isDemo = ws.slug === 'bloom-dental'
  const uploadArea = $('#drop')
  if (uploadArea) uploadArea.style.display = isDemo ? 'none' : ''
  const docErrEl = $('#doc-err')
  if (docErrEl && isDemo) {
    docErrEl.textContent = 'The demo workspace is read-only. Create your own workspace to upload documents.'
  }

  populateBookingSettingsForm()
  await loadDocs()
  view('docs')
}

api.authed ? start() : showAuth()
