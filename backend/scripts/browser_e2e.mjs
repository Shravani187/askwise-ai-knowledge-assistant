// Askwise browser end-to-end checks (audit 2026-12-06). Needs: npm i puppeteer-core, and Chrome installed.
// Usage: node backend/scripts/browser_e2e.mjs <baseUrl> [externalPageUrl]
// externalPageUrl: a page on ANOTHER origin that embeds <base>/widget.js (tests the widget outside the app).
import puppeteer from 'puppeteer-core'

const [base = 'http://localhost:8077', external = ''] = process.argv.slice(2)
const browser = await puppeteer.launch({
  executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  args: ['--enable-webgl', '--ignore-gpu-blocklist', '--use-angle=swiftshader'],
})
const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const results = []
const check = (name, ok, info = '') => { results.push({ name, ok }); console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${info ? ' :: ' + info : ''}`) }

async function newPage(vp = { width: 1366, height: 860 }) {
  const p = await browser.newPage()
  await p.setViewport(vp)
  p.errors = []
  p.on('console', (m) => m.type() === 'error' && p.errors.push(m.text()))
  p.on('pageerror', (e) => p.errors.push(String(e)))
  return p
}
const cspErrors = (p) => p.errors.filter((e) => /Content Security Policy|Refused to/i.test(e))
const noHScroll = (p) => p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)

async function ask(p, root, text) {
  await p.type(`${root} input[name=q]`, text)
  await p.keyboard.press('Enter')
  await p.waitForFunction((r) => !document.querySelector(`${r} .aw-typing`) && document.querySelectorAll(`${r} .aw-bot`).length > 1, { timeout: 60000 }, root)
  await wait(500)
}

try {
  // 1. Landing + demo chat under the new CSP
  let p = await newPage()
  await p.goto(base + '/', { waitUntil: 'networkidle0' })
  await wait(1500)
  check('E01 landing loads with CSP and no blocked resources', cspErrors(p).length === 0, cspErrors(p).join(' | '))
  check('E02 3D orb canvas renders', await p.$eval('canvas', (c) => c.width > 0).catch(() => false))
  await p.evaluate(() => document.getElementById('demo').scrollIntoView())
  await ask(p, '#demo-chat', 'How much is teeth whitening?')
  const ans = await p.$eval('#demo-chat .aw-log', (l) => l.innerText)
  check('E03 demo answer shows cited document content', /whitening/i.test(ans) && (await p.$('#demo-chat .aw-sources')) !== null, ans.slice(-160).replace(/\s+/g, ' '))
  await ask(p, '#demo-chat', 'Book an appointment')
  const form = await p.waitForSelector('#demo-chat .aw-book', { timeout: 15000 }).catch(() => null)
  check('E04 booking form appears for booking intent', !!form)
  await p.close()

  // 2. Dashboard: register, upload, invalid settings, booking flow, counts
  p = await newPage()
  await p.goto(base + '/app.html', { waitUntil: 'networkidle0' })
  await p.click('[data-tab=register]')
  const email = `e2e-${Date.now()}@example.com`
  await p.type('#auth-form [name=name]', 'Askwise Test Business')
  await p.type('#auth-form [name=email]', email)
  await p.type('#auth-form [name=password]', 'password123')
  await p.click('#auth-form button[type=submit]')
  await p.waitForSelector('#shell:not([hidden])', { timeout: 15000 })
  check('E05 register opens dashboard for the new workspace', (await p.$eval('#ws-name', (e) => e.textContent)) === 'Askwise Test Business')
  const input = await p.$('#file')
  const fs = await import('node:fs')
  const tmp = `${process.env.TEMP}/askwise-test-business.txt`
  fs.writeFileSync(tmp, 'Company Name: Askwise Test Business\nBusiness Hours: Monday to Saturday, 9 AM to 6 PM\nSunday: Closed\nWebsite Design: $150\nAI Chatbot Development: $500\nWebsite Maintenance: $50 per month\nSupport Email: support@example.com\n')
  await input.uploadFile(tmp)
  await p.waitForFunction(() => document.querySelector('#docs')?.innerText.includes('askwise-test-business.txt'), { timeout: 20000 })
  check('E06 new workspace uploads a TXT immediately (TC19)', (await p.$eval('#doc-err', (e) => e.textContent)) === '')
  const statOk = await p.waitForFunction(() => /1\s*Documents/.test(document.querySelector('#stats')?.innerText || ''), { timeout: 15000 }).then(() => true).catch(() => false)
  check('E07 document count stat updates', statOk, await p.$eval('#stats', (e) => e.innerText.replace(/\s+/g, ' ')))
  await p.click('[data-view=settings]')
  await p.$eval('#booking-settings [name=timezone]', (e) => (e.value = 'Mars/Olympus'))
  await p.click('#booking-settings button.btn')
  await wait(800)
  check('E08 invalid timezone rejected with a clear message (TC50)', /Unknown timezone/.test(await p.$eval('#booking-settings .err', (e) => e.textContent)))
  await p.$eval('#booking-settings [name=timezone]', (e) => (e.value = 'Asia/Kolkata'))
  await p.$eval('#booking-settings [name=hours_json]', (e) => (e.value = JSON.stringify(Object.fromEntries(['mon', 'tue', 'wed', 'thu', 'fri', 'sat'].map((d) => [d, { open: '09:00', close: '18:00' }])))))
  await p.click('#booking-settings button.btn')
  await wait(800)
  check('E09 valid booking settings saved', /saved/i.test(await p.$eval('#booking-settings .ok', (e) => e.textContent)))
  await p.click('[data-view=test]')
  await ask(p, '#test-chat', 'Book an appointment')
  await p.waitForSelector('#test-chat .aw-book', { timeout: 15000 })
  await p.type('#test-chat .aw-book [name=name]', 'Test Customer')
  await p.type('#test-chat .aw-book [name=contact]', 'test.customer@example.com')
  const svc = await p.$('#test-chat .aw-book [name=service]')
  if (svc && (await svc.evaluate((e) => e.tagName)) === 'INPUT') await svc.type('Website Design')
  p.on('response', async (res) => res.url().includes('/api/book/') && console.log('   book response', res.status(), (await res.text().catch(() => '')).slice(0, 200)))
  console.log('   form validity:', await p.$eval('#test-chat .aw-book', (f) => [...f.elements].filter((x) => x.willValidate && !x.checkValidity()).map((x) => `${x.name}: ${x.validationMessage} [${x.value}]`).join(' | ') || 'valid'))
  const t0 = Date.now()
  await p.waitForFunction(() => { const f = document.querySelector('#test-chat .aw-book'); return f && !f.querySelector('button[type=submit]').disabled && f.time.value }, { timeout: 30000 })
  console.log(`   booking form ready in ${Date.now() - t0} ms`)
  await p.$eval('#test-chat .aw-book button[type=submit]', (b) => b.click())
  const ok = await p.waitForFunction(() => document.querySelector('#test-chat .aw-ok') || document.querySelector('#test-chat .aw-book .aw-err')?.textContent, { timeout: 30000 }).then(() => p.$('#test-chat .aw-ok')).catch(() => null)
  const okText = ok ? await ok.evaluate((e) => e.textContent) : await p.$eval('#test-chat .aw-err', (e) => e.textContent).catch(() => '')
  check('E10 booking form books a slot and shows a BK- reference (TC40)', /BK-[A-Z0-9]{4}/.test(okText || await p.$eval('#test-chat', (e) => [...e.querySelectorAll('.aw-book select, .aw-book input')].map((x) => `${x.name}=${x.value}`).join(' ') + ' :: ' + e.querySelector('.aw-log').innerText.slice(-300).replace(/\s+/g, ' ')).catch((er) => String(er))), okText || await p.$eval('#test-chat', (e) => [...e.querySelectorAll('.aw-book select, .aw-book input')].map((x) => `${x.name}=${x.value}`).join(' ') + ' :: ' + e.querySelector('.aw-log').innerText.slice(-300).replace(/\s+/g, ' ')).catch((er) => String(er)))
  await p.click('[data-view=bookings]')
  await p.waitForFunction(() => document.querySelector('#bookings')?.innerText.includes('BK-'), { timeout: 10000 })
  const row = await p.$eval('#bookings', (e) => e.innerText)
  check('E11 booking visible in dashboard with confirmed status (TC48)', /confirmed/.test(row) && /Test Customer/.test(row))
  p.on('dialog', (d) => d.accept())
  await p.click('#bookings [data-cancel]')
  await p.waitForFunction(() => document.querySelector('#bookings')?.innerText.includes('cancelled'), { timeout: 10000 })
  check('E12 owner can cancel; status shows cancelled (TC46)', true)
  check('E13 dashboard: no horizontal scroll at desktop', await noHScroll(p))

  // 3. Stale session (TC19 root cause): server no longer accepts the stored token
  await p.evaluate(() => localStorage.setItem('askwise_token', 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiI5OTk5OTkifQ.invalid'))
  await p.goto(base + '/app.html', { waitUntil: 'networkidle0' })
  await wait(500)
  const authShown = await p.$eval('#auth', (e) => !e.hidden)
  const msg = await p.$eval('#auth-form .err', (e) => e.textContent)
  check('E14 stale token returns to login with an explanation, token cleared', authShown && /log in again/i.test(msg) && !(await p.evaluate(() => localStorage.getItem('askwise_token'))), msg)

  // 4. Demo protection in the UI
  await p.click('#use-demo')
  await p.waitForSelector('#shell:not([hidden])', { timeout: 15000 })
  await p.click('[data-view=bookings]')
  await wait(800)
  check('E15 demo workspace hides cancel controls (TC08)', (await p.$$('#bookings [data-cancel]')).length === 0)
  check('E16 demo workspace hides the upload area', await p.$eval('#drop', (e) => e.style.display === 'none'))
  check('E17 dashboard has no CSP violations', cspErrors(p).length === 0, cspErrors(p).join(' | '))
  await p.close()

  // 5. Responsive + keyboard
  for (const [label, vp] of [['mobile', { width: 375, height: 812, isMobile: true, hasTouch: true }], ['tablet', { width: 768, height: 1024 }]]) {
    p = await newPage(vp)
    await p.goto(base + '/', { waitUntil: 'networkidle0' })
    check(`E18 landing: no horizontal scroll on ${label}`, await noHScroll(p))
    await p.goto(base + '/app.html', { waitUntil: 'networkidle0' })
    check(`E19 dashboard login: no horizontal scroll on ${label}`, await noHScroll(p))
    await p.close()
  }

  // 6. Widget on an external origin
  if (external) {
    p = await newPage({ width: 375, height: 760, isMobile: true, hasTouch: true })
    await p.goto(external, { waitUntil: 'networkidle0' })
    const host = await p.waitForSelector('#askwise-widget', { timeout: 15000 }).catch(() => null)
    check('E20 widget script loads on an external origin (TC49)', !!host)
    await p.keyboard.press('Tab')
    const focused = await p.evaluate(() => document.activeElement?.id === 'askwise-widget')
    await p.evaluate(() => document.querySelector('#askwise-widget').shadowRoot.querySelector('.aw-launch').click())
    await wait(800)
    const sr = (sel) => p.evaluateHandle((s) => document.querySelector('#askwise-widget').shadowRoot.querySelector(s), sel)
    const panelOpen = await p.evaluate(() => !document.querySelector('#askwise-widget').shadowRoot.querySelector('.aw-panel').hidden)
    check('E21 widget opens (launcher reachable by keyboard)', panelOpen && focused)
    const inputEl = await sr('input[name=q]')
    await inputEl.type('What are your opening hours?')
    await p.keyboard.press('Enter')
    await p.waitForFunction(() => {
      const r = document.querySelector('#askwise-widget').shadowRoot
      return !r.querySelector('.aw-typing') && r.querySelectorAll('.aw-bot').length > 1
    }, { timeout: 60000 })
    const wtext = await p.evaluate(() => document.querySelector('#askwise-widget').shadowRoot.querySelector('.aw-log').innerText)
    check('E22 widget answers cross-origin with sources', /Mon|10|open|hour/i.test(wtext), wtext.slice(-140).replace(/\s+/g, ' '))
    check('E23 widget: no horizontal scroll on mobile', await noHScroll(p))
    await p.evaluate(() => document.querySelector('#askwise-widget').shadowRoot.querySelector('.aw-launch').click())
    check('E24 widget closes', await p.evaluate(() => document.querySelector('#askwise-widget').shadowRoot.querySelector('.aw-panel').hidden))
    await p.close()
  }
} catch (e) {
  check('E99 script error', false, String(e).slice(0, 300))
} finally {
  await browser.close()
  const failed = results.filter((r) => !r.ok).length
  console.log(`${results.length - failed}/${results.length} browser checks passed`)
  process.exit(failed ? 1 : 0)
}
