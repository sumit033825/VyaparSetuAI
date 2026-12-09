import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { fetchAuthMe, logoutAuthAudit } from '../api/client'
import { isSupabaseConfigured, supabase } from '../lib/supabase'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [user, setUser] = useState(null)
  const [profile, setProfile] = useState(null)
  const [loading, setLoading] = useState(true)
  const lastSyncedTokenRef = useRef(null)

  async function syncProfile(activeSession, force = false) {
    const token = activeSession?.access_token
    if (!token) {
      lastSyncedTokenRef.current = null
      setProfile(null)
      return
    }
    if (!force && lastSyncedTokenRef.current === token) {
      return
    }
    lastSyncedTokenRef.current = token
    try {
      const p = await fetchAuthMe()
      setProfile(p)
    } catch {
      lastSyncedTokenRef.current = null
    }
  }

  useEffect(() => {
    if (!isSupabaseConfigured || !supabase) {
      setLoading(false)
      return
    }

    let mounted = true
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return
      const activeSession = data?.session || null
      setSession(activeSession)
      setUser(activeSession?.user || null)
      syncProfile(activeSession).finally(() => {
        if (mounted) setLoading(false)
      })
    })

    const { data: listener } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
      setUser(nextSession?.user || null)
      if (nextSession?.access_token) {
        syncProfile(nextSession)
      } else {
        setProfile(null)
      }
    })

    return () => {
      mounted = false
      listener?.subscription?.unsubscribe()
    }
  }, [])

  async function signIn(email, password) {
    if (!supabase) throw new Error('Supabase Auth is not configured.')
    const { data, error } = await supabase.auth.signInWithPassword({ email, password })
    if (error) throw error
    setSession(data.session)
    setUser(data.user)
    await syncProfile(data.session)
    return data
  }

  async function signUp(email, password, fullName) {
    if (!supabase) throw new Error('Supabase Auth is not configured.')
    const redirectTo = `${window.location.origin}/verify-email`
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: {
        emailRedirectTo: redirectTo,
        data: { full_name: fullName || '' },
      },
    })
    if (error) throw error
    return data
  }

  async function signOut() {
    try {
      if (session?.access_token) {
        await logoutAuthAudit()
      }
    } catch {
      // ignore audit failure during logout
    }
    if (supabase) {
      await supabase.auth.signOut()
    }
    lastSyncedTokenRef.current = null
    localStorage.removeItem('vyaparsetu_active_workspace_id')
    setSession(null)
    setUser(null)
    setProfile(null)
  }

  async function resetPasswordForEmail(email) {
    if (!supabase) throw new Error('Supabase Auth is not configured.')
    const redirectTo = `${window.location.origin}/reset-password`
    const { error } = await supabase.auth.resetPasswordForEmail(email, { redirectTo })
    if (error) throw error
  }

  async function updatePassword(newPassword) {
    if (!supabase) throw new Error('Supabase Auth is not configured.')
    const { data, error } = await supabase.auth.updateUser({ password: newPassword })
    if (error) throw error
    return data
  }

  async function resendVerificationEmail(email) {
    if (!supabase) throw new Error('Supabase Auth is not configured.')
    const { error } = await supabase.auth.resend({
      type: 'signup',
      email,
      options: { emailRedirectTo: `${window.location.origin}/verify-email` },
    })
    if (error) throw error
  }

  const emailVerified = Boolean(
    profile?.email_verified || user?.email_confirmed_at || user?.confirmed_at
  )

  return (
    <AuthContext.Provider
      value={{
        session,
        user,
        profile,
        loading,
        isConfigured: isSupabaseConfigured,
        isAuthenticated: Boolean(session?.access_token && user),
        emailVerified,
        signIn,
        signUp,
        signOut,
        resetPasswordForEmail,
        updatePassword,
        resendVerificationEmail,
        refreshProfile: () => syncProfile(session, true),
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider')
  }
  return ctx
}
