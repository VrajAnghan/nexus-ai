import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import {
  AlertTriangle,
  Bell,
  Check,
  CheckCheck,
  Info,
  RefreshCw,
  ShieldAlert,
  SlidersHorizontal,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatDate, formatRelativeTime, roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { NotificationPreference, NotificationRecord, NotificationRule } from '../types/ecosystem';
import { Button, EmptyState, PageHeader, SkeletonRows } from '../components/ui/Primitives';

type TabKey = 'inbox' | 'preferences' | 'rules';

const CATEGORIES = ['all', 'invoice', 'document', 'workflow', 'risk', 'email', 'meeting', 'system'] as const;
const SEVERITIES = ['info', 'warning', 'critical'] as const;

function severityStyle(sev: string): { fg: string; bg: string } {
  const s = sev.toLowerCase();
  if (s === 'critical') return { fg: 'var(--rose)', bg: 'var(--rose-soft)' };
  if (s === 'warning') return { fg: 'var(--amber)', bg: 'var(--amber-soft)' };
  return { fg: 'var(--signal)', bg: 'var(--signal-soft)' };
}

function SeverityIcon({ severity }: { severity: string }) {
  if (severity === 'critical') return <ShieldAlert className="h-4 w-4" style={{ color: 'var(--rose)' }} />;
  if (severity === 'warning') return <AlertTriangle className="h-4 w-4" style={{ color: 'var(--amber)' }} />;
  return <Info className="h-4 w-4" style={{ color: 'var(--signal)' }} />;
}

function Toggle({
  checked,
  disabled,
  onChange,
  label,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (next: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center border transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
        checked ? 'border-[var(--signal)]' : 'border-[var(--border-strong)] bg-[var(--bg)]'
      }`}
      style={{ backgroundColor: checked ? 'var(--signal-soft)' : undefined }}
    >
      <span
        className={`inline-block h-3 w-3 transition-transform ${checked ? 'translate-x-4.5' : 'translate-x-0.5'}`}
        style={{ backgroundColor: checked ? 'var(--signal)' : 'var(--text-muted)' }}
      />
    </button>
  );
}

export function NotificationsPage({
  userRole,
  onUnreadChange,
  onToast,
}: {
  userRole: UserRole;
  onUnreadChange: (count: number) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [tab, setTab] = useState<TabKey>('inbox');
  const [items, setItems] = useState<NotificationRecord[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [category, setCategory] = useState<string>('all');
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [loading, setLoading] = useState(true);

  const [prefs, setPrefs] = useState<NotificationPreference[]>([]);
  const [loadingPrefs, setLoadingPrefs] = useState(false);
  const [savingPrefCat, setSavingPrefCat] = useState<string | null>(null);

  const [rules, setRules] = useState<NotificationRule[]>([]);
  const [loadingRules, setLoadingRules] = useState(false);
  const [togglingRuleId, setTogglingRuleId] = useState<number | null>(null);

  const canManage = roleRank(userRole) >= 2;

  const loadInbox = async () => {
    setLoading(true);
    try {
      const res = await ecoApi.notifications({
        category: category !== 'all' ? category : undefined,
        unread_only: unreadOnly || undefined,
      });
      setItems(res.items);
      setUnreadCount(res.unread_count);
      onUnreadChange(res.unread_count);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed to load notifications');
    } finally {
      setLoading(false);
    }
  };

  const loadPreferences = async () => {
    setLoadingPrefs(true);
    try {
      const res = await ecoApi.notificationPreferences();
      setPrefs(res);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed to load preferences');
    } finally {
      setLoadingPrefs(false);
    }
  };

  const loadRules = async () => {
    setLoadingRules(true);
    try {
      const res = await ecoApi.notificationRules();
      setRules(res);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed to load alert rules');
    } finally {
      setLoadingRules(false);
    }
  };

  useEffect(() => {
    void loadInbox();
  }, [category, unreadOnly]);

  useEffect(() => {
    if (tab === 'preferences') void loadPreferences();
    if (tab === 'rules') void loadRules();
  }, [tab]);

  const handleMarkRead = async (id: number) => {
    try {
      await ecoApi.markNotificationRead(id);
      setItems((prev) =>
        prev
          .map((n) => (n.id === id ? { ...n, is_read: true } : n))
          .filter((n) => (unreadOnly ? !n.is_read : true)),
      );
      const nextUnread = Math.max(0, unreadCount - 1);
      setUnreadCount(nextUnread);
      onUnreadChange(nextUnread);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed to mark notification read');
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await ecoApi.markAllNotificationsRead();
      setItems((prev) => (unreadOnly ? [] : prev.map((n) => ({ ...n, is_read: true }))));
      setUnreadCount(0);
      onUnreadChange(0);
      onToast('success', 'All notifications marked as read.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed marking all read');
    }
  };

  const updatePref = async (updated: NotificationPreference) => {
    setSavingPrefCat(updated.category);
    try {
      const saved = await ecoApi.updateNotificationPreference(updated);
      setPrefs((prev) => prev.map((p) => (p.category === saved.category ? saved : p)));
      onToast('success', `Saved preference for ${saved.category}.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed updating preference');
    } finally {
      setSavingPrefCat(null);
    }
  };

  const toggleRule = async (rule: NotificationRule) => {
    if (!canManage) return;
    setTogglingRuleId(rule.id);
    try {
      const saved = await ecoApi.toggleNotificationRule(rule.id, !rule.is_active);
      setRules((prev) => prev.map((r) => (r.id === saved.id ? saved : r)));
      onToast('info', `${saved.name} ${saved.is_active ? 'enabled' : 'disabled'}.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed toggling rule');
    } finally {
      setTogglingRuleId(null);
    }
  };

  const tabs: Array<{ key: TabKey; label: string; count?: number }> = [
    { key: 'inbox', label: 'Inbox', count: unreadCount },
    { key: 'preferences', label: 'Preferences' },
    { key: 'rules', label: 'Alert Rules' },
  ];

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Signals / Alert Service"
        title="Notifications & Alerts"
        description="Real-time operational feed, per-category delivery preferences, and Manager+ workspace alert rules."
        actions={
          <>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                if (tab === 'inbox') void loadInbox();
                else if (tab === 'preferences') void loadPreferences();
                else void loadRules();
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </Button>
            {tab === 'inbox' && unreadCount > 0 && (
              <Button variant="signal" size="sm" onClick={handleMarkAllRead}>
                <CheckCheck className="h-3.5 w-3.5" /> Mark All Read ({unreadCount})
              </Button>
            )}
          </>
        }
      />

      {/* Tabs */}
      <div className="flex items-center gap-8 border-b border-[var(--border)]">
        {tabs.map((t) => {
          const active = tab === t.key;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`relative pb-3.5 text-xs font-mono-num uppercase tracking-[0.16em] transition-colors cursor-pointer ${
                active ? 'text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
              }`}
            >
              {t.label}
              {typeof t.count === 'number' && t.count > 0 && (
                <span
                  className="ml-2 px-1.5 py-0.5 text-[10px]"
                  style={{ backgroundColor: 'var(--signal-soft)', color: 'var(--signal)' }}
                >
                  {t.count}
                </span>
              )}
              {active && (
                <motion.span
                  layoutId="notifications-tab"
                  className="absolute left-0 right-0 bottom-0 h-[2px] bg-[var(--signal)]"
                />
              )}
            </button>
          );
        })}
      </div>

      {tab === 'inbox' && (
        <div className="space-y-6">
          {/* Category Filter Bar + Unread Only */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap gap-1.5">
              {CATEGORIES.map((cat) => {
                const active = category === cat;
                return (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategory(cat)}
                    className={`px-3 py-1.5 font-mono-num text-[11px] uppercase tracking-wider border transition-colors cursor-pointer ${
                      active
                        ? 'border-[var(--signal)] text-[var(--signal)]'
                        : 'border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)]'
                    }`}
                    style={{ backgroundColor: active ? 'var(--signal-soft)' : 'transparent' }}
                  >
                    {cat}
                  </button>
                );
              })}
            </div>
            <label className="inline-flex items-center gap-2.5 text-xs font-mono-num uppercase tracking-wider text-[var(--text-secondary)] cursor-pointer shrink-0">
              <Toggle
                checked={unreadOnly}
                onChange={setUnreadOnly}
                label="Unread only"
              />
              Unread only
            </label>
          </div>

          {loading ? (
            <SkeletonRows count={5} />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<Bell className="h-6 w-6" />}
              title={unreadOnly ? 'All caught up' : 'No notifications found'}
              description={
                unreadOnly
                  ? 'You have no unread alerts matching this filter.'
                  : 'Operational events from invoices, documents, risks, workflows, emails, and meetings will appear here.'
              }
            />
          ) : (
            <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
              {items.map((n) => {
                const sev = severityStyle(n.severity);
                return (
                  <div
                    key={n.id}
                    className={`flex flex-col sm:flex-row sm:items-start justify-between gap-4 py-4 px-4 transition-colors ${
                      n.is_read ? 'opacity-75 hover:opacity-100' : 'bg-[var(--surface)]'
                    }`}
                    style={{
                      borderLeft: n.is_read ? '2px solid transparent' : `2px solid ${sev.fg}`,
                    }}
                  >
                    <div className="flex items-start gap-3.5 min-w-0">
                      <div className="mt-0.5 shrink-0">
                        <SeverityIcon severity={n.severity} />
                      </div>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono-num text-[10px] uppercase tracking-wider px-2 py-0.5 border border-[var(--border-strong)] text-[var(--text-secondary)]">
                            {n.category}
                          </span>
                          <span
                            className="font-mono-num text-[10px] uppercase tracking-wider px-2 py-0.5"
                            style={{ backgroundColor: sev.bg, color: sev.fg }}
                          >
                            {n.severity}
                          </span>
                          {!n.is_read && (
                            <span className="h-1.5 w-1.5 rounded-full bg-[var(--signal)]" />
                          )}
                          <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                            {formatRelativeTime(n.created_at)} · {formatDate(n.created_at)}
                          </span>
                        </div>
                        <h3 className={`text-sm font-medium ${n.is_read ? 'text-[var(--text-secondary)]' : 'text-[var(--text)]'}`}>
                          {n.title}
                        </h3>
                        <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{n.message}</p>
                        {n.entity_type && n.entity_id && (
                          <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] pt-0.5">
                            REF: {n.entity_type} #{n.entity_id}
                          </div>
                        )}
                      </div>
                    </div>
                    <div className="shrink-0 flex items-center gap-2 self-end sm:self-start">
                      {!n.is_read && (
                        <Button variant="ghost" size="sm" onClick={() => handleMarkRead(n.id)}>
                          <Check className="h-3.5 w-3.5" /> Mark Read
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {tab === 'preferences' && (
        <div className="space-y-5">
          <div className="flex items-start gap-3 border-l-2 border-[var(--signal)] pl-4 py-1 text-xs text-[var(--text-secondary)]">
            <SlidersHorizontal className="h-4 w-4 text-[var(--signal)] shrink-0 mt-0.5" />
            <span>
              Configure in-app and email delivery per alert category. Email delivery requires SMTP configuration in the Integrations Hub.
            </span>
          </div>

          {loadingPrefs ? (
            <SkeletonRows count={6} />
          ) : prefs.length === 0 ? (
            <EmptyState
              icon={<SlidersHorizontal className="h-6 w-6" />}
              title="No preference rows found"
              description="Category notification preferences will appear here once initialized."
            />
          ) : (
            <div className="overflow-x-auto border-b border-[var(--border)]">
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                    <th className="py-3 pr-4">Category</th>
                    <th className="py-3 px-4 text-center">In-App</th>
                    <th className="py-3 px-4 text-center">Email</th>
                    <th className="py-3 pl-4">Minimum Severity</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {prefs.map((p) => {
                    const busy = savingPrefCat === p.category;
                    return (
                      <tr key={p.category} className="hover:bg-[var(--surface-elevated)] transition-colors">
                        <td className="py-4 pr-4">
                          <span className="font-mono-num text-xs uppercase tracking-wider text-[var(--text)]">
                            {p.category}
                          </span>
                        </td>
                        <td className="py-4 px-4 text-center">
                          <Toggle
                            checked={p.in_app_enabled}
                            disabled={busy}
                            label={`${p.category} in-app notifications`}
                            onChange={(next) => void updatePref({ ...p, in_app_enabled: next })}
                          />
                        </td>
                        <td className="py-4 px-4 text-center">
                          <Toggle
                            checked={p.email_enabled}
                            disabled={busy}
                            label={`${p.category} email notifications`}
                            onChange={(next) => void updatePref({ ...p, email_enabled: next })}
                          />
                        </td>
                        <td className="py-4 pl-4">
                          <select
                            value={p.min_severity}
                            disabled={busy}
                            onChange={(e) => void updatePref({ ...p, min_severity: e.target.value })}
                            className="bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs font-mono-num uppercase tracking-wider"
                          >
                            {SEVERITIES.map((s) => (
                              <option key={s} value={s}>
                                {s}
                              </option>
                            ))}
                          </select>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'rules' && (
        <div className="space-y-5">
          {!canManage && (
            <div
              className="flex items-center gap-2.5 px-4 py-3 text-xs border border-[var(--amber)]/30 text-[var(--amber)]"
              style={{ backgroundColor: 'var(--amber-soft)' }}
            >
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Manager or Admin role is required to toggle workspace alert rules.
            </div>
          )}

          {loadingRules ? (
            <SkeletonRows count={5} />
          ) : rules.length === 0 ? (
            <EmptyState
              icon={<ShieldAlert className="h-6 w-6" />}
              title="No alert rules configured"
              description="Workspace routing rules will appear here once created."
            />
          ) : (
            <div className="overflow-x-auto border-b border-[var(--border)]">
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                    <th className="py-3 pr-4">Rule</th>
                    <th className="py-3 px-4">Event Trigger</th>
                    <th className="py-3 px-4">Category</th>
                    <th className="py-3 px-4">Severity</th>
                    <th className="py-3 px-4">Target Role</th>
                    <th className="py-3 pl-4 text-right">Enabled</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {rules.map((r) => {
                    const sev = severityStyle(r.severity);
                    return (
                      <tr key={r.id} className="hover:bg-[var(--surface-elevated)] transition-colors">
                        <td className="py-4 pr-4 font-medium text-[var(--text)]">{r.name}</td>
                        <td className="py-4 px-4 font-mono-num text-xs text-[var(--signal)]">{r.event_type}</td>
                        <td className="py-4 px-4 font-mono-num text-xs uppercase tracking-wider text-[var(--text-secondary)]">
                          {r.category}
                        </td>
                        <td className="py-4 px-4">
                          <span
                            className="inline-flex px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                            style={{ backgroundColor: sev.bg, color: sev.fg }}
                          >
                            {r.severity}
                          </span>
                        </td>
                        <td className="py-4 px-4 font-mono-num text-xs uppercase tracking-wider text-[var(--text-muted)]">
                          {r.target_role}
                        </td>
                        <td className="py-4 pl-4 text-right">
                          <div className="inline-flex justify-end">
                            <Toggle
                              checked={r.is_active}
                              disabled={!canManage || togglingRuleId === r.id}
                              label={`Toggle ${r.name}`}
                              onChange={() => void toggleRule(r)}
                            />
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
