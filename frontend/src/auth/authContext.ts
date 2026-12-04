import { createContext, useContext } from 'react'
import type { ApiClient } from '../services/apiClient'

export interface AuthUser {
  user_id: number
  username: string
  role: 'admin' | 'viewer'
  is_active: boolean
  created_at: string
}

export interface AuthSession {
  user: AuthUser
  api: ApiClient
}

export interface AuthContextValue {
  session: AuthSession | null
  login: (username: string, password: string) => Promise<void>
  logout: () => void
}

// Share only the volatile in-memory session with the login and protected dashboard.
export const AuthContext = createContext<AuthContextValue | null>(null)

// Fail clearly if a component is rendered outside the authentication provider.
export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error('Authentication context is unavailable.')
  return context
}