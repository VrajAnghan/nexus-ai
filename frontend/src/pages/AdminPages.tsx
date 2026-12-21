import { useEffect, useState } from 'react';
import { Save, Trash2, UserPlus } from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatDate, formatRelativeTime } from '../lib/format';
import type { MemberRecord, UserProfile, UserRole, WorkspaceSettings } from '../types';
import { Button, ConfirmDialog, Modal, PageHeader, SkeletonRows } from '../components/ui/Primitives';

export function MembersPage({
  user,
  onToast,
}: {
  user: UserProfile;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [members, setMembers] = useState<MemberRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<UserRole>('Member');
  const [removeTarget, setRemoveTarget] = useState<MemberRecord | null>(null);
  const isAdmin = user.role === 'Admin';

  const load = () => {
    setLoading(true);
    api.members().then(setMembers).finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.addMember({ email, full_name: fullName, password: password || undefined, role });
      setShowAdd(false);
      setEmail(''); setFullName(''); setPassword('');
      onToast('success', 'Member added to workspace.');
      load();
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed adding member');
    }
  };

  const changeRole = async (uid: number, nextRole: UserRole) => {
    try {
      await api.updateMemberRole(uid, nextRole);
      onToast('success', 'Role updated.');
      load();
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed updating role');
    }
  };

  const confirmRemove = async () => {
    if (!removeTarget) return;
    try {
      await api.removeMember(removeTarget.user_id);
      setRemoveTarget(null);
      onToast('success', 'Member removed.');
      load();
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Remove failed');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration / Access"
        title="Team & Members"
        description="Role-based permissions enforced strictly by the FastAPI backend: Admin (full access + deletes), Manager (approve/reject & documents), Member (view, upload, query)."
        actions={
          isAdmin && (
            <Button variant="signal" size="sm" onClick={() => setShowAdd(true)}>
              <UserPlus className="h-3.5 w-3.5" /> Add Member
            </Button>
          )
        }
      />

      {loading ? (
        <SkeletonRows count={4} />
      ) : (
        <div className="overflow-x-auto border-b border-[var(--border)]">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                <th className="py-3 pr-3">Name</th>
                <th className="py-3 pr-3">Email</th>
                <th className="py-3 pr-3">Role</th>
                <th className="py-3 pr-3">Joined</th>
                {isAdmin && <th className="py-3 pl-2 text-right">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {members.map((m) => (
                <tr key={m.user_id}>
                  <td className="py-3 pr-3 font-medium">{m.full_name}</td>
                  <td className="py-3 pr-3 font-mono-num text-xs text-[var(--text-secondary)]">{m.email}</td>
                  <td className="py-3 pr-3">
                    {isAdmin && m.user_id !== user.id ? (
                      <select
                        value={m.role}
                        onChange={(e) => changeRole(m.user_id, e.target.value as UserRole)}
                        className="bg-[var(--bg)] border border-[var(--border-strong)] px-2 py-1 text-xs font-mono-num"
                      >
                        <option value="Admin">Admin</option>
                        <option value="Manager">Manager</option>
                        <option value="Member">Member</option>
                      </select>
                    ) : (
                      <span className="font-mono-num text-xs uppercase tracking-wider text-[var(--signal)]">{m.role}</span>
                    )}
                  </td>
                  <td className="py-3 pr-3 font-mono-num text-xs text-[var(--text-muted)]">{formatDate(m.joined_at)}</td>
                  {isAdmin && (
                    <td className="py-3 pl-2 text-right">
                      {m.user_id !== user.id && (
                        <button onClick={() => setRemoveTarget(m)} className="p-1.5 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer">
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={showAdd} onClose={() => setShowAdd(false)} title="Add Workspace Member">
        <form onSubmit={submit} className="space-y-4">
          <input required placeholder="Full name" value={fullName} onChange={(e) => setFullName(e.target.value)} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm" />
          <input required type="email" placeholder="Work email" value={email} onChange={(e) => setEmail(e.target.value)} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm" />
          <input type="password" minLength={8} placeholder="Initial password (min 8 chars for new account)" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm" />
          <select value={role} onChange={(e) => setRole(e.target.value as UserRole)} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm">
            <option value="Member">Member</option>
            <option value="Manager">Manager</option>
            <option value="Admin">Admin</option>
          </select>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowAdd(false)}>Cancel</Button>
            <Button type="submit" variant="signal" size="sm">Add Member</Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!removeTarget}
        title="Remove Member"
        message={`Revoke ${removeTarget?.full_name}'s access to this workspace?`}
        confirmLabel="Remove"
        danger
        onConfirm={confirmRemove}
        onCancel={() => setRemoveTarget(null)}
      />
    </div>
  );
}

export function ActivityLogsPage() {
  const [items, setItems] = useState<Array<{ id: number; user_name: string | null; module: string; action: string; summary: string; created_at: string }>>([]);
  const [total, setTotal] = useState(0);
  const [moduleFilter, setModuleFilter] = useState('all');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api.activityLogs({ module: moduleFilter, page_size: 50 }).then((r) => {
      setItems(r.items);
      setTotal(r.total);
    }).finally(() => setLoading(false));
  }, [moduleFilter]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration / Audit Trail"
        title="Activity Logs"
        description={`${total} recorded workspace events across authentication, invoices, knowledge, and administration.`}
        actions={
          <select value={moduleFilter} onChange={(e) => setModuleFilter(e.target.value)} className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase">
            <option value="all">All Modules</option>
            <option value="auth">Auth</option>
            <option value="invoice">Invoice</option>
            <option value="knowledge">Knowledge</option>
            <option value="admin">Admin</option>
          </select>
        }
      />

      {loading ? (
        <SkeletonRows count={6} />
      ) : (
        <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
          {items.map((ev) => (
            <div key={ev.id} className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <div className="text-sm text-[var(--text)]">{ev.summary}</div>
                <div className="mt-0.5 font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                  {ev.module} · {ev.action} · {ev.user_name || 'System'}
                </div>
              </div>
              <span className="font-mono-num text-xs text-[var(--text-muted)] shrink-0">{formatRelativeTime(ev.created_at)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function SettingsPage({
  user,
  dark,
  onToggleTheme,
  onToast,
}: {
  user: UserProfile;
  dark: boolean;
  onToggleTheme: () => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [settings, setSettings] = useState<WorkspaceSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const isAdmin = user.role === 'Admin';

  useEffect(() => {
    api.workspaceSettings().then(setSettings).catch(() => {});
  }, []);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!settings) return;
    setSaving(true);
    try {
      const updated = await api.updateWorkspaceSettings({
        company_name: settings.company_name,
        default_currency: settings.default_currency,
        gst_enabled: settings.gst_enabled,
        chunk_size: Number(settings.chunk_size),
        chunk_overlap: Number(settings.chunk_overlap),
        top_k: Number(settings.top_k),
        similarity_threshold: Number(settings.similarity_threshold),
        confirmation_ttl_seconds: Number(settings.confirmation_ttl_seconds),
      });
      setSettings(updated);
      onToast('success', 'Workspace settings saved.');
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-8 max-w-3xl">
      <PageHeader
        eyebrow="Administration / Preferences"
        title="Settings"
        description="Configure workspace identity, currency, RAG retrieval tuning, and confirmation safety TTL."
      />

      <div className="border-y border-[var(--border)] py-5 flex items-center justify-between">
        <div>
          <div className="font-medium text-sm">Appearance Theme</div>
          <div className="text-xs text-[var(--text-muted)]">Switch between Obsidian Dark and Alabaster Editorial Light</div>
        </div>
        <Button variant="secondary" size="sm" onClick={onToggleTheme}>
          {dark ? 'Switch to Light' : 'Switch to Dark'}
        </Button>
      </div>

      {settings && (
        <form onSubmit={save} className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Workspace Name</label>
              <input disabled={!isAdmin} value={settings.company_name} onChange={(e) => setSettings({ ...settings, company_name: e.target.value })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm disabled:opacity-60" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Default Currency</label>
              <select disabled={!isAdmin} value={settings.default_currency} onChange={(e) => setSettings({ ...settings, default_currency: e.target.value })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm disabled:opacity-60">
                <option value="INR">INR (₹)</option>
                <option value="USD">USD ($)</option>
                <option value="EUR">EUR (€)</option>
                <option value="GBP">GBP (£)</option>
              </select>
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Chunk Size (tokens)</label>
              <input type="number" disabled={!isAdmin} value={settings.chunk_size} onChange={(e) => setSettings({ ...settings, chunk_size: Number(e.target.value) })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num disabled:opacity-60" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Chunk Overlap (tokens)</label>
              <input type="number" disabled={!isAdmin} value={settings.chunk_overlap} onChange={(e) => setSettings({ ...settings, chunk_overlap: Number(e.target.value) })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num disabled:opacity-60" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">RAG Top-K Chunks</label>
              <input type="number" disabled={!isAdmin} value={settings.top_k} onChange={(e) => setSettings({ ...settings, top_k: Number(e.target.value) })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num disabled:opacity-60" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Similarity Threshold</label>
              <input type="number" step="0.01" min="0" max="1" disabled={!isAdmin} value={settings.similarity_threshold} onChange={(e) => setSettings({ ...settings, similarity_threshold: Number(e.target.value) })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num disabled:opacity-60" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Confirmation TTL (seconds)</label>
              <input type="number" disabled={!isAdmin} value={settings.confirmation_ttl_seconds} onChange={(e) => setSettings({ ...settings, confirmation_ttl_seconds: Number(e.target.value) })} className="w-full bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num disabled:opacity-60" />
            </div>
            <label className="flex items-center gap-3 pt-5 text-sm cursor-pointer">
              <input type="checkbox" disabled={!isAdmin} checked={settings.gst_enabled} onChange={(e) => setSettings({ ...settings, gst_enabled: e.target.checked })} />
              Enable GST Compliance Validation
            </label>
          </div>
          {isAdmin ? (
            <Button type="submit" variant="signal" disabled={saving}>
              <Save className="h-3.5 w-3.5" /> {saving ? 'Saving…' : 'Save Workspace Settings'}
            </Button>
          ) : (
            <p className="text-xs text-[var(--text-muted)]">Only Admins can modify workspace settings.</p>
          )}
        </form>
      )}
    </div>
  );
}
