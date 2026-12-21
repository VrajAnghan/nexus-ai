import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../lib/api';
import { formatCompactMoney, formatMoney } from '../lib/format';
import type { InvoiceAnalyticsData } from '../types';
import { PageHeader, SkeletonRows } from '../components/ui/Primitives';

const PALETTE = ['#38bdf8', '#818cf8', '#10b981', '#f59e0b', '#f43f5e', '#94a3b8'];

export function InvoiceAnalyticsPage() {
  const [data, setData] = useState<InvoiceAnalyticsData | null>(null);
  const [statusFilter, setStatusFilter] = useState('all');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api
      .invoiceAnalytics({ status: statusFilter })
      .then(setData)
      .finally(() => setLoading(false));
  }, [statusFilter]);

  return (
    <div className="space-y-10">
      <PageHeader
        eyebrow="Invoice Intelligence / Analytics"
        title="Financial Analytics"
        description="Real-time SQLite aggregations computed strictly with Python Decimal arithmetic."
        actions={
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase tracking-wider"
          >
            <option value="all">All Statuses</option>
            <option value="Approved">Approved Only</option>
            <option value="Needs Review">Needs Review</option>
            <option value="Rejected">Rejected</option>
          </select>
        }
      />

      {loading || !data ? (
        <SkeletonRows count={6} />
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
            {[
              { label: 'Total Spend', value: formatMoney(data.total_spend, data.currency), sub: `${data.invoice_count} invoices` },
              { label: 'Avg Invoice Value', value: formatMoney(data.average_invoice_value, data.currency), sub: `Subtotal ${formatCompactMoney(data.total_subtotal, data.currency)}` },
              { label: 'Total GST', value: formatMoney(data.total_gst, data.currency), sub: `CGST ${formatCompactMoney(data.total_cgst)} · SGST ${formatCompactMoney(data.total_sgst)}` },
              {
                label: 'MoM Variance',
                value: data.mom_change_pct !== null ? `${data.mom_change_pct > 0 ? '+' : ''}${data.mom_change_pct}%` : '—',
                sub: `${formatCompactMoney(data.previous_month_spend)} → ${formatCompactMoney(data.current_month_spend)}`,
              },
            ].map((k) => (
              <div key={k.label} className="py-6 px-4 first:pl-0 last:pr-0">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">{k.label}</div>
                <div className="mt-2 font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em]">{k.value}</div>
                <div className="mt-1 text-xs text-[var(--text-muted)]">{k.sub}</div>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-12 gap-8">
            <div className="xl:col-span-8 border-t border-[var(--border)] pt-5">
              <h2 className="font-display text-lg font-medium mb-4">Monthly Spend vs GST</h2>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={data.monthly_spending}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="month" tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} />
                    <YAxis tickFormatter={(v) => formatCompactMoney(v, data.currency)} tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} width={68} />
                    <Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }} formatter={(v: number) => formatMoney(v, data.currency)} />
                    <Legend />
                    <Line type="monotone" dataKey="total_amount" name="Total Spend" stroke="#38bdf8" strokeWidth={2} dot={{ r: 3 }} />
                    <Line type="monotone" dataKey="subtotal" name="Subtotal" stroke="#10b981" strokeWidth={1.5} dot={false} />
                    <Line type="monotone" dataKey="gst_amount" name="GST" stroke="#818cf8" strokeWidth={1.5} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="xl:col-span-4 border-t border-[var(--border)] pt-5">
              <h2 className="font-display text-lg font-medium mb-4">Status Distribution</h2>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={data.status_distribution} dataKey="count" nameKey="status" innerRadius={58} outerRadius={92} paddingAngle={2}>
                      {data.status_distribution.map((_, i) => (
                        <Cell key={i} fill={PALETTE[i % PALETTE.length]} />
                      ))}
                    </Pie>
                    <Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }} />
                    <Legend />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-8">
            <div className="border-t border-[var(--border)] pt-5">
              <h2 className="font-display text-lg font-medium mb-4">Category-Wise Spend</h2>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.category_spending}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="category" tick={{ fill: 'var(--text-muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
                    <YAxis tickFormatter={(v) => formatCompactMoney(v)} tick={{ fill: 'var(--text-muted)', fontSize: 11, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} width={64} />
                    <Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }} formatter={(v: number) => formatMoney(v, data.currency)} />
                    <Bar dataKey="total_amount" fill="#38bdf8" barSize={28} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="border-t border-[var(--border)] pt-5">
              <h2 className="font-display text-lg font-medium mb-4">Top Vendors Ledger</h2>
              <div className="divide-y divide-[var(--border)]">
                {data.vendor_spending.slice(0, 8).map((v) => (
                  <div key={v.vendor_name} className="flex items-center justify-between py-2.5 text-sm">
                    <div className="min-w-0 pr-3">
                      <div className="truncate font-medium">{v.vendor_name}</div>
                      <div className="font-mono-num text-[10px] text-[var(--text-muted)]">{v.invoice_count} invoice(s)</div>
                    </div>
                    <div className="text-right font-mono-num shrink-0">
                      <div className="font-medium">{formatMoney(v.total_amount, data.currency)}</div>
                      <div className="text-[10px] text-[var(--text-muted)]">GST {formatMoney(v.gst_amount, data.currency)}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
