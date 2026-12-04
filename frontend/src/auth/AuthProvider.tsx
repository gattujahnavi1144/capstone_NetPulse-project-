import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createApiClient } from '../services/apiClient'
import { AuthContext, type AuthSession, type AuthUser } from './authContext'

// Reject malformed or inactive profile responses before mounting protected views.
function isAuthUser(value: unknown): value is AuthUser {
  if (typeof value !== 'object' || value === null) return false
  const user = value as Record<string, unknown>
  return typeof user.user_id === 'number' && typeof user.username === 'string' &&
    (user.role === 'admin' || user.role === 'viewer') && user.is_active === true &&
    typeof user.created_at === 'string'
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null)
  const controllerRef = useRef<AbortController | null>(null)
  const generationRef = useRef(0)

  // Abort outstanding work and drop the token/profile from memory on logout or 401.
  function logout() {
    generationRef.current += 1
    controllerRef.current?.abort()
    controllerRef.current = null
    setSession(null)
  }

  useEffect(() => () => {
    generationRef.current += 1
    controllerRef.current?.abort()
  }, [])

  // Exchange credentials for a token, then fetch the profile before exposing a session.
  // Token and password are held only in this function/context, never browser storage.
  async function login(username: string, password: string) {
    controllerRef.current?.abort()
    const generation = ++generationRef.current
    const controller = new AbortController()
    controllerRef.current = controller
    try {
      const publicApi = createApiClient(undefined, undefined, controller.signal)
      const tokenResponse = await publicApi('/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      })
      if (typeof tokenResponse !== 'object' || tokenResponse === null ||
          !('access_token' in tokenResponse) || typeof tokenResponse.access_token !== 'string' ||
          !tokenResponse.access_token || !('token_type' in tokenResponse) || tokenResponse.token_type !== 'bearer') {
        throw new Error('Invalid authentication response.')
      }
      const api = createApiClient(tokenResponse.access_token, () => {
        if (generationRef.current === generation) logout()
      }, controller.signal)
      const profile = await api('/auth/me')
      if (!isAuthUser(profile)) throw new Error('Invalid profile response.')
      if (generationRef.current === generation && !controller.signal.aborted) {
        setSession({ user: profile, api })
      }
    } catch (error) {
      if (generationRef.current === generation) {
        controller.abort()
        controllerRef.current = null
      }
      throw error
    }
  }

  return <AuthContext.Provider value={{ session, login, logout }}>{children}</AuthContext.Provider>
}