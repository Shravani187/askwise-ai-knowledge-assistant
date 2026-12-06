import { describe, expect, it, vi } from 'vitest'
import { createApi } from './api.js'

// Newer Node versions shadow jsdom's localStorage with an unusable global, so provide a tiny in-memory one.
const store = new Map()
vi.stubGlobal('localStorage', {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
})

describe('createApi', () => {
  it('signs out and announces it when the server rejects the stored token (stale session)', async () => {
    localStorage.setItem('askwise_token', 'old-token')
    globalThis.fetch = vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ detail: 'Please log in again.' }) }))
    const api = createApi()
    const seen = []
    window.addEventListener('askwise:signed-out', (e) => seen.push(e.detail))
    await expect(api.req('/api/documents')).rejects.toThrow('Please log in again.')
    expect(api.authed).toBe(false)
    expect(localStorage.getItem('askwise_token')).toBeNull()
    expect(seen).toEqual(['Please log in again.'])
  })

  it('does not sign out on a failed login (no token sent)', async () => {
    localStorage.removeItem('askwise_token')
    globalThis.fetch = vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ detail: 'Wrong email or password.' }) }))
    const seen = []
    window.addEventListener('askwise:signed-out', () => seen.push(1))
    await expect(createApi().req('/api/auth/login', { method: 'POST', body: {} })).rejects.toThrow('Wrong email or password.')
    expect(seen).toEqual([])
  })
})
