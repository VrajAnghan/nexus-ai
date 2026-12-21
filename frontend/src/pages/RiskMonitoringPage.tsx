import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  Loader2,
  RotateCcw,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatDate, formatRelativeTime, roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { RiskAlertRecord } from '../types/ecosystem';
import { Button, EmptyState, PageHeader, SkeletonRows } from '../components/ui/Primitives';

const SEVERITY_META: Record<
  'critical' | 'high' | 'medium' | 'low',
  { label: string; color: string; bg: string; desc: string }
> = {
  critical: { label: 'Critical', color: 'var(--rose)', bg: 'var(--rose-soft)', desc: 'Immediate review' },
  high: { label: 'High', color: 'var(--amber)', bg: 'var(--amber-soft)', desc: 'Elevated risk signal' },
  medium: { label: 'Medium', color: 'var(--signal)', bg: 'var(--signal-soft)', desc: 'Verify before payout' },
  low: { label: 'Low', color: 'var(--text-secondary)', bg: 'var(--bg-subtle)', desc: 'Informational flag' },
};

const STATUS_BADGE: Record<string, { fg: string; bg: string }> = {
  open: { fg: 'var(--amber)', bg: 'var(--amber-soft)' },
  reviewed: { fg: 'var(--signal)', bg: 'var(--signal-soft)' },
  resolved: { fg: 'var(--emerald)', bg: 'var(--emerald-soft)' },
  dismissed: { fg: 'var(--text-muted)', bg: 'var(--bg-subtle)' },
};

