import { formatUser } from './util.js'

const BASE = '/api'

export async function fetchUser(id) {
  const res = await fetch(`${BASE}/users/${id}`)
  return formatUser(await res.json())
}

export class ApiClient {
  constructor(token) {
    this.token = token
  }

  async login(username, password) {
    const res = await fetch(`${BASE}/login`, { method: 'POST', body: JSON.stringify({ username, password }) })
    return res.json()
  }
}
