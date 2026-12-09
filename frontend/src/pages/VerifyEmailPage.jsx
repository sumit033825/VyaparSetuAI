import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { CheckCircle2, MailCheck } from 'lucide-react'
import { useAuth } from '../context/AuthContext'

export default function VerifyEmailPage() {
  const { user, emailVerified, resendVerificationEmail, signOut } = useAuth()
  const location = useLocation()
  const targetEmail = user?.email || location.state?.email || ''
  const [resent, setResent] = useState(false)
  const [error, setError] = useState('')

  async function handleResend() {
    if (!targetEmail) return
    setError('')
    try {
      await resendVerificationEmail(targetEmail)
      setResent(true)
    } catch (err) {
      setError(err?.message || 'Could not resend verification email.')
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-4">
      <div className="max-w-md w-full rounded-2xl border border-slate-800 bg-slate-900/90 p-8 space-y-5 text-center">
        {emailVerified ? (
          <>
            <CheckCircle2 className="h-10 w-10 text-emerald-400 mx-auto" />
            <h1 className="text-xl font-bold text-white">Email Verified</h1>
            <p className="text-xs text-slate-300">
              Your email has been confirmed. You can now access VyaparSetu AI.
            </p>
            <Link
              to="/"
              className="inline-block rounded-lg bg-emerald-600 px-5 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
            >
              Continue to Dashboard
            </Link>
          </>
        ) : (
          <>
            <MailCheck className="h-10 w-10 text-indigo-400 mx-auto" />
            <h1 className="text-xl font-bold text-white">Verify Your Email</h1>
            <p className="text-xs text-slate-300">
              A verified email is required before accessing business APIs. Please click the verification
              link sent to <strong>{targetEmail || 'your email'}</strong>.
            </p>
            {error && <p className="text-xs text-rose-300">{error}</p>}
            {resent && <p className="text-xs text-emerald-300">Verification email resent.</p>}
            <div className="flex flex-col gap-2">
              {targetEmail && (
                <button
                  type="button"
                  onClick={handleResend}
                  className="rounded-lg bg-indigo-600 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
                >
                  Resend Verification Email
                </button>
              )}
              <button
                type="button"
                onClick={signOut}
                className="rounded-lg border border-slate-700 py-2 text-xs text-slate-300 hover:bg-slate-800"
              >
                Sign out / Use another account
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
