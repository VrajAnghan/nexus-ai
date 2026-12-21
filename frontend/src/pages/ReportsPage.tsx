import { useCallback, useEffect, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  BarChart3,
  Building2,
  FileBarChart2,
  FileSpreadsheet,
  FileText,
  GitCompareArrows,
  Loader2,
  MessageSquare,
  Plus,
  Receipt,
  Send,
  Sparkles,
  Trash2,
  Users,
} from 'lucide-react';
import { ecoApi } from '../lib/ecosystemApi';
import { formatDate, formatRelativeTime, roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { SavedReport } from '../types/ecosystem';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Modal,
  PageHeader,
  SkeletonRows,
} from '../components/ui/Primitives';

interface ReportsPageProps {
  userRole: UserRole;
  onToast: (type: 'success' | 'error' | 'info', message: string) => void;
}

type ReportTypeKey =
  | 'financial'
  | 'invoice'
  | 'vendor'
  | 'document_activity'
  | 'team_productivity'
  | 'comparison';

const REPORT_TYPES: Array<{
  key: ReportTypeKey;
  label: string;
  desc: string;
  icon: React.ComponentType<{ className?: string }>;
  accent: string;
}> = [
  { key: 'financial', label: 'Financial', desc: 'Spend, GST tax split, cash flow & budget health', icon: BarChart3, accent: 'var(--signal)' },
  { key: 'invoice', label: 'Invoice', desc: 'Volume, approvals, review queues & outliers', icon: Receipt, accent: 'var(--emerald)' },
  { key: 'vendor', label: 'Vendor', desc: 'Counterparty concentration, scores & pass rates', icon: Building2, accent: 'var(--iris)' },
  { key: 'document_activity', label: 'Document Activity', desc: 'Ingestion, indexing throughput & collections', icon: FileText, accent: 'var(--amber)' },
  { key: 'team_productivity', label: 'Team Productivity', desc: 'Reviews, tasks, audits & workspace velocity', icon: Users, accent: 'var(--signal)' },
  { key: 'comparison', label: 'Comparison', desc: 'Period-over-period & variance benchmarks', icon: GitCompareArrows, accent: 'var(--rose)' },
];

const REPORT_META_MAP = Object.fromEntries(REPORT_TYPES.map((t) => [t.key, t])) as Record<
  string,
  (typeof REPORT_TYPES)[number]
>;

interface QaTurn {
  question: string;
  answer: string;
  ts: string;
}

const CURRENT_YEAR = new Date().getFullYear();

function formatMetricLabel(key: string): string {
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatMetricValue(val: unknown): string {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'number') {
    return Number.isInteger(val)
      ? val.toLocaleString('en-IN')
      : val.toLocaleString('en-IN', { maximumFractionDigits: 2 });
  }
  if (typeof val === 'boolean') return val ? 'Yes' : 'No';
  if (typeof val === 'string') return val || '—';
  if (Array.isArray(val)) return `${val.length} item(s)`;
  return JSON.stringify(val);
}

