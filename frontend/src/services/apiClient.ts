export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export type ApiClient = (path: string, init?: RequestInit) => Promise<unknown>

// Attach bearer tokens only to same-origin proxied API paths; centralize safe status handling.
export function createApiClient(
  token?: string,
  onUnauthorized?: () => void,
  sessionSignal?: AbortSignal,
): ApiClient {
  return async (path, init = {}) => {
    const url = new URL(path, window.location.origin)
    if (!path.startsWith('/') || path.startsWith('//') || url.origin !== window.location.origin ||
        !['/auth/', '/devices', '/analytics/'].some((prefix) => url.pathname.startsWith(prefix))) {
      throw new Error('Invalid API path.')
    }

    const headers = new Headers(init.headers)
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const signal = sessionSignal && init.signal
      ? AbortSignal.any([sessionSignal, init.signal])
      : sessionSignal ?? init.signal
    const response = await fetch(url, {
      ...init,
      headers,
      signal,
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
    })
    if (!response.ok) {
      if (response.status === 401 && token) onUnauthorized?.()
      const body: unknown = response.status === 409
        ? await response.json().catch(() => null)
        : null
      const detail = typeof body === 'object' && body !== null && 'detail' in body
        ? body.detail
        : null
      const message = response.status === 403
        ? 'You do not have permission to perform this action.'
        : response.status === 422
          ? 'Please check the information provided.'
          : response.status === 401
            ? 'Invalid username or password.'
            : detail === 'Device already exists' || detail === 'Device name already exists'
              ? detail
              : `Request failed (HTTP ${response.status}).`
      throw new ApiError(response.status, message)
    }
    return response.json() as Promise<unknown>
  }
}