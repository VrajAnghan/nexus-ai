import { useEffect, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  ArrowUpRight,
  Building2,
  FileText,
  ListTodo,
  Mail,
  MessageSquare,
  Mic,
  ShieldAlert,
  Sparkles,
  Upload,
} from 'lucide-react';
import { Button, SkeletonRows, StatusPill } from '../components/ui/Primitives';
import { api } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatCompactMoney, formatMoney, formatRelativeTime } from '../lib/format';
import type { ConversationSummary, NavRoute, OverviewData } from '../types';

export function OverviewPage({
  dark,
  workspaceName,
  userName,
  onNavigate,
  onSelectInvoice,
  onOpenAssistant,
  onResumeChat,
}: {
  dark: boolean;
  workspaceName: string;
  userName?: string;
  onNavigate: (r: NavRoute) => void;
  onSelectInvoice: (id: number) => void;
  onOpenAssistant: () => void;
  onResumeChat?: (convId: string) => void;
}) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [recentChats, setRecentChats] = useState<ConversationSummary[]>([]);
  const [pulse, setPulse] = useState<{
    vendors: number;
    openRisks: number;
    openTasks: number;
    needsReply: number;
    meetings: number;
  }>({ vendors: 0, openRisks: 0, openTasks: 0, needsReply: 0, meetings: 0 });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      api.overview(),
      api.conversations().catch(() => []),
      ecoApi.vendors().catch(() => []),
      ecoApi.riskAlerts({ status: 'open' }).catch(() => ({ items: [], counts: {} })),
      ecoApi.tasks().catch(() => []),
      ecoApi.emails({ status: 'needs_reply' }).catch(() => []),
      ecoApi.meetings().catch(() => []),
    ])
      .then(([ov, convs, vendors, risks, tasks, emails, meetings]) => {
        setRecentChats(convs.slice(0, 4));
        setData(ov);
        setPulse({
          vendors: vendors.length,
          openRisks: risks.items.length,
          openTasks: tasks.filter((t) => t.status !== 'done' && t.status !== 'cancelled').length,
          needsReply: emails.length,
          meetings: meetings.length,
        });
      })
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return <SkeletonRows count={8} />;
  }
  if (!data) {
    return <div className="text-sm text-[var(--rose)]">Failed to load overview metrics.</div>;
  }

  const firstName = userName?.trim().split(/\s+/)[0];
  const todayLabel = new Date().toLocaleDateString('en-US', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  });
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';

  const statusSummary =
    data.pending_reviews > 0
      ? `${data.pending_reviews} invoice${data.pending_reviews === 1 ? '' : 's'} waiting for review.`
      : 'Everything is up to date.';

  const chartStroke = dark ? '#FAF9F6' : '#141414';
  const gstStroke = '#B45309';

  return (
    <div className="space-y-10">
      {/* Editorial Hero Header */}
      <section className="pt-2 pb-6 border-b border-[var(--border)] flex flex-col lg:flex-row lg:items-end justify-between gap-6">
        <div className="max-w-2xl">
          <p className="font-editorial italic text-[15px] text-[var(--text-muted)] mb-2">
            {todayLabel} · {workspaceName}
          </p>
          <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-[-0.03em] leading-[1.12] text-[var(--text)]">
            {greeting}
            {firstName ? `, ${firstName}` : ''}.{' '}
            <span className="text-[var(--text-secondary)] font-normal">{statusSummary}</span>
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          <Button variant="secondary" size="md" onClick={() => onNavigate('invoice-upload')}>
            <Upload className="h-3.5 w-3.5" /> Upload invoice
          </Button>
          <Button variant="primary" size="md" onClick={onOpenAssistant}>
            <Sparkles className="h-3.5 w-3.5" /> Ask NEXUS
          </Button>
        </div>
      </section>

      {/* Primary Open Hairline Metrics (4 Columns, Tabular Nums) */}
      <section className="grid grid-cols-2 lg:grid-cols-4 border-b border-[var(--border)] pb-8 gap-6 lg:gap-8">
        <div>
          <div className="text-xs font-medium text-[var(--text-muted)]">Total invoice volume</div>
          <div className="mt-2 font-display text-2xl sm:text-3xl font-semibold tracking-[-0.025em] tabular-nums text-[var(--text)]">
            {formatMoney(data.total_invoice_value, data.currency)}
          </div>
          <div className="mt-1.5 text-xs text-[var(--text-secondary)] tabular-nums">
            {data.total_invoices} invoices · GST {formatCompactMoney(data.total_gst_value, data.currency)}
          </div>
        </div>

        <div>
          <div className="text-xs font-medium text-[var(--text-muted)]">Verified invoices</div>
          <div className="mt-2 font-display text-2xl sm:text-3xl font-semibold tracking-[-0.025em] tabular-nums text-[var(--emerald)]">
            {data.approved_invoices}
          </div>
          <div className="mt-1.5 text-xs text-[var(--text-secondary)] tabular-nums">
            {data.rejected_invoices} rejected · validated clean
          </div>
        </div>

        <button
          onClick={() => onNavigate('invoice-review')}
          className="text-left group cursor-pointer"
        >
          <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
            <span>Pending approvals</span>
            <ArrowUpRight className="h-3.5 w-3.5 opacity-0 group-hover:opacity-100 transition-opacity" />
          </div>
          <div
            className="mt-2 font-display text-2xl sm:text-3xl font-semibold tracking-[-0.025em] tabular-nums"
            style={{ color: data.pending_reviews > 0 ? 'var(--signal)' : 'var(--text)' }}
          >
            {data.pending_reviews}
          </div>
          <div className="mt-1.5 text-xs text-[var(--text-secondary)]">
            {data.unparsed_date_invoices > 0
              ? `${data.unparsed_date_invoices} with date issues`
              : 'Review & approval queue'}
          </div>
        </button>

        <button
          onClick={() => onNavigate('documents')}
          className="text-left group cursor-pointer"
        >
          <div className="flex items-center justify-between text-xs font-medium text-[var(--text-muted)]">
            <span>Knowledge documents</span>
            <ArrowUpRight className="h-3.5 w-3.5 opacity-0 group-hover:opacity-100 transition-opacity" />
          </div>
          <div className="mt-2 font-display text-2xl sm:text-3xl font-semibold tracking-[-0.025em] tabular-nums text-[var(--text)]">
            {data.total_documents}
          </div>
          <div className="mt-1.5 text-xs text-[var(--text-secondary)] tabular-nums">
            {data.indexed_documents} indexed · {data.total_collections} collections
          </div>
        </button>
      </section>

      {/* Connected Ecosystem Pulse Strip */}
      <section className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        {[
          { label: 'Active vendors', value: pulse.vendors, route: 'vendors' as NavRoute, icon: Building2 },
          {
            label: 'Open risks',
            value: pulse.openRisks,
            route: 'risks' as NavRoute,
            icon: ShieldAlert,
            tone: pulse.openRisks > 0 ? 'text-[var(--rose)]' : 'text-[var(--emerald)]',
          },
          { label: 'Active tasks', value: pulse.openTasks, route: 'workflows' as NavRoute, icon: ListTodo },
          { label: 'Emails to reply', value: pulse.needsReply, route: 'emails' as NavRoute, icon: Mail },
          { label: 'Meeting notes', value: pulse.meetings, route: 'meetings' as NavRoute, icon: Mic },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.label}
              onClick={() => onNavigate(item.route)}
              className="flex items-center justify-between rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] px-4 py-3 text-left hover:border-[var(--border-strong)] transition-colors cursor-pointer group"
            >
              <div>
                <div className="text-[11px] font-medium text-[var(--text-muted)]">{item.label}</div>
                <div className={`mt-0.5 font-display text-lg font-semibold tabular-nums ${item.tone || 'text-[var(--text)]'}`}>
                  {item.value}
                </div>
              </div>
              <Icon className="h-4 w-4 text-[var(--text-muted)] group-hover:text-[var(--text)] transition-colors" />
            </button>
          );
        })}
      </section>

      {/* 12-Column Editorial Split: Left 7 Cols (Invoices + Monthly Spend), Right 5 Cols (Assistant + Activity) */}
      <section className="grid grid-cols-1 xl:grid-cols-12 gap-8 items-start">
        {/* Left 7 Cols */}
        <div className="xl:col-span-7 space-y-8">
          {/* Recent Invoices */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] overflow-hidden">
            <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--border)]">
              <div>
                <h2 className="font-display text-base font-semibold tracking-tight">Recent invoices</h2>
                <p className="text-xs text-[var(--text-muted)]">Click any invoice to inspect line items and validation</p>
              </div>
              <button
                onClick={() => onNavigate('invoices')}
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
              >
                View all <ArrowUpRight className="h-3.5 w-3.5" />
              </button>
            </div>

            {data.recent_invoices.length === 0 ? (
              <div className="px-5 py-10 text-center text-xs text-[var(--text-muted)]">
                No invoices uploaded yet. Upload your first invoice to begin extraction.
              </div>
            ) : (
              <div className="divide-y divide-[var(--border)]">
                {data.recent_invoices.map((inv) => (
                  <button
                    key={inv.id}
                    onClick={() => onSelectInvoice(inv.id)}
                    className="w-full flex items-center justify-between px-5 py-3.5 text-left hover:bg-[var(--bg-subtle)]/70 transition-colors cursor-pointer"
                  >
                    <div className="min-w-0 pr-4">
                      <div className="text-sm font-medium text-[var(--text)] truncate">
                        {inv.vendor_name || 'Unknown Vendor'}
                      </div>
                      <div className="mt-0.5 font-mono-num text-[11px] text-[var(--text-muted)]">
                        #{inv.id} · {inv.invoice_number || '—'} · {inv.invoice_date || 'No date'}
                      </div>
                    </div>
                    <div className="flex items-center gap-4 shrink-0">
                      <StatusPill status={inv.status} />
                      <div className="font-mono-num text-sm font-semibold tabular-nums text-[var(--text)] min-w-[92px] text-right">
                        {formatMoney(inv.total_amount, data.currency)}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Monthly Spending & Top Vendors */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] p-5">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h2 className="font-display text-base font-semibold tracking-tight">Monthly spending</h2>
                <p className="text-xs text-[var(--text-muted)]">Verified invoice totals vs. GST across parsed dates</p>
              </div>
              <button
                onClick={() => onNavigate('finance')}
                className="inline-flex items-center gap-1 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
              >
                Analytics <ArrowUpRight className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="h-64 w-full">
              {data.monthly_spending.length === 0 ? (
                <div className="h-full flex items-center justify-center rounded-md border border-dashed border-[var(--border)] text-xs text-[var(--text-muted)]">
                  No dated invoices yet.
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={data.monthly_spending}>
                    <defs>
                      <linearGradient id="nexusEditorialSpend" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor={chartStroke} stopOpacity={0.14} />
                        <stop offset="95%" stopColor={chartStroke} stopOpacity={0.0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis
                      dataKey="month"
                      tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      tickFormatter={(v) => formatCompactMoney(v, data.currency)}
                      tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }}
                      axisLine={false}
                      tickLine={false}
                      width={68}
                    />
                    <Tooltip
                      contentStyle={{
                        background: 'var(--surface-elevated)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: '6px',
                        fontSize: 12,
                      }}
                      formatter={(val: number, name: string) => [
                        formatMoney(val, data.currency),
                        name === 'total_amount' ? 'Total Spend' : 'GST',
                      ]}
                    />
                    <Area
                      type="monotone"
                      dataKey="total_amount"
                      stroke={chartStroke}
                      strokeWidth={2}
                      fill="url(#nexusEditorialSpend)"
                    />
                    <Area type="monotone" dataKey="gst_amount" stroke={gstStroke} strokeWidth={1.5} fill="none" />
                  </AreaChart>
                </ResponsiveContainer>
              )}
            </div>
          </div>
        </div>

        {/* Right 5 Cols */}
        <div className="xl:col-span-5 space-y-6">
          {/* Quick AI Assistant Card */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] p-5">
            <div className="flex items-center justify-between mb-2">
              <div className="inline-flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-[var(--signal)]" />
                <h2 className="font-display text-base font-semibold tracking-tight">Quick AI Assistant</h2>
              </div>
              <span className="rounded-full bg-[var(--bg-subtle)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)]">
                Invoices + Docs
              </span>
            </div>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed mb-4">
              Query verified invoice totals, compare policy documents with citations, or trigger approval workflows.
            </p>
            <div className="space-y-2 mb-4">
              {[
                'Which invoices are pending approval right now?',
                'Summarize total GST and top vendors this month',
                'Check company reimbursement limits in policy docs',
              ].map((prompt) => (
                <button
                  key={prompt}
                  onClick={onOpenAssistant}
                  className="w-full text-left rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-xs text-[var(--text-secondary)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
                >
                  “{prompt}”
                </button>
              ))}
            </div>
            <Button variant="primary" size="md" onClick={onOpenAssistant} className="w-full">
              <Sparkles className="h-3.5 w-3.5" /> Open Unified Assistant
            </Button>
          </div>

          {/* Top Vendors Compact Chart */}
          {data.top_vendors.length > 0 && (
            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] p-5">
              <div className="flex items-center justify-between mb-3">
                <h2 className="font-display text-base font-semibold tracking-tight">Top vendors</h2>
                <button
                  onClick={() => onNavigate('vendors')}
                  className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
                >
                  Directory
                </button>
              </div>
              <div className="h-44 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.top_vendors.slice(0, 5)} layout="vertical" margin={{ left: 6, right: 12 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
                    <XAxis
                      type="number"
                      tickFormatter={(v) => formatCompactMoney(v, data.currency)}
                      tick={{ fill: 'var(--text-muted)', fontSize: 10, fontFamily: 'JetBrains Mono' }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      type="category"
                      dataKey="vendor_name"
                      width={110}
                      tick={{ fill: 'var(--text-secondary)', fontSize: 11 }}
                      axisLine={false}
                      tickLine={false}
                      tickFormatter={(s: string) => (s.length > 15 ? s.slice(0, 14) + '…' : s)}
                    />
                    <Tooltip
                      contentStyle={{
                        background: 'var(--surface-elevated)',
                        border: '1px solid var(--border-strong)',
                        borderRadius: '6px',
                        fontSize: 12,
                      }}
                      formatter={(val: number) => [formatMoney(val, data.currency), 'Total Spend']}
                    />
                    <Bar dataKey="total_amount" fill={chartStroke} radius={[0, 4, 4, 0]} barSize={14} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {/* Recent Activity & Knowledge Docs */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] p-5 space-y-5">
            <div>
              <div className="flex items-center justify-between mb-3">
                <h2 className="font-display text-sm font-semibold flex items-center gap-2">
                  <MessageSquare className="h-3.5 w-3.5 text-[var(--text-muted)]" /> Recent activity
                </h2>
                <button
                  onClick={() => onNavigate('activity')}
                  className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
                >
                  Full log
                </button>
              </div>
              <div className="divide-y divide-[var(--border)]">
                {data.recent_activity.length === 0 ? (
                  <p className="py-4 text-xs text-[var(--text-muted)]">
                    Activity events will appear here as your team works.
                  </p>
                ) : (
                  data.recent_activity.slice(0, 5).map((ev) => (
                    <div key={ev.id} className="py-2.5 first:pt-0 last:pb-0">
                      <div className="text-xs text-[var(--text)] leading-snug">{ev.summary}</div>
                      <div className="mt-1 text-[11px] text-[var(--text-muted)] tabular-nums">
                        <span className="capitalize">{ev.module}</span> · {ev.user_name || 'System'} · {formatRelativeTime(ev.created_at)}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {recentChats.length > 0 && (
              <div className="pt-4 border-t border-[var(--border)]">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="font-display text-sm font-semibold flex items-center gap-2">
                    <MessageSquare className="h-3.5 w-3.5 text-[#4338CA]" /> Recent AI chats
                  </h2>
                  <button
                    onClick={() => onNavigate('assistant')}
                    className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
                  >
                    Open AI
                  </button>
                </div>
                <div className="divide-y divide-[var(--border)]">
                  {recentChats.map((chat) => (
                    <button
                      key={chat.conversation_id}
                      type="button"
                      onClick={() => {
                        if (onResumeChat) onResumeChat(chat.conversation_id);
                        else onNavigate('assistant');
                      }}
                      className="w-full py-2 first:pt-0 last:pb-0 flex items-center justify-between gap-3 text-left hover:opacity-80 cursor-pointer"
                    >
                      <span className="text-xs font-medium text-[var(--text)] truncate">
                        {chat.title || 'Untitled chat'}
                      </span>
                      <span className="font-mono-num text-[10px] text-[var(--text-muted)] shrink-0">
                        {formatRelativeTime(chat.updated_at)}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {data.recent_documents.length > 0 && (
              <div className="pt-4 border-t border-[var(--border)]">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="font-display text-sm font-semibold flex items-center gap-2">
                    <FileText className="h-3.5 w-3.5 text-[var(--text-muted)]" /> Recent knowledge docs
                  </h2>
                  <button
                    onClick={() => onNavigate('documents')}
                    className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
                  >
                    Library
                  </button>
                </div>
                <div className="divide-y divide-[var(--border)]">
                  {data.recent_documents.slice(0, 3).map((doc) => (
                    <div key={doc.id} className="py-2 first:pt-0 last:pb-0 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-xs font-medium truncate">{doc.filename}</div>
                        <div className="font-mono-num text-[10px] text-[var(--text-muted)] uppercase">
                          {doc.file_type} · {doc.chunks_count} chunks
                        </div>
                      </div>
                      <StatusPill status={doc.status} />
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
