import { useEffect, useMemo, useState } from 'react';
import {
  Database,
  Inbox,
  Layers,
  Loader2,
  Mail,
  Mic,
  Plug,
  Plus,
  RefreshCw,
  Save,
  Settings2,
  ShieldAlert,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { IntegrationStatus } from '../types/ecosystem';
import {
  Button,
  Drawer,
  EmptyState,
  PageHeader,
  SkeletonRows,
} from '../components/ui/Primitives';

function providerIcon(provider: string) {
  const p = provider.toLowerCase();
  if (p.includes('gemini') || p.includes('ai')) return Sparkles;
  if (p.includes('chroma') || p.includes('vector')) return Layers;
  if (p.includes('sqlite') || p.includes('db') || p.includes('database')) return Database;
  if (p.includes('smtp')) return Mail;
  if (p.includes('imap') || p.includes('email')) return Inbox;
  if (p.includes('audio') || p.includes('transcri') || p.includes('whisper') || p.includes('speech')) return Mic;
  return Plug;
}

function statusMeta(status: string): { fg: string; bg: string; dot: string } {
  const s = status.toLowerCase();
  if (['active', 'connected', 'ready', 'healthy', 'online', 'operational', 'configured', 'enabled'].includes(s)) {
    return { fg: 'var(--emerald)', bg: 'var(--emerald-soft)', dot: 'var(--emerald)' };
  }
  if (['degraded', 'unconfigured', 'not_configured', 'pending', 'partial', 'warning', 'idle'].includes(s)) {
    return { fg: 'var(--amber)', bg: 'var(--amber-soft)', dot: 'var(--amber)' };
  }
  if (['error', 'failed', 'offline', 'disconnected'].includes(s)) {
    return { fg: 'var(--rose)', bg: 'var(--rose-soft)', dot: 'var(--rose)' };
  }
  return { fg: 'var(--text-muted)', bg: 'var(--bg-subtle)', dot: 'var(--text-muted)' };
}

function isSensitiveKey(k: string): boolean {
  return /password|secret|token|api_?key|credential/i.test(k);
}

function formatDetailValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (isSensitiveKey(key) && typeof value === 'string' && value.length > 0) return '•••••••• (env-managed)';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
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
        checked ? 'border-[var(--emerald)]' : 'border-[var(--border-strong)] bg-[var(--bg)]'
      }`}
      style={{ backgroundColor: checked ? 'var(--emerald-soft)' : undefined }}
    >
      <span
        className={`inline-block h-3 w-3 transition-transform ${checked ? 'translate-x-4.5' : 'translate-x-0.5'}`}
        style={{ backgroundColor: checked ? 'var(--emerald)' : 'var(--text-muted)' }}
      />
    </button>
  );
}

export function IntegrationsPage({
  userRole,
  onToast,
}: {
  userRole: UserRole;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [items, setItems] = useState<IntegrationStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [togglingProvider, setTogglingProvider] = useState<string | null>(null);

  // Config Drawer
  const [selected, setSelected] = useState<IntegrationStatus | null>(null);
  const [draftEnabled, setDraftEnabled] = useState(true);
  const [configRows, setConfigRows] = useState<Array<{ key: string; value: string }>>([]);
  const [newKey, setNewKey] = useState('');
  const [newValue, setNewValue] = useState('');
  const [saving, setSaving] = useState(false);

  const isAdmin = roleRank(userRole) >= 3;

  const load = async () => {
    setLoading(true);
    try {
      const res = await ecoApi.integrations();
      setItems(res);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed loading integrations');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const summary = useMemo(() => {
    const total = items.length;
    const configured = items.filter((i) => i.configured).length;
    const enabled = items.filter((i) => i.is_enabled).length;
    return { total, configured, enabled, needsSetup: total - configured };
  }, [items]);

  const openConfigDrawer = (item: IntegrationStatus) => {
    setSelected(item);
    setDraftEnabled(item.is_enabled);
    const editableEntries = Object.entries(item.details || {})
      .filter(([k, v]) => !isSensitiveKey(k) && (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean'))
      .map(([key, value]) => ({ key, value: String(value) }));
    setConfigRows(editableEntries);
    setNewKey('');
    setNewValue('');
  };

  const handleQuickToggle = async (item: IntegrationStatus) => {
    if (!isAdmin) return;
    setTogglingProvider(item.provider);
    try {
      const updated = await ecoApi.updateIntegration(item.provider, { is_enabled: !item.is_enabled });
      setItems((prev) => prev.map((it) => (it.provider === updated.provider ? updated : it)));
      if (selected?.provider === updated.provider) {
        setSelected(updated);
        setDraftEnabled(updated.is_enabled);
      }
      onToast('info', `${updated.label} ${updated.is_enabled ? 'enabled' : 'disabled'}.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed updating integration');
    } finally {
      setTogglingProvider(null);
    }
  };

  const addConfigRow = () => {
    const cleanKey = newKey.trim();
    if (!cleanKey) return;
    if (isSensitiveKey(cleanKey)) {
      onToast('error', 'Do not store passwords, API keys, or secrets in workspace config. Use server environment variables.');
      return;
    }
    if (configRows.some((r) => r.key === cleanKey)) {
      onToast('error', `Key "${cleanKey}" already exists.`);
      return;
    }
    setConfigRows((prev) => [...prev, { key: cleanKey, value: newValue.trim() }]);
    setNewKey('');
    setNewValue('');
  };

  const handleSaveConfig = async () => {
    if (!selected || !isAdmin) return;
    setSaving(true);
    const configPayload: Record<string, unknown> = {};
    configRows.forEach((r) => {
      const k = r.key.trim();
      if (!k || isSensitiveKey(k)) return;
      if (r.value === 'true') configPayload[k] = true;
      else if (r.value === 'false') configPayload[k] = false;
      else if (r.value !== '' && !Number.isNaN(Number(r.value)) && /^-?\d+(\.\d+)?$/.test(r.value.trim())) {
        configPayload[k] = Number(r.value);
      } else {
        configPayload[k] = r.value;
      }
    });
    try {
      const updated = await ecoApi.updateIntegration(selected.provider, {
        is_enabled: draftEnabled,
        config: configPayload,
      });
      setItems((prev) => prev.map((it) => (it.provider === updated.provider ? updated : it)));
      setSelected(updated);
      onToast('success', `Saved configuration for ${updated.label}.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed saving configuration');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Platform / Connectivity"
        title="Integrations Hub"
        description="Live diagnostic telemetry for core AI, persistence, vector storage, email dispatch, IMAP sync, and audio transcription adapters."
        actions={
          <Button variant="secondary" size="sm" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> Refresh Status
          </Button>
        }
      />

      {/* Summary Hairline Strip */}
      <section className="grid grid-cols-2 lg:grid-cols-4 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
        {[
          { label: 'Total Providers', value: String(summary.total), sub: 'Platform adapters', color: 'var(--text)' },
          { label: 'Configured', value: String(summary.configured), sub: 'Environment ready', color: 'var(--emerald)' },
          { label: 'Enabled', value: String(summary.enabled), sub: 'Active in workspace', color: 'var(--signal)' },
          { label: 'Needs Setup', value: String(summary.needsSetup), sub: 'Missing env config', color: summary.needsSetup > 0 ? 'var(--amber)' : 'var(--text-muted)' },
        ].map((k) => (
          <div key={k.label} className="py-5 px-4 first:pl-0 last:pr-0">
            <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">{k.label}</div>
            <div className="mt-1.5 font-display text-3xl font-semibold font-mono-num tracking-[-0.03em]" style={{ color: k.color }}>
              {k.value}
            </div>
            <div className="mt-0.5 text-xs text-[var(--text-muted)]">{k.sub}</div>
          </div>
        ))}
      </section>

      {!isAdmin && (
        <div
          className="flex items-center gap-2.5 px-4 py-3 text-xs border border-[var(--amber)]/30 text-[var(--amber)]"
          style={{ backgroundColor: 'var(--amber-soft)' }}
        >
          <ShieldAlert className="h-4 w-4 shrink-0" />
          Admin privileges are required to enable, disable, or modify integration settings.
        </div>
      )}

      {/* Hairline Grid */}
      {loading ? (
        <SkeletonRows count={6} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Plug className="h-7 w-7" />}
          title="No integrations reported"
          description="Verify the backend integrations router is running and refresh status."
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 border-t border-l border-[var(--border)]">
          {items.map((item) => {
            const Icon = providerIcon(item.provider);
            const sm = statusMeta(item.status);
            const previewDetails = Object.entries(item.details || {}).slice(0, 3);

            return (
              <div
                key={item.provider}
                className="border-r border-b border-[var(--border)] p-6 flex flex-col justify-between gap-6 bg-[var(--surface)]/30 hover:bg-[var(--surface-elevated)] transition-colors"
              >
                <div className="space-y-4">
                  {/* Top Row */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="p-2.5 border border-[var(--border-strong)] bg-[var(--bg)] text-[var(--signal)]">
                      <Icon className="h-4 w-4" />
                    </div>
                    <div className="flex items-center gap-2">
                      <span
                        className="inline-flex items-center gap-1.5 px-2.5 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                        style={{ backgroundColor: sm.bg, color: sm.fg }}
                      >
                        <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: sm.dot }} />
                        {item.status.replace(/_/g, ' ')}
                      </span>
                    </div>
                  </div>

                  {/* Title & Desc */}
                  <div>
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                      {item.provider}
                    </div>
                    <h3 className="mt-1 font-display text-xl font-medium text-[var(--text)]">{item.label}</h3>
                    <p className="mt-1.5 text-sm text-[var(--text-secondary)] leading-relaxed">
                      {item.description}
                    </p>
                  </div>

                  {/* Telemetry Preview */}
                  {previewDetails.length > 0 && (
                    <div className="space-y-1.5 pt-3 border-t border-[var(--border)]">
                      {previewDetails.map(([k, v]) => (
                        <div key={k} className="flex items-center justify-between gap-3 text-xs">
                          <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)] truncate">
                            {k.replace(/_/g, ' ')}
                          </span>
                          <span className="font-mono-num text-[11px] text-[var(--text)] truncate max-w-[170px]">
                            {formatDetailValue(k, v)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Footer Actions */}
                <div className="flex items-center justify-between gap-3 pt-4 border-t border-[var(--border)]">
                  <div className="flex items-center gap-2.5">
                    <Toggle
                      checked={item.is_enabled}
                      disabled={!isAdmin || togglingProvider === item.provider}
                      label={`Toggle ${item.label}`}
                      onChange={() => void handleQuickToggle(item)}
                    />
                    <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                      {item.is_enabled ? 'Enabled' : 'Disabled'}
                      {' · '}
                      <span style={{ color: item.configured ? 'var(--emerald)' : 'var(--amber)' }}>
                        {item.configured ? 'Configured' : 'Setup Needed'}
                      </span>
                    </span>
                  </div>
                  <Button variant="ghost" size="sm" onClick={() => openConfigDrawer(item)}>
                    <Settings2 className="h-3.5 w-3.5" /> Configure
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Config Drawer */}
      <Drawer
        open={!!selected}
        onClose={() => setSelected(null)}
        title={selected?.label || 'Integration Configuration'}
        subtitle={selected ? `PROVIDER · ${selected.provider.toUpperCase()}` : undefined}
        widthClass="max-w-lg"
      >
        {selected && (
          <div className="p-6 space-y-6">
            <div className="flex items-center justify-between pb-4 border-b border-[var(--border)]">
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                  Workspace Status
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <span
                    className="inline-flex items-center gap-1.5 px-2.5 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                    style={{
                      backgroundColor: statusMeta(selected.status).bg,
                      color: statusMeta(selected.status).fg,
                    }}
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: statusMeta(selected.status).dot }} />
                    {selected.status.replace(/_/g, ' ')}
                  </span>
                  <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)]">
                    {selected.configured ? 'Configured' : 'Not Configured'}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2.5">
                <span className="font-mono-num text-[10px] uppercase text-[var(--text-secondary)]">
                  {draftEnabled ? 'Enabled' : 'Disabled'}
                </span>
                <Toggle
                  checked={draftEnabled}
                  disabled={!isAdmin}
                  label="Enable integration"
                  onChange={setDraftEnabled}
                />
              </div>
            </div>

            <p className="text-sm text-[var(--text-secondary)] leading-relaxed">{selected.description}</p>

            {/* Live Server Details */}
            <section className="space-y-2.5">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                Live Diagnostics
              </div>
              {Object.keys(selected.details || {}).length === 0 ? (
                <p className="text-xs text-[var(--text-muted)]">No diagnostic attributes reported.</p>
              ) : (
                <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
                  {Object.entries(selected.details).map(([k, v]) => (
                    <div key={k} className="flex items-start justify-between gap-4 py-2.5 text-xs">
                      <span className="font-mono-num uppercase text-[var(--text-muted)]">{k.replace(/_/g, ' ')}</span>
                      <span className="font-mono-num text-[var(--text)] text-right break-all">
                        {formatDetailValue(k, v)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Editable Non-Secret Config */}
            <section className="space-y-3 pt-4 border-t border-[var(--border)]">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                Non-Secret Workspace Overrides
              </div>
              <p className="text-[11px] text-[var(--text-muted)] leading-relaxed">
                Secrets, API keys, and passwords are never stored in browser forms — manage credentials strictly via server environment variables.
              </p>

              <div className="space-y-2">
                {configRows.map((row, idx) => (
                  <div key={`${row.key}-${idx}`} className="flex items-center gap-2">
                    <input
                      value={row.key}
                      disabled
                      className="w-2/5 bg-[var(--bg-subtle)] border border-[var(--border)] px-2.5 py-1.5 text-xs font-mono-num text-[var(--text-secondary)]"
                    />
                    <input
                      value={row.value}
                      disabled={!isAdmin}
                      onChange={(e) => {
                        const val = e.target.value;
                        setConfigRows((prev) => prev.map((r, i) => (i === idx ? { ...r, value: val } : r)));
                      }}
                      className="flex-1 bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs font-mono-num"
                    />
                    {isAdmin && (
                      <button
                        type="button"
                        onClick={() => setConfigRows((prev) => prev.filter((_, i) => i !== idx))}
                        className="p-1.5 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer"
                        aria-label={`Remove ${row.key}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>

              {isAdmin && (
                <div className="flex items-center gap-2 pt-1">
                  <input
                    value={newKey}
                    onChange={(e) => setNewKey(e.target.value)}
                    placeholder="config_key"
                    className="w-2/5 bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs font-mono-num"
                  />
                  <input
                    value={newValue}
                    onChange={(e) => setNewValue(e.target.value)}
                    placeholder="value"
                    className="flex-1 bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs font-mono-num"
                  />
                  <Button type="button" variant="secondary" size="sm" onClick={addConfigRow}>
                    <Plus className="h-3.5 w-3.5" />
                  </Button>
                </div>
              )}
            </section>

            <div className="flex justify-end gap-2 pt-4 border-t border-[var(--border)]">
              <Button variant="ghost" size="sm" onClick={() => setSelected(null)}>
                Close
              </Button>
              {isAdmin && (
                <Button variant="signal" size="sm" onClick={() => void handleSaveConfig()} disabled={saving}>
                  {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  Save Configuration
                </Button>
              )}
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
