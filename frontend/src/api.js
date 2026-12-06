// Fetch wrapper shared by the landing page, dashboard and widget.
export function createApi(base = '') {
  let token = localStorage.getItem('askwise_token') || ''
  async function req(path, { method = 'GET', body, form } = {}) {
    const headers = token ? { Authorization: `Bearer ${token}` } : {}
    if (body) headers['Content-Type'] = 'application/json'
    let res
    try {
      res = await fetch(base + path, { method, headers, body: form || (body && JSON.stringify(body)) })
    } catch {
      throw new Error('Network error. Check your connection and try again.')
    }
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      // A token the server no longer accepts (expired, or the free-tier database was reset): sign out everywhere.
      if (res.status === 401 && headers.Authorization) {
        token = ''
        localStorage.removeItem('askwise_token')
        window.dispatchEvent(new CustomEvent('askwise:signed-out', { detail: data.detail }))
      }
      const d = data.detail
      throw Object.assign(new Error(Array.isArray(d) ? d.map((x) => x.msg).join(', ') : d || `Request failed (${res.status})`), { status: res.status })
    }
    return data
  }
  return {
    req,
    setToken(t) {
      token = t || ''
      t ? localStorage.setItem('askwise_token', t) : localStorage.removeItem('askwise_token')
    },
    get authed() {
      return Boolean(token)
    },
  }
}
