import { useCallback, useEffect, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowUpRight,
  Brain,
  Loader2,
  Plus,
  Send,
  Sparkles,
  Tags,
  Trash2,
  TrendingDown,
  TrendingUp,
  Wallet,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ecoApi } from '../lib/ecosystemApi';
import { formatCompactMoney, formatMoney, roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { BudgetRecord, FinanceSummary } from '../types/ecosystem';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Modal,
  PageHeader,
  SkeletonRows,
} from '../components/ui/Primitives';

interface FinancialIntelligencePageProps {
  userRole: UserRole;
  onSelectInvoice: (id: number) => void;
  onToast: (type: 'success' | 'error' | 'info', message: string) => void;
}

const INSIGHT_PROMPTS = [
  'Summarize top spend drivers and anomalies this period.',
  'What is our GST tax exposure and effective rate trend?',
  'Which categories risk breaching budget limits next month?',
];

const BUDGET_STATUS_STYLE: Record<BudgetRecord['status'], { fg: string; bg: string; bar: string; label: string }> = {
  ok: { fg: 'var(--emerald)', bg: 'var(--emerald-soft)', bar: 'var(--emerald)', label: 'On Track' },
  warning: { fg: 'var(--amber)', bg: 'var(--amber-soft)', bar: 'var(--amber)', label: 'Near Limit' },
  exceeded: { fg: 'var(--rose)', bg: 'var(--rose-soft)', bar: 'var(--rose)', label: 'Exceeded' },
};

const CURRENT_YEAR = new Date().getFullYear();
const YEAR_OPTIONS = [CURRENT_YEAR, CURRENT_YEAR - 1, CURRENT_YEAR - 2, CURRENT_YEAR - 3];