export function RiskMonitoringPage({
  userRole,
  onSelectInvoice,
  onToast,
}: {
  userRole: UserRole;
  onSelectInvoice: (id: number) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [alerts, setAlerts] = useState<RiskAlertRecord[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [statusFilter, setStatusFilter] = useState<string>('open');
  const [severityFilter, setSeverityFilter] = useState<string>('all');
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [updatingId, setUpdatingId] = useState<number | null>(null);
  const [expandedEvidence, setExpandedEvidence] = useState<Record<number, boolean>>({});

  const canManage = roleRank(userRole) >= 2;

  const load = async () => {
    setLoading(true);
    try {
      const res = await ecoApi.riskAlerts({
        status: statusFilter !== 'all' ? statusFilter : undefined,
        severity: severityFilter !== 'all' ? severityFilter : undefined,
        category: categoryFilter !== 'all' ? categoryFilter : undefined,
      });
      setAlerts(res.items);
      setCounts(res.counts || {});
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed loading risk alerts');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, [statusFilter, severityFilter, categoryFilter]);

  const categories = useMemo(() => {
    const set = new Set<string>();
    alerts.forEach((a) => {
      if (a.category) set.add(a.category);
    });
    if (categoryFilter !== 'all') set.add(categoryFilter);
    return ['all', ...Array.from(set).sort()];
  }, [alerts, categoryFilter]);

  const handleScan = async () => {
    setScanning(true);
    try {
      const res = await ecoApi.scanRisks();
      onToast(
        'success',
        `Scan complete: checked ${res.scanned} records, ${res.created} new alert${res.created === 1 ? '' : 's'} (${res.total_open} open).`,
      );
      await load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Risk scan failed');
    } finally {
      setScanning(false);
    }
  };

  const handleStatusUpdate = async (id: number, status: 'reviewed' | 'dismissed' | 'resolved' | 'open') => {
    setUpdatingId(id);
    try {
      await ecoApi.updateRiskStatus(id, status);
      onToast('success', `Alert #${id} marked ${status}.`);
      await load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed updating alert status');
    } finally {
      setUpdatingId(null);
    }
  };

  const toggleEvidence = (id: number) => {
    setExpandedEvidence((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const renderEvidenceValue = (v: unknown): string => {
    if (v === null || v === undefined) return '—';
    if (Array.isArray(v)) return v.map((item) => (typeof item === 'object' ? JSON.stringify(item) : String(item))).join(', ');
    if (typeof v === 'object') return JSON.stringify(v);
    return String(v);
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Governance / Anomaly Telemetry"
        title="Risk & Anomaly Monitoring"
        description="Deterministic and statistical anomaly checks across invoices, vendors, GST compliance, and duplicate signals."
        actions={
          <Button variant="signal" size="sm" onClick={handleScan} disabled={scanning}>
            {scanning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ScanSearch className="h-3.5 w-3.5" />}
            {scanning ? 'Scanning…' : 'Run Risk Scan'}
          </Button>
        }
      />

      {/* Explicit Human-in-the-Loop Disclaimer Banner */}
      <div
        className="flex items-start gap-3 border-l-2 border-[var(--amber)] px-4 py-3.5 text-sm"
        style={{ backgroundColor: 'var(--amber-soft)' }}
      >
        <AlertTriangle className="h-4 w-4 text-[var(--amber)] shrink-0 mt-0.5" />
        <p className="text-[var(--text)] leading-relaxed">
          <span className="font-mono-num text-[11px] uppercase tracking-wider text-[var(--amber)] mr-2">
            Human Review Notice
          </span>
          Risk signals support human review — NEXUS AI never auto-rejects invoices from risk scores.
        </p>
      </div>

      {/* Bold Severity Hairline Strip */}
      <section className="grid grid-cols-2 lg:grid-cols-4 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
        {(['critical', 'high', 'medium', 'low'] as const).map((sev) => {
          const meta = SEVERITY_META[sev];
          const count = counts[sev] ?? 0;
          const active = severityFilter === sev;
          return (
            <button
              key={sev}
              type="button"
              onClick={() => setSeverityFilter((prev) => (prev === sev ? 'all' : sev))}
              className={`text-left py-6 px-5 first:pl-3 transition-colors cursor-pointer ${
                active ? 'bg-[var(--surface-elevated)]' : 'hover:bg-[var(--surface)]'
              }`}
              style={{
                boxShadow: active ? `inset 0 -2px 0 ${meta.color}` : undefined,
              }}
            >
              <div className="flex items-center justify-between">
                <span className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                  {meta.label} Open
                </span>
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: meta.color }} />
              </div>
              <div
                className="mt-2 font-display text-4xl font-semibold tracking-[-0.03em] font-mono-num"
                style={{ color: count > 0 ? meta.color : 'var(--text)' }}
              >
                {count}
              </div>
              <div className="mt-1 text-xs text-[var(--text-muted)]">
                {active ? 'Filtered · click to clear' : meta.desc}
              </div>
            </button>
          );
        })}
      </section>

      {/* Filter Bar */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between border-b border-[var(--border)] pb-4">
        <div className="flex flex-wrap gap-1.5">
          {(['open', 'reviewed', 'resolved', 'dismissed', 'all'] as const).map((st) => {
            const active = statusFilter === st;
            return (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={`px-3 py-1.5 font-mono-num text-[11px] uppercase tracking-wider border transition-colors cursor-pointer ${
                  active
                    ? 'border-[var(--signal)] text-[var(--signal)]'
                    : 'border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)]'
                }`}
                style={{ backgroundColor: active ? 'var(--signal-soft)' : 'transparent' }}
              >
                {st}
              </button>
            );
          })}
        </div>
        <div className="flex items-center gap-2">
          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs font-mono-num uppercase"
          >
            <option value="all">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs font-mono-num uppercase"
          >
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat === 'all' ? 'All Categories' : cat.replace(/_/g, ' ')}
              </option>
            ))}
          </select>
        </div>
      </div>

      {!canManage && (
        <p className="text-xs text-[var(--text-muted)] font-mono-num uppercase tracking-wider">
          Read-only view · Manager or Admin role required to update alert disposition.
        </p>
      )}

      {/* Alerts Feed */}
      {loading ? (
        <SkeletonRows count={5} />
      ) : alerts.length === 0 ? (
        <EmptyState
          icon={<ShieldCheck className="h-7 w-7 text-[var(--emerald)]" />}
          title="No matching risk alerts"
          description="Run a fresh risk scan or switch status filters to inspect previously reviewed signals."
          action={
            <Button variant="secondary" size="sm" onClick={handleScan} disabled={scanning}>
              <ScanSearch className="h-3.5 w-3.5" /> Run Risk Scan
            </Button>
          }
        />
      ) : (
        <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
          {alerts.map((alert) => {
            const sev = SEVERITY_META[alert.severity] || SEVERITY_META.medium;
            const st = STATUS_BADGE[alert.status] || STATUS_BADGE.open;
            const evidenceEntries = Object.entries(alert.evidence || {}).filter(
              ([, v]) => v !== null && v !== undefined && v !== '',
            );
            const isExpanded = !!expandedEvidence[alert.id];
            const isInvoice = alert.entity_type === 'invoice' && !!alert.entity_id && !Number.isNaN(Number(alert.entity_id));
            const busy = updatingId === alert.id;

            return (
              <article
                key={alert.id}
                className="py-6 px-5 bg-[var(--surface)]/40 hover:bg-[var(--surface)] transition-colors space-y-4"
                style={{ borderLeft: `3px solid ${sev.color}` }}
              >
                {/* Header Row */}
                <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-4">
                  <div className="space-y-2 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="inline-flex items-center gap-1.5 px-2.5 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                        style={{ backgroundColor: sev.bg, color: sev.color }}
                      >
                        <ShieldAlert className="h-3 w-3" />
                        {sev.label}
                      </span>
                      <span className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider border border-[var(--border-strong)] text-[var(--text-secondary)]">
                        {alert.category.replace(/_/g, ' ')}
                      </span>
                      <span
                        className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                        style={{ backgroundColor: st.bg, color: st.fg }}
                      >
                        {alert.status}
                      </span>
                      <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                        ALERT #{alert.id} · {formatRelativeTime(alert.detected_at)} ({formatDate(alert.detected_at)})
                      </span>
                    </div>
                    <h3 className="font-display text-lg font-medium text-[var(--text)] leading-snug">
                      {alert.title}
                    </h3>
                    {isInvoice && (
                      <button
                        type="button"
                        onClick={() => onSelectInvoice(Number(alert.entity_id))}
                        className="inline-flex items-center gap-1 font-mono-num text-[11px] uppercase tracking-wider text-[var(--signal)] hover:underline cursor-pointer"
                      >
                        Inspect Invoice #{alert.entity_id} <ArrowUpRight className="h-3 w-3" />
                      </button>
                    )}
                    {!isInvoice && alert.entity_type && alert.entity_id && (
                      <div className="font-mono-num text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
                        Entity: {alert.entity_type} #{alert.entity_id}
                      </div>
                    )}
                  </div>

                  {/* Disposition Actions */}
                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    {alert.status !== 'reviewed' && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={!canManage || busy}
                        onClick={() => void handleStatusUpdate(alert.id, 'reviewed')}
                      >
                        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Eye className="h-3.5 w-3.5" />}
                        Reviewed
                      </Button>
                    )}
                    {alert.status !== 'dismissed' && (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={!canManage || busy}
                        onClick={() => void handleStatusUpdate(alert.id, 'dismissed')}
                      >
                        <XCircle className="h-3.5 w-3.5" /> Dismiss
                      </Button>
                    )}
                    {alert.status !== 'resolved' && (
                      <Button
                        variant="signal"
                        size="sm"
                        disabled={!canManage || busy}
                        onClick={() => void handleStatusUpdate(alert.id, 'resolved')}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" /> Resolve
                      </Button>
                    )}
                    {alert.status !== 'open' && (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={!canManage || busy}
                        onClick={() => void handleStatusUpdate(alert.id, 'open')}
                      >
                        <RotateCcw className="h-3.5 w-3.5" /> Reopen
                      </Button>
                    )}
                  </div>
                </div>

                {/* Reason & Recommended Action */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2 border-t border-[var(--border)]">
                  <div>
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)] mb-1">
                      Reason Detected
                    </div>
                    <p className="text-sm text-[var(--text-secondary)] leading-relaxed">{alert.reason}</p>
                  </div>
                  <div>
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--signal)] mb-1">
                      Recommended Next Action
                    </div>
                    <p className="text-sm text-[var(--text)] leading-relaxed">
                      {alert.recommendation || 'Verify supporting invoice documentation and vendor history.'}
                    </p>
                  </div>
                </div>

                {/* Evidence Preview */}
                {evidenceEntries.length > 0 && (
                  <div className="pt-2">
                    <div className="flex flex-wrap items-center gap-3">
                      {evidenceEntries.slice(0, 4).map(([k, v]) => (
                        <div
                          key={k}
                          className="px-2.5 py-1 border border-[var(--border)] bg-[var(--bg)] text-[11px]"
                        >
                          <span className="font-mono-num uppercase text-[var(--text-muted)] mr-1.5">
                            {k.replace(/_/g, ' ')}:
                          </span>
                          <span className="font-mono-num text-[var(--text)]">{renderEvidenceValue(v)}</span>
                        </div>
                      ))}
                      {evidenceEntries.length > 4 && (
                        <button
                          type="button"
                          onClick={() => toggleEvidence(alert.id)}
                          className="inline-flex items-center gap-1 font-mono-num text-[10px] uppercase tracking-wider text-[var(--signal)] hover:underline cursor-pointer"
                        >
                          {isExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          {isExpanded ? 'Hide full evidence' : `+${evidenceEntries.length - 4} more fields`}
                        </button>
                      )}
                    </div>
                    {isExpanded && (
                      <pre className="mt-2 p-3 border border-[var(--border)] bg-[var(--bg)] text-[11px] font-mono overflow-x-auto text-[var(--text-secondary)]">
                        {JSON.stringify(alert.evidence, null, 2)}
                      </pre>
                    )}
                  </div>
                )}

                {alert.resolved_at && (
                  <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                    Resolved {formatDate(alert.resolved_at)}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
