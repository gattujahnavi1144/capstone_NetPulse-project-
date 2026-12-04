import { useState, type FormEvent } from 'react'
import { Activity, ArrowRight, Eye, EyeOff, ShieldCheck } from 'lucide-react'
import { ApiError } from '../services/apiClient'
import { useAuth } from './authContext'
import './login.css'

export function LoginPage() {
  const { login } = useAuth()
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  // Submit credentials without persistence, clear the password field, and show generic errors.
  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const username = String(data.get('username') ?? '').trim()
    const password = String(data.get('password') ?? '')
    const passwordInput = form.elements.namedItem('password') as HTMLInputElement
    passwordInput.value = ''
    setError('')
    setLoading(true)
    try {
      await login(username, password)
    } catch (failure: unknown) {
      setError(failure instanceof ApiError && failure.status === 401
        ? 'Invalid username or password.'
        : failure instanceof ApiError && failure.status === 422
          ? 'Check your username and password and try again.'
          : 'Unable to sign in. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="login-page">
      <header className="login-header">
        <div className="login-brand"><span className="login-brand-mark"><Activity size={21} /></span><strong>NetPulse</strong><span>OPERATIONS</span></div>
        <span className="login-header-label"><ShieldCheck size={16} aria-hidden="true" /> Secure access</span>
      </header>
      <div className="login-main">
        <section className="login-form-area" aria-labelledby="login-title">
          <div className="login-intro"><span className="login-kicker">NETWORK OPERATIONS</span><h1 id="login-title">Welcome back.</h1><p>Sign in to your NetPulse workspace.</p></div>
          <form onSubmit={handleSubmit} className="login-form">
            <label htmlFor="login-username">Username</label>
            <input id="login-username" name="username" type="text" autoComplete="username" required maxLength={64} disabled={loading} />
            <label htmlFor="login-password">Password</label>
            <div className="login-password-field">
              <input id="login-password" name="password" type={showPassword ? 'text' : 'password'} autoComplete="current-password" required maxLength={128} disabled={loading} />
              <button type="button" className="password-visibility" onClick={() => setShowPassword((current) => !current)} aria-label={showPassword ? 'Hide password' : 'Show password'} title={showPassword ? 'Hide password' : 'Show password'} disabled={loading}>{showPassword ? <EyeOff size={18} /> : <Eye size={18} />}</button>
            </div>
            {error && <p className="login-error" role="alert">{error}</p>}
            <button type="submit" className="login-submit" disabled={loading}>{loading ? 'Signing in…' : 'Sign in'} <ArrowRight size={17} aria-hidden="true" /></button>
          </form>
        </section>
      </div>
      <footer className="login-footer"><span>NetPulse network operations</span><span>Secure workspace</span></footer>
    </main>
  )
}