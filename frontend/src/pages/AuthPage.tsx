import { useState } from 'react';
import { motion } from 'framer-motion';
import { ArrowRight, Lock, Moon, ShieldCheck, Sun } from 'lucide-react';
import { Button } from '../components/ui/Primitives';
import { api, ApiError } from '../lib/api';
import type { AuthStatus, UserProfile } from '../types';

export function AuthPage({
  status,
  dark,
  initialMode,
  onBackToLanding,
  onToggleTheme,
  onAuthenticated,
}: {
  status: AuthStatus;
  dark: boolean;
  initialMode?: 'login' | 'register';
  onBackToLanding?: () => void;
  onToggleTheme: () => void;
  onAuthenticated: (user: UserProfile) => void;
}) {
  const [mode, setMode] = useState<'login' | 'register'>(
    status.needs_setup ? 'register' : initialMode || 'login',
  );
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [workspaceName, setWorkspaceName] = useState(status.needs_setup ? 'NEXUS Workspace' : '');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const user =
        mode === 'register'
          ? await api.register({
              email,
              full_name: fullName,
              password,
              workspace_name: workspaceName || undefined,
            })
          : await api.login(email, password);
      onAuthenticated(user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Authentication failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen w-full grid grid-cols-1 lg:grid-cols-2 bg-[var(--bg)] text-[var(--text)]">
      {/* Left 50% — Editorial Form Surface */}
      <div className="flex flex-col justify-between p-6 sm:p-10 lg:p-14 bg-[var(--bg)]">
        {/* Top bar */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[var(--accent)]" />
            <span className="font-display text-base font-semibold tracking-tight">NEXUS AI</span>
            <span className="rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] px-2 py-0.5 font-mono-num text-[10px] text-[var(--text-muted)]">
              v1.0
            </span>
          </div>
          <div className="flex items-center gap-2">
            {onBackToLanding && (
              <button
                type="button"
                onClick={onBackToLanding}
                className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] px-2.5 py-1.5 cursor-pointer"
              >
                ← Home
              </button>
            )}
            <button
              onClick={onToggleTheme}
              aria-label="Toggle theme"
              className="p-2 rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
            >
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </div>

        {/* Form Container */}
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
          className="w-full max-w-[380px] mx-auto my-12"
        >
          <div className="mb-8">
            <p className="font-editorial italic text-sm text-[var(--text-muted)] mb-1.5">
              {status.needs_setup ? 'Initial workspace setup' : 'Welcome back'}
            </p>
            <h1 className="font-display text-2xl sm:text-3xl font-semibold tracking-[-0.025em] text-[var(--text)]">
              {mode === 'login' ? 'Sign in to your workspace' : 'Initialize your workspace'}
            </h1>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">
              {status.needs_setup
                ? 'Create the first administrator account. Existing invoices and documents migrate automatically.'
                : 'Enter your credentials to access invoices, knowledge documents, and AI tools.'}
            </p>
          </div>

          {/* Underline Mode Tabs */}
          {status.allow_registration && (
            <div className="flex gap-6 border-b border-[var(--border)] mb-7">
              {!status.needs_setup && (
                <button
                  type="button"
                  onClick={() => {
                    setMode('login');
                    setError(null);
                  }}
                  className={`pb-2.5 text-sm font-medium border-b-2 transition-colors cursor-pointer ${
                    mode === 'login'
                      ? 'border-[var(--accent)] text-[var(--text)]'
                      : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text)]'
                  }`}
                >
                  Sign in
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setMode('register');
                  setError(null);
                }}
                className={`pb-2.5 text-sm font-medium border-b-2 transition-colors cursor-pointer ${
                  mode === 'register'
                    ? 'border-[var(--accent)] text-[var(--text)]'
                    : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text)]'
                }`}
              >
                {status.needs_setup ? 'Admin setup' : 'Create account'}
              </button>
            </div>
          )}

          {error && (
            <div className="mb-5 rounded-md border border-[var(--rose)]/30 bg-[var(--rose-soft)] px-3.5 py-2.5 text-xs text-[var(--rose)]">
              {error}
            </div>
          )}

          <form onSubmit={submit} className="space-y-4">
            {mode === 'register' && (
              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1.5">
                  Full name
                </label>
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Alex Rivera"
                  className="w-full rounded-md bg-[var(--surface-elevated)] border border-[var(--border)] px-3.5 py-2.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)] transition-colors"
                />
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1.5">
                Work email
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                className="w-full rounded-md bg-[var(--surface-elevated)] border border-[var(--border)] px-3.5 py-2.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)] transition-colors"
              />
            </div>

            {mode === 'register' && (
              <div>
                <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1.5">
                  Workspace name
                </label>
                <input
                  type="text"
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  placeholder="Acme Finance & Ops"
                  className="w-full rounded-md bg-[var(--surface-elevated)] border border-[var(--border)] px-3.5 py-2.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)] transition-colors"
                />
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1.5">
                Password
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Minimum 8 characters"
                className="w-full rounded-md bg-[var(--surface-elevated)] border border-[var(--border)] px-3.5 py-2.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)] transition-colors"
              />
            </div>

            <div className="pt-2">
              <Button type="submit" variant="primary" size="md" disabled={loading} className="w-full py-2.5">
                {loading
                  ? 'Please wait…'
                  : mode === 'login'
                    ? 'Enter workspace'
                    : status.needs_setup
                      ? 'Create admin & migrate data'
                      : 'Create account'}
                <ArrowRight className="h-4 w-4" />
              </Button>
            </div>
          </form>
        </motion.div>

        {/* Bottom Security Note */}
        <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)] pt-4 border-t border-[var(--border)]">
          <span className="inline-flex items-center gap-1.5">
            <Lock className="h-3 w-3" />
            scrypt password hashing & SHA-256 session tokens
          </span>
          <span className="inline-flex items-center gap-1 text-[var(--emerald)]">
            <ShieldCheck className="h-3.5 w-3.5" /> Role-isolated
          </span>
        </div>
      </div>

      {/* Right 50% — High-Contrast Editorial Charcoal Panel */}
      <div className="hidden lg:flex flex-col justify-between p-12 xl:p-16 bg-[#141414] text-[#FAF9F6] relative overflow-hidden">
        <div className="flex items-center justify-between text-xs text-[#9C9A94] font-mono-num uppercase tracking-[0.18em]">
          <span>NEXUS Operating System</span>
          <span>Financial & Knowledge Intelligence</span>
        </div>

        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55, delay: 0.1, ease: [0.22, 1, 0.36, 1] }}
          className="max-w-lg my-auto"
        >
          <p className="font-mono-num text-[11px] uppercase tracking-[0.22em] text-[#D97706] mb-5">
            Unified Business Workspace
          </p>
          <blockquote className="font-editorial italic text-4xl xl:text-[2.75rem] leading-[1.15] tracking-[-0.015em] text-[#FAF9F6]">
            “A powerful application should feel effortless to use.”
          </blockquote>
          <p className="mt-6 text-sm text-[#B8B5AE] leading-relaxed">
            Deterministic GST invoice extraction and Python validation fused with source-cited RAG knowledge retrieval — governed by role-based permissions, exact Decimal accounting, and explicit confirmation workflows.
          </p>
        </motion.div>

        <div className="space-y-6">
          <div className="grid grid-cols-3 gap-6 border-t border-white/10 pt-6 text-xs">
            <div>
              <div className="font-medium text-[#FAF9F6] mb-1">01 · Invoices</div>
              <div className="text-[#9C9A94] leading-relaxed">Gemini extraction + Python validation</div>
            </div>
            <div>
              <div className="font-medium text-[#FAF9F6] mb-1">02 · Knowledge</div>
              <div className="text-[#9C9A94] leading-relaxed">Cited RAG & document intelligence</div>
            </div>
            <div>
              <div className="font-medium text-[#FAF9F6] mb-1">03 · Assistant</div>
              <div className="text-[#9C9A94] leading-relaxed">Tool-calling orchestration with confirmation</div>
            </div>
          </div>
          <div className="font-mono-num text-[11px] text-[#78756E] flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            Zero data loss · Automatic SQLite backups · ChromaDB synced
          </div>
        </div>
      </div>
    </div>
  );
}
