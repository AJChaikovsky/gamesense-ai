import { type EngineResponse, allowedEnginePath } from '../shared/bridge'
import type { EngineProcess } from './engine'

/**
 * Makes an HTTP call to the engine for the renderer. The shell holds the per-launch
 * token, so the renderer never needs CORS or the token for plain HTTP calls.
 */
export async function engineRequest(
  engine: EngineProcess,
  method: unknown,
  path: unknown
): Promise<EngineResponse> {
  if ((method !== 'GET' && method !== 'POST') || !allowedEnginePath(path)) {
    return { ok: false, status: 400, data: null, error: 'request not allowed' }
  }
  const conn = await engine.connection()
  if (conn.status !== 'ready') {
    return { ok: false, status: 503, data: null, error: 'engine is not ready' }
  }
  const base = conn.url.replace(/^ws:/, 'http:').replace(/\/ws$/, '')
  try {
    const res = await fetch(`${base}${path}`, {
      method,
      headers: { 'x-gamesense-token': conn.token },
      signal: AbortSignal.timeout(120_000)
    })
    const data = (await res.json().catch(() => null)) as { detail?: unknown } | null
    const error = res.ok ? undefined : String(data?.detail ?? res.statusText)
    return { ok: res.ok, status: res.status, data, error }
  } catch (err) {
    return { ok: false, status: 0, data: null, error: String(err) }
  }
}