export function FinancialIntelligencePage({
  userRole,
  onSelectInvoice,
  onToast,
}: FinancialIntelligencePageProps) {
  const canManage = roleRank(userRole) >= 2;
  const [year, setYear] = useState<string>('all');
  const [data, setData] = useState<FinanceSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [categorizing, setCategorizing] = useState(false);

  // Budget creation & deletion
  const [budgetModalOpen, setBudgetModalOpen] = useState(false);
  const [savingBudget, setSavingBudget] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<BudgetRecord | null>(null);
  const [bName, setBName] = useState('');
  const [bCategory, setBCategory] = useState('');
  const [bPeriod, setBPeriod] = useState<'monthly' | 'quarterly' | 'yearly'>('monthly');
  const [bYear, setBYear] = useState(String(CURRENT_YEAR));
  const [bMonth, setBMonth] = useState(String(new Date().getMonth() + 1));
  const [bLimit, setBLimit] = useState('');
  const [bThreshold, setBThreshold] = useState('80');
  const [bNotes, setBNotes] = useState('');

  // AI Insights
  const [question, setQuestion] = useState('');
  const [insightLoading, setInsightLoading] = useState(false);
  const [insight, setInsight] = useState<{ summary: string; verification_note: string; prompt?: string } | null>(null);

  const selectedYear = year === 'all' ? undefined : Number(year);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await ecoApi.financeSummary(selectedYear);
      setData(res);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed loading financial intelligence';
      setError(msg);
      onToast('error', msg);
    } finally {
      setLoading(false);
    }
  }, [selectedYear, onToast]);

  useEffect(() => {
    loadSummary();
  }, [loadSummary]);

  const handleAutoCategorize = async () => {
    setCategorizing(true);
    try {
      const res = await ecoApi.autoCategorize();
      onToast('success', `Auto-categorized ${res.updated_count} invoice(s).`);
      await loadSummary();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Auto-categorize failed');
    } finally {
      setCategorizing(false);
    }
  };

  const resetBudgetForm = () => {
    setBName('');
    setBCategory('');
    setBPeriod('monthly');
    setBYear(String(CURRENT_YEAR));
    setBMonth(String(new Date().getMonth() + 1));
    setBLimit('');
    setBThreshold('80');
    setBNotes('');
  };

  const handleCreateBudget = async (e: React.FormEvent) => {
    e.preventDefault();
    const limitVal = Number(bLimit);
    if (!bName.trim() || !Number.isFinite(limitVal) || limitVal <= 0) {
      onToast('error', 'Enter a valid budget name and positive limit amount.');
      return;
    }
    setSavingBudget(true);
    try {
      await ecoApi.createBudget({
        name: bName.trim(),
        category: bCategory.trim() || null,
        period: bPeriod,
        year: Number(bYear) || CURRENT_YEAR,
        month: bPeriod === 'monthly' ? Number(bMonth) || 1 : null,
        limit_amount: limitVal,
        alert_threshold_pct: Math.min(100, Math.max(10, Number(bThreshold) || 80)),
        notes: bNotes.trim(),
      });
      onToast('success', `Budget "${bName.trim()}" created.`);
      setBudgetModalOpen(false);
      resetBudgetForm();
      await loadSummary();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed creating budget');
    } finally {
      setSavingBudget(false);
    }
  };

  const handleDeleteBudget = async () => {
    if (!deleteTarget) return;
    try {
      await ecoApi.deleteBudget(deleteTarget.id);
      onToast('success', `Deleted budget "${deleteTarget.name}".`);
      setDeleteTarget(null);
      await loadSummary();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed deleting budget');
    }
  };

  const runInsights = async (promptOverride?: string) => {
    const q = (promptOverride ?? question).trim();
    setInsightLoading(true);
    try {
      const res = await ecoApi.financeInsights(selectedYear, q || undefined);
      setInsight({ ...res, prompt: q || undefined });
      if (!promptOverride && q) setQuestion('');
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed generating financial insights');
    } finally {
      setInsightLoading(false);
    }
  };

  // Combine recent historical trend with 3-month forecast for unified chart
  const forecastSeries = useMemo(() => {
    if (!data) return [];
    const actualPoints = data.monthly_trend.slice(-6).map((m) => ({
      month: m.month,
      actual: m.total_amount,
      projected: null as number | null,
      method: 'actual',
    }));
    const forecastPoints = data.forecast.map((f) => ({
      month: f.month,
      actual: null as number | null,
      projected: f.projected_spend,
      method: f.method,
    }));
    // Bridge last actual point into forecast line cleanly if both exist
    if (actualPoints.length > 0 && forecastPoints.length > 0) {
      const last = actualPoints[actualPoints.length - 1];
      actualPoints[actualPoints.length - 1] = { ...last, projected: last.actual };
    }
    return [...actualPoints, ...forecastPoints];
  }, [data]);

  const currency = data?.currency || 'INR';

  const taxRows = useMemo(() => {
    if (!data) return [];
    const t = data.tax_summary;
    const base = t.total_gst || 0;
    const pct = (v: number) => (base > 0 ? `${((v / base) * 100).toFixed(1)}%` : '—');
    return [
      { label: 'Taxable Subtotal', note: 'Pre-tax invoice base', amount: t.taxable_subtotal, share: '—', accent: 'var(--text)' },
      { label: 'CGST', note: 'Central Goods & Services Tax', amount: t.cgst, share: pct(t.cgst), accent: 'var(--signal)' },
      { label: 'SGST', note: 'State Goods & Services Tax', amount: t.sgst, share: pct(t.sgst), accent: 'var(--iris)' },
      { label: 'IGST', note: 'Integrated GST (inter-state)', amount: t.igst, share: pct(t.igst), accent: 'var(--amber)' },
      { label: 'Total GST Liability', note: `Effective rate ${t.effective_gst_rate.toFixed(2)}%`, amount: t.total_gst, share: base > 0 ? '100.0%' : '—', accent: 'var(--emerald)', bold: true },
    ];
  }, [data]);

  const categoriesFromData = useMemo(() => {
    if (!data) return [];
    return data.category_breakdown.map((c) => c.category).filter(Boolean);
  }, [data]);

  const formatVariance = (v: number | null) => {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;
  };

  return (
    <div className="space-y-10">
      <PageHeader
        eyebrow="Invoice Intelligence / Financial Command"
        title="Financial Intelligence"
        description="Ledger-accurate spend telemetry, cash flow exposure, GST liability, anomaly detection, rolling 3-month forecast, and live budget guardrails."
        actions={
          <>
            <select
              aria-label="Filter year"
              value={year}
              onChange={(e) => setYear(e.target.value)}
              className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-1.5 text-xs font-mono-num uppercase tracking-wider text-[var(--text)]"
            >
              <option value="all">All Years</option>
              {YEAR_OPTIONS.map((y) => (
                <option key={y} value={String(y)}>
                  FY {y}
                </option>
              ))}
            </select>
            {canManage && (
              <Button
                variant="secondary"
                size="sm"
                onClick={handleAutoCategorize}
                disabled={categorizing}
              >
                {categorizing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Tags className="h-3.5 w-3.5" />}
                Auto-Categorize
              </Button>
            )}
            <Button
              variant="signal"
              size="sm"
              onClick={() => runInsights()}
              disabled={insightLoading}
            >
              {insightLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              Executive Brief
            </Button>
          </>
        }
      />

      {loading ? (
        <SkeletonRows count={8} />
      ) : error || !data ? (
        <EmptyState
          icon={<AlertTriangle className="h-8 w-8 text-[var(--rose)]" />}
          title="Unable to load financial telemetry"
          description={error || 'No financial data returned from the server.'}
          action={<Button variant="secondary" size="sm" onClick={loadSummary}>Retry</Button>}
        />
      ) : (
        <>
          {/* 01 / Open Hairline KPI Strip */}
          <section>
            <div className="font-mono-num text-[10px] uppercase tracking-[0.2em] text-[var(--text-muted)] mb-3">
              01 / Executive Position {selectedYear ? `· ${selectedYear}` : '· All Time'}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 border-y border-[var(--border)] divide-y sm:divide-y-0 sm:divide-x divide-[var(--border)]">
              <div className="py-6 px-4 first:pl-0 last:pr-0">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                  Total Spend
                </div>
                <div className="mt-2 font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em] text-[var(--text)]">
                  {formatMoney(data.total_spend, currency)}
                </div>
                <div className="mt-1.5 text-xs text-[var(--text-muted)] font-mono-num">
                  Subtotal {formatCompactMoney(data.total_subtotal, currency)}
                  {data.unparsed_date_count > 0 ? ` · ${data.unparsed_date_count} undated` : ''}
                </div>
              </div>

              <div className="py-6 px-4 first:pl-0 last:pr-0">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                  Approved / Pending Flow
                </div>
                <div className="mt-2 font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em] text-[var(--emerald)]">
                  {formatCompactMoney(data.approved_spend, currency)}
                </div>
                <div className="mt-1.5 text-xs font-mono-num flex flex-wrap items-center gap-x-2 text-[var(--text-muted)]">
                  <span className="text-[var(--amber)]">Pending {formatCompactMoney(data.pending_spend, currency)}</span>
                  {data.rejected_spend > 0 && (
                    <span className="text-[var(--rose)]">· Rej {formatCompactMoney(data.rejected_spend, currency)}</span>
                  )}
                </div>
              </div>

              <div className="py-6 px-4 first:pl-0 last:pr-0">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                  Effective GST Rate
                </div>
                <div className="mt-2 font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em] text-[var(--signal)]">
                  {data.tax_summary.effective_gst_rate.toFixed(2)}%
                </div>
                <div className="mt-1.5 text-xs text-[var(--text-muted)] font-mono-num">
                  Total GST {formatMoney(data.total_gst, currency)}
                </div>
              </div>

              <div className="py-6 px-4 first:pl-0 last:pr-0">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                  MoM / YoY Variance
                </div>
                <div className="mt-2 flex items-baseline gap-2.5">
                  <span
                    className="font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em]"
                    style={{
                      color:
                        data.mom_change_pct === null
                          ? 'var(--text)'
                          : data.mom_change_pct > 0
                            ? 'var(--amber)'
                            : 'var(--emerald)',
                    }}
                  >
                    {formatVariance(data.mom_change_pct)}
                  </span>
                  {data.mom_change_pct !== null && (
                    data.mom_change_pct > 0 ? (
                      <TrendingUp className="h-4 w-4 text-[var(--amber)]" />
                    ) : (
                      <TrendingDown className="h-4 w-4 text-[var(--emerald)]" />
                    )
                  )}
                </div>
                <div className="mt-1.5 text-xs text-[var(--text-muted)] font-mono-num">
                  YoY: {formatVariance(data.yoy_change_pct)}
                </div>
              </div>
            </div>
          </section>

          {/* 02 / Grounded AI Financial Executive Insights Panel */}
          <section className="border-t border-[var(--border)] pt-6">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between mb-4">
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-[0.2em] text-[var(--iris)] mb-1 flex items-center gap-1.5">
                  <Brain className="h-3.5 w-3.5" /> 02 / AI Financial Executive Insights
                </div>
                <p className="text-xs text-[var(--text-secondary)]">
                  Ask grounded questions over Decimal-verified SQLite aggregations and budget states.
                </p>
              </div>
              {insight?.verification_note && (
                <span className="font-mono-num text-[10px] uppercase tracking-wider px-2.5 py-1 bg-[var(--emerald-soft)] text-[var(--emerald)] shrink-0">
                  {insight.verification_note}
                </span>
              )}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                runInsights();
              }}
              className="flex flex-col sm:flex-row gap-2 mb-3"
            >
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a financial question (e.g., Why did GST spike in Q2, or where are we over budget?)"
                className="flex-1 bg-[var(--surface)] border border-[var(--border-strong)] px-3.5 py-2.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--signal)]"
              />
              <Button variant="primary" size="md" type="submit" disabled={insightLoading}>
                {insightLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                Analyze
              </Button>
            </form>

            <div className="flex flex-wrap gap-2 mb-5">
              {INSIGHT_PROMPTS.map((p) => (
                <button
                  key={p}
                  type="button"
                  disabled={insightLoading}
                  onClick={() => runInsights(p)}
                  className="text-left text-[11px] font-mono-num px-2.5 py-1 border border-[var(--border)] bg-[var(--surface)] text-[var(--text-secondary)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer disabled:opacity-40"
                >
                  {p}
                </button>
              ))}
            </div>

            {insightLoading ? (
              <div className="border-l-2 border-[var(--iris)] pl-4 py-4 flex items-center gap-3 text-sm text-[var(--text-secondary)]">
                <Loader2 className="h-4 w-4 animate-spin text-[var(--iris)]" />
                Computing verified ledger metrics and synthesizing executive narrative…
              </div>
            ) : insight ? (
              <div className="border-l-2 border-[var(--iris)] bg-[var(--surface)] border-y border-r border-[var(--border)] p-5">
                {insight.prompt && (
                  <div className="font-mono-num text-[11px] uppercase tracking-wider text-[var(--text-muted)] mb-3">
                    Query: {insight.prompt}
                  </div>
                )}
                <div className="nexus-md text-sm text-[var(--text)] leading-relaxed">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{insight.summary}</ReactMarkdown>
                </div>
              </div>
            ) : (
              <div className="border border-dashed border-[var(--border)] px-4 py-3 text-xs text-[var(--text-muted)]">
                Click <span className="text-[var(--text)]">Executive Brief</span> or enter a custom question to produce a grounded financial analysis.
              </div>
            )}
          </section>

          {/* 03 / Dual Charts: Monthly Trend & Cash Flow Outflow */}
          <section className="grid grid-cols-1 xl:grid-cols-12 gap-8">
            <div className="xl:col-span-7 border-t border-[var(--border)] pt-5">
              <div className="flex items-baseline justify-between mb-4">
                <div>
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">03 / Trajectory</div>
                  <h2 className="font-display text-lg font-medium mt-0.5">Monthly Spend Trend</h2>
                </div>
                <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                  {data.monthly_trend.length} periods
                </span>
              </div>
              {data.monthly_trend.length === 0 ? (
                <EmptyState
                  icon={<TrendingUp className="h-6 w-6" />}
                  title="No dated monthly entries"
                  description="Upload invoices with valid dates to plot monthly expenditure."
                />
              ) : (
                <div className="h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={data.monthly_trend}>
                      <defs>
                        <linearGradient id="fiSpendGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.28} />
                          <stop offset="95%" stopColor="#38bdf8" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                      <XAxis dataKey="month" tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} />
                      <YAxis tickFormatter={(v) => formatCompactMoney(v, currency)} tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} width={68} />
                      <Tooltip
                        contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }}
                        formatter={(v: number) => formatMoney(v, currency)}
                      />
                      <Legend wrapperStyle={{ fontSize: 11, fontFamily: 'JetBrains Mono' }} />
                      <Area type="monotone" dataKey="total_amount" name="Total Spend" stroke="#38bdf8" fill="url(#fiSpendGrad)" strokeWidth={2} />
                      <Line type="monotone" dataKey="subtotal" name="Subtotal" stroke="#10b981" strokeWidth={1.5} dot={false} />
                      <Line type="monotone" dataKey="gst_amount" name="GST" stroke="#818cf8" strokeWidth={1.5} dot={false} />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="xl:col-span-5 border-t border-[var(--border)] pt-5">
              <div className="flex items-baseline justify-between mb-4">
                <div>
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">04 / Liquidity</div>
                  <h2 className="font-display text-lg font-medium mt-0.5">Cash Flow Outflow</h2>
                </div>
                <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                  Approved vs Pending
                </span>
              </div>
              {data.cash_flow.length === 0 ? (
                <EmptyState
                  icon={<Wallet className="h-6 w-6" />}
                  title="No cash flow periods"
                  description="Cash flow obligations appear once invoices are recorded."
                />
              ) : (
                <div className="h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.cash_flow}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                      <XAxis dataKey="month" tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} />
                      <YAxis tickFormatter={(v) => formatCompactMoney(v, currency)} tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} width={64} />
                      <Tooltip
                        contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }}
                        formatter={(v: number) => formatMoney(v, currency)}
                      />
                      <Legend wrapperStyle={{ fontSize: 11, fontFamily: 'JetBrains Mono' }} />
                      <Bar dataKey="outflow_approved" name="Approved" stackId="flow" fill="#10b981" />
                      <Bar dataKey="outflow_pending" name="Pending" stackId="flow" fill="#f59e0b" />
                      <Bar dataKey="tax_outflow" name="Tax" fill="#818cf8" barSize={10} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </section>

          {/* 05 / Category Breakdown & Tax Summary */}
          <section className="grid grid-cols-1 xl:grid-cols-12 gap-8">
            <div className="xl:col-span-6 border-t border-[var(--border)] pt-5">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">05 / Allocation</div>
              <h2 className="font-display text-lg font-medium mt-0.5 mb-5">Category Breakdown</h2>
              {data.category_breakdown.length === 0 ? (
                <div className="text-sm text-[var(--text-muted)] py-8 border border-dashed border-[var(--border)] text-center">
                  No category allocations yet. Run Auto-Categorize to classify invoices.
                </div>
              ) : (
                <div className="space-y-4">
                  {data.category_breakdown.map((cat, idx) => {
                    const colors = ['var(--signal)', 'var(--iris)', 'var(--emerald)', 'var(--amber)', 'var(--rose)'];
                    const barColor = colors[idx % colors.length];
                    return (
                      <div key={cat.category} className="space-y-1.5">
                        <div className="flex items-baseline justify-between gap-4 text-sm">
                          <div className="min-w-0 truncate">
                            <span className="font-medium text-[var(--text)]">{cat.category}</span>
                            <span className="ml-2 font-mono-num text-[11px] text-[var(--text-muted)]">
                              {cat.invoice_count} inv
                            </span>
                          </div>
                          <div className="font-mono-num shrink-0 text-right">
                            <span className="text-[var(--text)] font-medium">{formatMoney(cat.total_amount, currency)}</span>
                            <span className="ml-2 text-[11px] text-[var(--text-muted)]">{cat.share_pct.toFixed(1)}%</span>
                          </div>
                        </div>
                        <div className="h-[3px] w-full bg-[var(--border)] overflow-hidden">
                          <div
                            className="h-full transition-all duration-500"
                            style={{ width: `${Math.min(100, Math.max(1, cat.share_pct))}%`, backgroundColor: barColor }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="xl:col-span-6 border-t border-[var(--border)] pt-5">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">06 / Statutory Ledger</div>
              <h2 className="font-display text-lg font-medium mt-0.5 mb-4">Tax Summary (GST Split)</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-sm border-collapse">
                  <thead>
                    <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                      <th className="py-2.5 text-left font-medium">Component</th>
                      <th className="py-2.5 text-right font-medium">Share</th>
                      <th className="py-2.5 text-right font-medium">Amount</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)]">
                    {taxRows.map((row) => (
                      <tr key={row.label} className={row.bold ? 'bg-[var(--surface)]' : ''}>
                        <td className="py-3 pr-3">
                          <div className="flex items-center gap-2">
                            <span className="h-2 w-2 shrink-0" style={{ backgroundColor: row.accent }} />
                            <span className={row.bold ? 'font-semibold text-[var(--text)]' : 'text-[var(--text)]'}>{row.label}</span>
                          </div>
                          <div className="text-[11px] text-[var(--text-muted)] pl-4 mt-0.5">{row.note}</div>
                        </td>
                        <td className="py-3 text-right font-mono-num text-xs text-[var(--text-secondary)]">
                          {row.share}
                        </td>
                        <td className={`py-3 text-right font-mono-num ${row.bold ? 'font-semibold text-[var(--emerald)]' : 'text-[var(--text)]'}`}>
                          {formatMoney(row.amount, currency)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          {/* 07 / Anomaly Outliers Strip */}
          <section className="border-t border-[var(--border)] pt-5">
            <div className="flex items-baseline justify-between mb-4">
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--amber)]">07 / Statistical Outliers</div>
                <h2 className="font-display text-lg font-medium mt-0.5">Spend Anomalies</h2>
              </div>
              <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                {data.anomalies.length} flagged
              </span>
            </div>
            {data.anomalies.length === 0 ? (
              <div className="border border-dashed border-[var(--border)] px-5 py-6 text-sm text-[var(--text-muted)] flex items-center gap-2.5">
                <AlertTriangle className="h-4 w-4 text-[var(--emerald)] shrink-0" />
                No statistical invoice outliers detected in the active window.
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 border-t border-l border-[var(--border)]">
                {data.anomalies.map((a) => (
                  <button
                    key={a.invoice_id}
                    type="button"
                    onClick={() => onSelectInvoice(a.invoice_id)}
                    className="group text-left p-4 border-r border-b border-[var(--border)] bg-[var(--surface)]/50 hover:bg-[var(--surface-elevated)] transition-colors cursor-pointer"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--amber)] flex items-center gap-1.5">
                          <AlertTriangle className="h-3 w-3 shrink-0" />
                          z-score {a.z_score.toFixed(2)}
                        </div>
                        <div className="mt-1 font-medium text-sm text-[var(--text)] truncate">
                          {a.vendor_name || 'Unknown Vendor'}
                        </div>
                        <div className="font-mono-num text-[11px] text-[var(--text-muted)]">
                          {a.invoice_number || `Invoice #${a.invoice_id}`}
                        </div>
                      </div>
                      <ArrowUpRight className="h-4 w-4 text-[var(--text-muted)] group-hover:text-[var(--signal)] shrink-0" />
                    </div>
                    <div className="mt-3 flex items-baseline justify-between gap-2">
                      <span className="font-mono-num text-lg font-semibold text-[var(--rose)]">
                        {formatMoney(a.amount, currency)}
                      </span>
                      <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                        Expected {a.expected_range}
                      </span>
                    </div>
                    <p className="mt-2 text-xs text-[var(--text-secondary)] line-clamp-2">{a.reason}</p>
                  </button>
                ))}
              </div>
            )}
          </section>

          {/* 08 / Historical 3-Month Spend Forecast */}
          <section className="border-t border-[var(--border)] pt-5">
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2 mb-4">
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--iris)]">08 / Predictive Telemetry</div>
                <h2 className="font-display text-lg font-medium mt-0.5">Historical & 3-Month Spend Forecast</h2>
              </div>
              {data.forecast.length > 0 && (
                <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                  Method: {data.forecast[0].method}
                </div>
              )}
            </div>

            {forecastSeries.length === 0 ? (
              <EmptyState
                icon={<TrendingUp className="h-6 w-6" />}
                title="Insufficient history for forecast"
                description="At least a few dated monthly periods are required to project spend."
              />
            ) : (
              <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
                <div className="xl:col-span-9 h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={forecastSeries}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                      <XAxis dataKey="month" tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} />
                      <YAxis tickFormatter={(v) => formatCompactMoney(v, currency)} tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} width={68} />
                      <Tooltip
                        contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }}
                        formatter={(v: number) => formatMoney(v, currency)}
                      />
                      <Legend wrapperStyle={{ fontSize: 11, fontFamily: 'JetBrains Mono' }} />
                      <Bar dataKey="actual" name="Actual Spend" barSize={28}>
                        {forecastSeries.map((entry, idx) => (
                          <Cell key={idx} fill={entry.actual !== null ? '#38bdf8' : 'transparent'} />
                        ))}
                      </Bar>
                      <Line
                        type="monotone"
                        dataKey="projected"
                        name="Projected Forecast"
                        stroke="#818cf8"
                        strokeWidth={2.5}
                        strokeDasharray="6 4"
                        dot={{ r: 4, fill: '#818cf8' }}
                        connectNulls
                      />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>

                <div className="xl:col-span-3 border-l-0 xl:border-l border-[var(--border)] xl:pl-6 divide-y divide-[var(--border)]">
                  {data.forecast.map((f) => (
                    <div key={f.month} className="py-3 first:pt-0">
                      <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--iris)]">
                        {f.month} · Forecast
                      </div>
                      <div className="mt-1 font-mono-num text-xl font-semibold text-[var(--text)]">
                        {formatMoney(f.projected_spend, currency)}
                      </div>
                      <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">{f.method}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* 09 / Live Budget Tracker */}
          <section className="border-t border-[var(--border)] pt-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-5">
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">09 / Guardrails</div>
                <h2 className="font-display text-lg font-medium mt-0.5">Live Budget Tracker</h2>
              </div>
              {canManage && (
                <Button variant="primary" size="sm" onClick={() => setBudgetModalOpen(true)}>
                  <Plus className="h-3.5 w-3.5" /> New Budget
                </Button>
              )}
            </div>

            {data.budgets.length === 0 ? (
              <EmptyState
                icon={<Wallet className="h-7 w-7" />}
                title="No budgets configured"
                description="Set monthly, quarterly, or annual spending thresholds to track live utilization across categories."
                action={
                  canManage ? (
                    <Button variant="signal" size="sm" onClick={() => setBudgetModalOpen(true)}>
                      <Plus className="h-3.5 w-3.5" /> Create First Budget
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <div className="divide-y divide-[var(--border)] border-y border-[var(--border)]">
                {data.budgets.map((b) => {
                  const st = BUDGET_STATUS_STYLE[b.status] || BUDGET_STATUS_STYLE.ok;
                  const clampedPct = Math.min(100, Math.max(0, b.utilization_pct));
                  const periodTag =
                    b.period === 'monthly' && b.month
                      ? `${b.year}-${String(b.month).padStart(2, '0')} · monthly`
                      : `${b.year} · ${b.period}`;
                  return (
                    <div key={b.id} className="py-5 flex flex-col gap-3">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2.5">
                            <span className="font-display text-base font-medium text-[var(--text)]">{b.name}</span>
                            <span
                              className="inline-flex items-center gap-1.5 px-2 py-0.5 text-[10px] font-mono-num uppercase tracking-wider"
                              style={{ backgroundColor: st.bg, color: st.fg }}
                            >
                              <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: st.fg }} />
                              {st.label}
                            </span>
                            {b.category && (
                              <span className="font-mono-num text-[10px] uppercase tracking-wider px-2 py-0.5 border border-[var(--border)] text-[var(--text-secondary)]">
                                {b.category}
                              </span>
                            )}
                          </div>
                          <div className="mt-1 font-mono-num text-[11px] text-[var(--text-muted)]">
                            {periodTag} · Alert at {b.alert_threshold_pct}%
                            {b.notes ? ` · ${b.notes}` : ''}
                          </div>
                        </div>

                        <div className="flex items-center gap-4 shrink-0">
                          <div className="text-right font-mono-num">
                            <div className="text-sm font-semibold text-[var(--text)]">
                              {formatMoney(b.actual_spend, currency)}{' '}
                              <span className="text-[var(--text-muted)] font-normal">/ {formatMoney(b.limit_amount, currency)}</span>
                            </div>
                            <div className="text-[11px]" style={{ color: st.fg }}>
                              {b.utilization_pct.toFixed(1)}% utilized
                            </div>
                          </div>
                          {canManage && (
                            <button
                              type="button"
                              aria-label={`Delete budget ${b.name}`}
                              onClick={() => setDeleteTarget(b)}
                              className="p-1.5 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer transition-colors"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="relative h-[4px] w-full bg-[var(--border)] overflow-hidden">
                        <div
                          className="h-full transition-all duration-500"
                          style={{ width: `${clampedPct}%`, backgroundColor: st.bar }}
                        />
                        <div
                          title={`Alert threshold ${b.alert_threshold_pct}%`}
                          className="absolute top-0 bottom-0 w-[1px] bg-[var(--text)]/50"
                          style={{ left: `${Math.min(100, Math.max(0, b.alert_threshold_pct))}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </>
      )}

      {/* Create Budget Modal */}
      <Modal
        open={budgetModalOpen}
        onClose={() => setBudgetModalOpen(false)}
        title="Create Budget Guardrail"
      >
        <form onSubmit={handleCreateBudget} className="space-y-4">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
              Budget Name *
            </label>
            <input
              required
              value={bName}
              onChange={(e) => setBName(e.target.value)}
              placeholder="e.g., Cloud Infrastructure Q3"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                Category (optional)
              </label>
              <input
                list="fi-categories-list"
                value={bCategory}
                onChange={(e) => setBCategory(e.target.value)}
                placeholder="All Categories"
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
              />
              <datalist id="fi-categories-list">
                {categoriesFromData.map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                Period
              </label>
              <select
                value={bPeriod}
                onChange={(e) => setBPeriod(e.target.value as 'monthly' | 'quarterly' | 'yearly')}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
              >
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
                <option value="yearly">Yearly</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                Year
              </label>
              <input
                type="number"
                value={bYear}
                onChange={(e) => setBYear(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]"
              />
            </div>
            {bPeriod === 'monthly' && (
              <div>
                <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                  Month (1–12)
                </label>
                <input
                  type="number"
                  min={1}
                  max={12}
                  value={bMonth}
                  onChange={(e) => setBMonth(e.target.value)}
                  className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]"
                />
              </div>
            )}
            <div className={bPeriod === 'monthly' ? '' : 'sm:col-span-2'}>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
                Alert Threshold (%)
              </label>
              <input
                type="number"
                min={10}
                max={100}
                value={bThreshold}
                onChange={(e) => setBThreshold(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]"
              />
            </div>
          </div>

          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
              Limit Amount ({currency}) *
            </label>
            <input
              required
              type="number"
              min={1}
              step="0.01"
              value={bLimit}
              onChange={(e) => setBLimit(e.target.value)}
              placeholder="e.g., 250000"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]"
            />
          </div>

          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1.5">
              Notes
            </label>
            <textarea
              rows={2}
              value={bNotes}
              onChange={(e) => setBNotes(e.target.value)}
              placeholder="Optional governance context…"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" type="button" onClick={() => setBudgetModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={savingBudget}>
              {savingBudget && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Create Budget
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete Budget"
        message={`Remove budget "${deleteTarget?.name || ''}"? Historical invoice data will not be affected.`}
        confirmLabel="Delete"
        danger
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleDeleteBudget}
      />
    </div>
  );
}