export function ReportsPage({ userRole, onToast }: ReportsPageProps) {
  const canManage = roleRank(userRole) >= 2;
  const [reports, setReports] = useState<SavedReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  // Create modal state
  const [genOpen, setGenOpen] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [name, setName] = useState('');
  const [reportType, setReportType] = useState<ReportTypeKey>('financial');
  const [year, setYear] = useState<string>('all');
  const [status, setStatus] = useState<string>('all');
  const [includeAi, setIncludeAi] = useState(true);

  // Download & Delete states
  const [downloading, setDownloading] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SavedReport | null>(null);

  // Q&A per report id
  const [qaMap, setQaMap] = useState<Record<number, QaTurn[]>>({});
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);

  const loadReports = useCallback(async () => {
    setLoading(true);
    try {
      const list = await ecoApi.reports();
      setReports(list);
      setSelectedId((prev) => {
        if (prev && list.some((r) => r.id === prev)) return prev;
        return list.length > 0 ? list[0].id : null;
      });
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed loading reports');
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    loadReports();
  }, [loadReports]);

  const selected = useMemo(
    () => reports.find((r) => r.id === selectedId) || null,
    [reports, selectedId],
  );

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    const meta = REPORT_META_MAP[reportType];
    const finalName = name.trim() || `${meta?.label || reportType} Brief (${year === 'all' ? 'All Time' : year})`;
    setGenerating(true);
    try {
      const created = await ecoApi.generateReport({
        name: finalName,
        report_type: reportType,
        year: year === 'all' ? undefined : Number(year),
        status: status === 'all' ? undefined : status,
        include_ai_summary: includeAi,
      });
      onToast('success', `Generated report "${created.name}".`);
      setGenOpen(false);
      setName('');
      setYear('all');
      setStatus('all');
      setIncludeAi(true);
      setReports((prev) => [created, ...prev]);
      setSelectedId(created.id);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Report generation failed');
    } finally {
      setGenerating(false);
    }
  };

  const handleDownload = async (report: SavedReport, fmt: 'pdf' | 'excel') => {
    const key = `${report.id}_${fmt}`;
    setDownloading(key);
    try {
      if (fmt === 'pdf') {
        await ecoApi.downloadReportPdf(report.id);
      } else {
        await ecoApi.downloadReportExcel(report.id);
      }
      onToast('success', `Downloaded ${fmt.toUpperCase()} for "${report.name}".`);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : `${fmt.toUpperCase()} export failed`);
    } finally {
      setDownloading(null);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    try {
      await ecoApi.deleteReport(deleteTarget.id);
      onToast('success', `Deleted report "${deleteTarget.name}".`);
      const next = reports.filter((r) => r.id !== deleteTarget.id);
      setReports(next);
      if (selectedId === deleteTarget.id) {
        setSelectedId(next.length > 0 ? next[0].id : null);
      }
      setDeleteTarget(null);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed deleting report');
    }
  };

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected || !question.trim()) return;
    const qText = question.trim();
    setAsking(true);
    setQuestion('');
    try {
      const res = await ecoApi.askReport(selected.id, qText);
      setQaMap((prev) => ({
        ...prev,
        [selected.id]: [
          ...(prev[selected.id] || []),
          { question: qText, answer: res.answer, ts: new Date().toISOString() },
        ],
      }));
    } catch (err) {
      setQuestion(qText);
      onToast('error', err instanceof Error ? err.message : 'Failed asking about this report');
    } finally {
      setAsking(false);
    }
  };

  // KPI computations strictly from real saved reports
  const kpis = useMemo(() => {
    const total = reports.length;
    const uniqueTypes = new Set(reports.map((r) => r.report_type)).size;
    const aiCount = reports.filter((r) => Boolean(r.ai_summary)).length;
    const latest = reports[0]?.created_at ? formatRelativeTime(reports[0].created_at) : '—';
    return { total, uniqueTypes, aiCount, latest };
  }, [reports]);

  // Split metrics into scalar KPI entries vs complex (object/array) sections
  const metricSections = useMemo(() => {
    if (!selected?.metrics || typeof selected.metrics !== 'object') {
      return { scalars: [] as Array<[string, unknown]>, nested: [] as Array<[string, unknown]> };
    }
    const scalars: Array<[string, unknown]> = [];
    const nested: Array<[string, unknown]> = [];
    Object.entries(selected.metrics).forEach(([k, v]) => {
      if (v !== null && typeof v === 'object') {
        nested.push([k, v]);
      } else {
        scalars.push([k, v]);
      }
    });
    return { scalars, nested };
  }, [selected]);

  const currentQa = selected ? qaMap[selected.id] || [] : [];

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Business Intelligence / Reporting Center"
        title="Reports & Briefings"
        description="Generate verifiable financial, invoice, vendor, document, team productivity, and comparative reports with AI narratives and real PDF / Excel exports."
        actions={
          <Button variant="primary" size="sm" onClick={() => setGenOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> Generate Report
          </Button>
        }
      />

      {/* Open Hairline KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
        {[
          { label: 'Saved Reports', value: String(kpis.total), sub: 'Workspace archive', accent: 'var(--text)' },
          { label: 'Coverage Types', value: `${kpis.uniqueTypes} / ${REPORT_TYPES.length}`, sub: 'Report templates used', accent: 'var(--signal)' },
          { label: 'AI Narratives', value: String(kpis.aiCount), sub: 'With executive brief', accent: 'var(--iris)' },
          { label: 'Latest Generated', value: kpis.latest, sub: reports[0]?.name || 'None yet', accent: 'var(--emerald)' },
        ].map((k) => (
          <div key={k.label} className="py-5 px-4 first:pl-0 last:pr-0 min-w-0">
            <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">{k.label}</div>
            <div className="mt-2 font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em] truncate" style={{ color: k.accent }}>
              {k.value}
            </div>
            <div className="mt-1 text-xs text-[var(--text-muted)] truncate">{k.sub}</div>
          </div>
        ))}
      </div>

      {loading ? (
        <SkeletonRows count={6} />
      ) : reports.length === 0 ? (
        <EmptyState
          icon={<FileBarChart2 className="h-8 w-8" />}
          title="No saved reports yet"
          description="Generate your first custom business intelligence briefing with PDF and Excel downloads plus grounded AI Q&A."
          action={
            <Button variant="signal" size="sm" onClick={() => setGenOpen(true)}>
              <Plus className="h-3.5 w-3.5" /> Generate First Report
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 border-t border-[var(--border)]">
          {/* Saved Reports Rail */}
          <aside className="xl:col-span-4 border-b xl:border-b-0 xl:border-r border-[var(--border)] divide-y divide-[var(--border)] max-h-[760px] overflow-y-auto">
            {reports.map((r) => {
              const meta = REPORT_META_MAP[r.report_type];
              const Icon = meta?.icon || FileBarChart2;
              const isSelected = r.id === selectedId;
              return (
                <div
                  key={r.id}
                  onClick={() => setSelectedId(r.id)}
                  className={`p-4 cursor-pointer transition-colors border-l-2 ${
                    isSelected
                      ? 'bg-[var(--surface-elevated)] border-l-[var(--signal)]'
                      : 'border-l-transparent hover:bg-[var(--surface)]'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 font-mono-num text-[10px] uppercase tracking-wider" style={{ color: meta?.accent || 'var(--signal)' }}>
                        <Icon className="h-3 w-3 shrink-0" />
                        <span>{meta?.label || r.report_type.replace(/_/g, ' ')}</span>
                        {r.ai_summary && (
                          <span className="text-[var(--iris)] inline-flex items-center gap-0.5">
                            · <Sparkles className="h-2.5 w-2.5" /> AI
                          </span>
                        )}
                      </div>
                      <h3 className="mt-1 font-display text-sm font-medium text-[var(--text)] truncate">
                        {r.name}
                      </h3>
                      <div className="mt-1 font-mono-num text-[10px] text-[var(--text-muted)]">
                        #{r.id} · {formatDate(r.created_at)}
                      </div>
                    </div>
                    {canManage && (
                      <button
                        type="button"
                        aria-label={`Delete report ${r.name}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setDeleteTarget(r);
                        }}
                        className="p-1 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer shrink-0"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </aside>

          {/* Report Detail Workspace */}
          <main className="xl:col-span-8 xl:pl-8 pt-6 xl:pt-6 space-y-8 min-w-0">
            {!selected ? (
              <div className="text-sm text-[var(--text-muted)] py-12 text-center">
                Select a saved report from the list.
              </div>
            ) : (
              <>
                {/* Report Title & Exports */}
                <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between pb-5 border-b border-[var(--border)]">
                  <div className="min-w-0">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.2em] text-[var(--signal)]">
                      Report #{selected.id} · {(REPORT_META_MAP[selected.report_type]?.label || selected.report_type).toUpperCase()}
                    </div>
                    <h2 className="mt-1.5 font-display text-2xl sm:text-3xl font-semibold tracking-[-0.02em] text-[var(--text)] break-words">
                      {selected.name}
                    </h2>
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono-num text-[11px] text-[var(--text-muted)]">
                      <span>Generated {formatDate(selected.created_at)}</span>
                      {Object.entries(selected.config || {})
                        .filter(([, v]) => v !== null && v !== undefined && v !== '')
                        .slice(0, 4)
                        .map(([k, v]) => (
                          <span key={k}>
                            {formatMetricLabel(k)}: <span className="text-[var(--text-secondary)]">{String(v)}</span>
                          </span>
                        ))}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={downloading === `${selected.id}_pdf`}
                      onClick={() => handleDownload(selected, 'pdf')}
                    >
                      {downloading === `${selected.id}_pdf` ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileText className="h-3.5 w-3.5" />
                      )}
                      Download PDF
                    </Button>
                    <Button
                      variant="signal"
                      size="sm"
                      disabled={downloading === `${selected.id}_excel`}
                      onClick={() => handleDownload(selected, 'excel')}
                    >
                      {downloading === `${selected.id}_excel` ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileSpreadsheet className="h-3.5 w-3.5" />
                      )}
                      Download Excel
                    </Button>
                  </div>
                </div>

                {/* Snapshot Metrics Strip */}
                {metricSections.scalars.length > 0 && (
                  <section>
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)] mb-3">
                      Report Snapshot Metrics
                    </div>
                    <div className="grid grid-cols-2 md:grid-cols-3 border-t border-l border-[var(--border)]">
                      {metricSections.scalars.map(([k, v]) => (
                        <div key={k} className="p-4 border-r border-b border-[var(--border)]">
                          <div className="font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] truncate">
                            {formatMetricLabel(k)}
                          </div>
                          <div className="mt-1.5 font-mono-num text-lg font-semibold text-[var(--text)] truncate">
                            {formatMetricValue(v)}
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                {/* Nested Metric Breakdowns (Tables/Lists) */}
                {metricSections.nested.length > 0 && (
                  <section className="space-y-4">
                    {metricSections.nested.slice(0, 4).map(([k, v]) => (
                      <div key={k} className="border-t border-[var(--border)] pt-4">
                        <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)] mb-2">
                          {formatMetricLabel(k)}
                        </div>
                        {Array.isArray(v) ? (
                          v.length === 0 ? (
                            <div className="text-xs text-[var(--text-muted)]">No entries.</div>
                          ) : typeof v[0] === 'object' && v[0] !== null ? (
                            <div className="overflow-x-auto">
                              <table className="w-full text-xs border-collapse">
                                <thead>
                                  <tr className="border-b border-[var(--border-strong)] font-mono-num uppercase text-[10px] text-[var(--text-muted)]">
                                    {Object.keys(v[0] as Record<string, unknown>).slice(0, 6).map((col) => (
                                      <th key={col} className="py-2 pr-4 text-left font-medium">{formatMetricLabel(col)}</th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-[var(--border)]">
                                  {(v as Array<Record<string, unknown>>).slice(0, 8).map((row, rIdx) => (
                                    <tr key={rIdx}>
                                      {Object.keys(v[0] as Record<string, unknown>).slice(0, 6).map((col) => (
                                        <td key={col} className="py-2 pr-4 font-mono-num text-[var(--text-secondary)]">
                                          {formatMetricValue(row[col])}
                                        </td>
                                      ))}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          ) : (
                            <div className="flex flex-wrap gap-2">
                              {v.map((item, idx) => (
                                <span key={idx} className="px-2 py-0.5 border border-[var(--border)] text-xs font-mono-num">
                                  {formatMetricValue(item)}
                                </span>
                              ))}
                            </div>
                          )
                        ) : (
                          <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-2 text-xs">
                            {Object.entries(v as Record<string, unknown>).map(([sk, sv]) => (
                              <div key={sk} className="flex items-baseline justify-between border-b border-[var(--border)] py-1.5 gap-2">
                                <span className="text-[var(--text-muted)] truncate">{formatMetricLabel(sk)}</span>
                                <span className="font-mono-num text-[var(--text)] shrink-0">{formatMetricValue(sv)}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </section>
                )}

                {/* AI Narrative Summary */}
                <section className="border-t border-[var(--border)] pt-5">
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.2em] text-[var(--iris)] mb-3 flex items-center gap-1.5">
                    <Sparkles className="h-3.5 w-3.5" /> AI Narrative Summary
                  </div>
                  {selected.ai_summary ? (
                    <div className="border-l-2 border-[var(--iris)] bg-[var(--surface)] border-y border-r border-[var(--border)] p-5 nexus-md text-sm text-[var(--text)] leading-relaxed">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{selected.ai_summary}</ReactMarkdown>
                    </div>
                  ) : (
                    <div className="border border-dashed border-[var(--border)] px-4 py-4 text-xs text-[var(--text-muted)]">
                      No AI narrative was attached when this report was generated. You can still interrogate the report metrics below.
                    </div>
                  )}
                </section>

                {/* Inline "Ask about this report" Q&A */}
                <section className="border-t border-[var(--border)] pt-5 space-y-4">
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.2em] text-[var(--signal)] flex items-center gap-1.5">
                    <MessageSquare className="h-3.5 w-3.5" /> Ask About This Report
                  </div>

                  {currentQa.length > 0 && (
                    <div className="space-y-4">
                      {currentQa.map((turn, idx) => (
                        <div key={idx} className="space-y-2 border-b border-[var(--border)] pb-4">
                          <div className="font-mono-num text-xs text-[var(--text)]">
                            <span className="text-[var(--signal)] mr-2">Q:</span>
                            {turn.question}
                          </div>
                          <div className="border-l-2 border-[var(--signal)] pl-4 nexus-md text-sm text-[var(--text-secondary)]">
                            <ReactMarkdown remarkPlugins={[remarkGfm]}>{turn.answer}</ReactMarkdown>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  <form onSubmit={handleAsk} className="flex flex-col sm:flex-row gap-2">
                    <input
                      value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                      placeholder="Ask a follow-up question about this report's numbers or variances…"
                      className="flex-1 bg-[var(--surface)] border border-[var(--border-strong)] px-3.5 py-2 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--signal)]"
                    />
                    <Button variant="primary" size="md" type="submit" disabled={asking || !question.trim()}>
                      {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                      Ask
                    </Button>
                  </form>
                </section>
              </>
            )}
          </main>
        </div>
      )}

      {/* Custom Report Generator Modal */}
      <Modal open={genOpen} onClose={() => setGenOpen(false)} title="Generate Custom Report" wide>
        <form onSubmit={handleGenerate} className="space-y-5">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-2">
              Report Template *
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 border-t border-l border-[var(--border)]">
              {REPORT_TYPES.map((t) => {
                const Icon = t.icon;
                const active = reportType === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => setReportType(t.key)}
                    className={`text-left p-3.5 border-r border-b border-[var(--border)] transition-colors cursor-pointer ${
                      active ? 'bg-[var(--surface-elevated)] outline-1 outline-[var(--signal)] -outline-offset-1' : 'hover:bg-[var(--surface)]'
                    }`}
                  >
                    <div className="flex items-center gap-2 font-display text-sm font-medium text-[var(--text)]">
                      <Icon className="h-4 w-4 shrink-0" />
                      {t.label}
                    </div>
                    <p className="mt-1 text-[11px] text-[var(--text-muted)] leading-snug">{t.desc}</p>
                  </button>
                );
              })}
            </div>
          </div>

          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
              Report Title (optional)
            </label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`e.g., Executive ${REPORT_META_MAP[reportType].label} Review`}
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                Year Scope
              </label>
              <select
                value={year}
                onChange={(e) => setYear(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
              >
                <option value="all">All Years</option>
                {[CURRENT_YEAR, CURRENT_YEAR - 1, CURRENT_YEAR - 2, CURRENT_YEAR - 3].map((y) => (
                  <option key={y} value={String(y)}>FY {y}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                Invoice Status Filter
              </label>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
              >
                <option value="all">All Statuses</option>
                <option value="Approved">Approved</option>
                <option value="Needs Review">Needs Review</option>
                <option value="Rejected">Rejected</option>
              </select>
            </div>
          </div>

          <label className="flex items-center gap-3 cursor-pointer py-2 border-y border-[var(--border)]">
            <input
              type="checkbox"
              checked={includeAi}
              onChange={(e) => setIncludeAi(e.target.checked)}
              className="accent-[var(--iris)] h-4 w-4"
            />
            <div>
              <div className="text-sm font-medium text-[var(--text)] flex items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 text-[var(--iris)]" />
                Include AI Executive Narrative
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                Generates a grounded markdown summary over real database snapshots.
              </div>
            </div>
          </label>

          <div className="flex justify-end gap-2">
            <Button variant="ghost" type="button" onClick={() => setGenOpen(false)}>Cancel</Button>
            <Button variant="primary" type="submit" disabled={generating}>
              {generating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Generate Report
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete Saved Report"
        message={`Permanently remove "${deleteTarget?.name || ''}" from the reporting archive?`}
        confirmLabel="Delete"
        danger
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
      />
    </div>
  );
}
