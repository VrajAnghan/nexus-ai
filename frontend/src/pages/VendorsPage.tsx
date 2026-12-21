import { useCallback, useEffect, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowUpRight,
  Building2,
  Edit3,
  Globe,
  Loader2,
  Mail,
  MapPin,
  Phone,
  Plus,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ecoApi } from '../lib/ecosystemApi';
import { formatCompactMoney, formatDate, formatMoney, roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { DuplicateVendorGroup, VendorProfile } from '../types/ecosystem';
import {
  Button,
  Drawer,
  EmptyState,
  Modal,
  PageHeader,
  SkeletonRows,
  StatusPill,
} from '../components/ui/Primitives';

interface VendorsPageProps {
  userRole: UserRole;
  onSelectInvoice: (id: number) => void;
  onToast: (type: 'success' | 'error' | 'info', message: string) => void;
}

const VENDOR_STATUS_STYLE: Record<VendorProfile['status'], { fg: string; bg: string }> = {
  active: { fg: 'var(--emerald)', bg: 'var(--emerald-soft)' },
  inactive: { fg: 'var(--text-muted)', bg: 'var(--surface-elevated)' },
  flagged: { fg: 'var(--rose)', bg: 'var(--rose-soft)' },
};

function VendorStatusBadge({ status }: { status: VendorProfile['status'] }) {
  const st = VENDOR_STATUS_STYLE[status] || VENDOR_STATUS_STYLE.active;
  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-0.5 text-[10px] font-mono-num uppercase tracking-wider"
      style={{ backgroundColor: st.bg, color: st.fg }}
    >
      <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: st.fg }} />
      {status}
    </span>
  );
}

function ScoreBar({ value, tone }: { value: number | null | undefined; tone?: 'auto' | 'emerald' }) {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return <span className="font-mono-num text-xs text-[var(--text-muted)]">—</span>;
  }
  const pct = Math.min(100, Math.max(0, value));
  const color =
    tone === 'emerald'
      ? pct >= 80
        ? 'var(--emerald)'
        : pct >= 55
          ? 'var(--amber)'
          : 'var(--rose)'
      : pct >= 75
        ? 'var(--signal)'
        : pct >= 50
          ? 'var(--amber)'
          : 'var(--rose)';
  return (
    <div className="flex items-center gap-2 min-w-[92px]">
      <div className="flex-1 h-[3px] bg-[var(--border)] overflow-hidden">
        <div className="h-full transition-all duration-300" style={{ width: `${pct}%`, backgroundColor: color }} />
      </div>
      <span className="font-mono-num text-[11px] w-9 text-right" style={{ color }}>
        {Math.round(pct)}
      </span>
    </div>
  );
}

interface VendorFormState {
  name: string;
  gstin: string;
  email: string;
  phone: string;
  address: string;
  website: string;
  category: string;
  payment_terms_days: string;
  status: VendorProfile['status'];
  notes: string;
}

const EMPTY_FORM: VendorFormState = {
  name: '',
  gstin: '',
  email: '',
  phone: '',
  address: '',
  website: '',
  category: '',
  payment_terms_days: '30',
  status: 'active',
  notes: '',
};

function vendorToForm(v: VendorProfile): VendorFormState {
  return {
    name: v.name || '',
    gstin: v.gstin || '',
    email: v.email || '',
    phone: v.phone || '',
    address: v.address || '',
    website: v.website || '',
    category: v.category || '',
    payment_terms_days: String(v.payment_terms_days ?? 30),
    status: v.status || 'active',
    notes: v.notes || '',
  };
}

export function VendorsPage({ userRole, onSelectInvoice, onToast }: VendorsPageProps) {
  const canManage = roleRank(userRole) >= 2;
  const [vendors, setVendors] = useState<VendorProfile[]>([]);
  const [duplicates, setDuplicates] = useState<DuplicateVendorGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState('all');

  // Create Modal
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createForm, setCreateForm] = useState<VendorFormState>(EMPTY_FORM);

  // Detail Drawer
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detail, setDetail] = useState<{
    vendor: VendorProfile;
    invoices: Array<Record<string, unknown>>;
    monthly_history: Array<{ month: string; total_amount: number; invoice_count: number }>;
  } | null>(null);
  const [editing, setEditing] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editForm, setEditForm] = useState<VendorFormState>(EMPTY_FORM);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiSummary, setAiSummary] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [vList, dList] = await Promise.all([
        ecoApi.vendors({
          search: search.trim() || undefined,
          status: statusFilter,
          category: categoryFilter,
        }),
        ecoApi.duplicateVendors().catch(() => [] as DuplicateVendorGroup[]),
      ]);
      setVendors(vList);
      setDuplicates(dList);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed loading vendors');
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, categoryFilter, onToast]);

  useEffect(() => {
    const t = setTimeout(loadData, search ? 220 : 0);
    return () => clearTimeout(t);
  }, [loadData, search]);

  const openDetail = useCallback(
    async (id: number) => {
      setSelectedId(id);
      setDetailLoading(true);
      setEditing(false);
      setAiSummary(null);
      try {
        const res = await ecoApi.vendorDetail(id);
        setDetail(res);
        setEditForm(vendorToForm(res.vendor));
      } catch (err) {
        onToast('error', err instanceof Error ? err.message : 'Failed loading vendor details');
        setSelectedId(null);
      } finally {
        setDetailLoading(false);
      }
    },
    [onToast],
  );

  const handleSync = async () => {
    setSyncing(true);
    try {
      const res = await ecoApi.syncVendors();
      onToast('success', `Synced ${res.synced} vendor profile(s) from invoice ledger.`);
      await loadData();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Vendor sync failed');
    } finally {
      setSyncing(false);
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!createForm.name.trim()) {
      onToast('error', 'Vendor name is required.');
      return;
    }
    setCreating(true);
    try {
      const created = await ecoApi.createVendor({
        name: createForm.name.trim(),
        gstin: createForm.gstin.trim() || null,
        email: createForm.email.trim() || null,
        phone: createForm.phone.trim() || null,
        address: createForm.address.trim() || null,
        website: createForm.website.trim() || null,
        category: createForm.category.trim() || null,
        payment_terms_days: Number(createForm.payment_terms_days) || 30,
        status: createForm.status,
        notes: createForm.notes.trim(),
      });
      onToast('success', `Vendor "${created.name}" created.`);
      setCreateOpen(false);
      setCreateForm(EMPTY_FORM);
      await loadData();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed creating vendor');
    } finally {
      setCreating(false);
    }
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setSavingEdit(true);
    try {
      const updated = await ecoApi.updateVendor(detail.vendor.id, {
        name: editForm.name.trim() || detail.vendor.name,
        gstin: editForm.gstin.trim() || null,
        email: editForm.email.trim() || null,
        phone: editForm.phone.trim() || null,
        address: editForm.address.trim() || null,
        website: editForm.website.trim() || null,
        category: editForm.category.trim() || null,
        payment_terms_days: Number(editForm.payment_terms_days) || 30,
        status: editForm.status,
        notes: editForm.notes.trim(),
      });
      setDetail((prev) => (prev ? { ...prev, vendor: updated } : prev));
      setEditing(false);
      onToast('success', `Updated "${updated.name}".`);
      await loadData();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed updating vendor');
    } finally {
      setSavingEdit(false);
    }
  };

  const handleAiSummary = async () => {
    if (!detail) return;
    setAiLoading(true);
    try {
      const res = await ecoApi.vendorAiSummary(detail.vendor.id);
      setAiSummary(res.summary);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'AI summary generation failed');
    } finally {
      setAiLoading(false);
    }
  };

  const categories = useMemo(() => {
    const set = new Set<string>();
    vendors.forEach((v) => {
      if (v.category) set.add(v.category);
    });
    return Array.from(set).sort();
  }, [vendors]);

  const kpis = useMemo(() => {
    const total = vendors.length;
    const active = vendors.filter((v) => v.status === 'active').length;
    const flagged = vendors.filter((v) => v.status === 'flagged').length;
    const combinedSpend = vendors.reduce((s, v) => s + (v.total_spend || 0), 0);
    const avgPass =
      total > 0
        ? vendors.reduce((s, v) => s + (v.validation_pass_rate || 0), 0) / total
        : 0;
    return { total, active, flagged, combinedSpend, avgPass };
  }, [vendors]);

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Invoice Intelligence / Counterparty Registry"
        title="Vendor Intelligence"
        description="Centralized vendor master synchronized from your invoice ledger, with performance scoring, validation pass rates, duplicate detection, and AI relationship briefs."
        actions={
          <>
            {canManage && (
              <Button variant="secondary" size="sm" onClick={handleSync} disabled={syncing}>
                <RefreshCw className={`h-3.5 w-3.5 ${syncing ? 'animate-spin' : ''}`} />
                Sync from Invoices
              </Button>
            )}
            {canManage && (
              <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> Add Vendor
              </Button>
            )}
          </>
        }
      />

      {/* Hairline KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
        {[
          { label: 'Registered Vendors', value: String(kpis.total), sub: `${kpis.active} active counterparties`, accent: 'var(--text)' },
          { label: 'Combined Ledger Spend', value: formatMoney(kpis.combinedSpend), sub: 'Across filtered vendors', accent: 'var(--signal)' },
          { label: 'Avg Pass Rate', value: `${kpis.avgPass.toFixed(1)}%`, sub: 'Validation clean ratio', accent: 'var(--emerald)' },
          { label: 'Flagged / Duplicates', value: `${kpis.flagged} / ${duplicates.length}`, sub: 'Needs stewardship review', accent: kpis.flagged > 0 || duplicates.length > 0 ? 'var(--amber)' : 'var(--text)' },
        ].map((k) => (
          <div key={k.label} className="py-5 px-4 first:pl-0 last:pr-0">
            <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">{k.label}</div>
            <div className="mt-2 font-display text-2xl xl:text-3xl font-semibold font-mono-num tracking-[-0.03em]" style={{ color: k.accent }}>
              {k.value}
            </div>
            <div className="mt-1 text-xs text-[var(--text-muted)]">{k.sub}</div>
          </div>
        ))}
      </div>

      {/* Duplicate Vendors Detection Banner */}
      {duplicates.length > 0 && (
        <section className="border border-[var(--amber)]/40 bg-[var(--amber-soft)]/50 p-5">
          <div className="flex items-start gap-3 mb-3">
            <AlertTriangle className="h-4 w-4 text-[var(--amber)] shrink-0 mt-0.5" />
            <div>
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--amber)]">
                Duplicate Counterparty Alert · {duplicates.length} group(s)
              </div>
              <p className="text-sm text-[var(--text)] mt-0.5">
                Potential fuzzy name or shared GSTIN overlaps detected across your vendor directory.
              </p>
            </div>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 pl-7">
            {duplicates.map((grp, i) => (
              <div key={i} className="border border-[var(--border-strong)] bg-[var(--surface)] px-4 py-3">
                <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--amber)] mb-2">
                  {grp.reason}
                </div>
                <div className="flex flex-wrap gap-2">
                  {grp.vendors.map((v) => (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => openDetail(v.id)}
                      className="text-left px-2.5 py-1.5 border border-[var(--border)] hover:border-[var(--signal)] bg-[var(--bg)] transition-colors cursor-pointer"
                    >
                      <div className="text-xs font-medium text-[var(--text)]">{v.name}</div>
                      <div className="font-mono-num text-[10px] text-[var(--text-muted)]">
                        {v.gstin || 'No GSTIN'} · {v.invoice_count} inv · {formatCompactMoney(v.total_spend)}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Search & Filter Bar */}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--text-muted)]" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search vendors by name, GSTIN, or email…"
            className="w-full bg-[var(--surface)] border border-[var(--border-strong)] pl-9 pr-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--signal)]"
          />
        </div>
        <select
          aria-label="Filter vendor status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase tracking-wider text-[var(--text)]"
        >
          <option value="all">All Statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
          <option value="flagged">Flagged</option>
        </select>
        <select
          aria-label="Filter vendor category"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase tracking-wider text-[var(--text)]"
        >
          <option value="all">All Categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>
      </div>

      {/* Vendors Directory Table */}
      {loading ? (
        <SkeletonRows count={7} />
      ) : vendors.length === 0 ? (
        <EmptyState
          icon={<Building2 className="h-8 w-8" />}
          title="No vendors found"
          description="Synchronize vendors automatically from your uploaded invoices or create a vendor record manually."
          action={
            canManage ? (
              <div className="flex gap-2">
                <Button variant="secondary" size="sm" onClick={handleSync}>
                  <RefreshCw className="h-3.5 w-3.5" /> Sync from Invoices
                </Button>
                <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
                  <Plus className="h-3.5 w-3.5" /> Add Vendor
                </Button>
              </div>
            ) : undefined
          }
        />
      ) : (
        <div className="overflow-x-auto border-y border-[var(--border)]">
          <table className="w-full text-sm border-collapse min-w-[820px]">
            <thead>
              <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                <th className="py-3 pr-4 text-left font-medium">Vendor</th>
                <th className="py-3 px-3 text-left font-medium">Status</th>
                <th className="py-3 px-3 text-right font-medium">Invoices</th>
                <th className="py-3 px-3 text-right font-medium">Total Spend</th>
                <th className="py-3 px-3 text-left font-medium">Performance</th>
                <th className="py-3 px-3 text-left font-medium">Pass Rate</th>
                <th className="py-3 pl-3 text-right font-medium">Last Invoice</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {vendors.map((v) => (
                <tr
                  key={v.id}
                  onClick={() => openDetail(v.id)}
                  className="group hover:bg-[var(--surface-elevated)] transition-colors cursor-pointer"
                >
                  <td className="py-3.5 pr-4">
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-[var(--text)] group-hover:text-[var(--signal)] transition-colors">
                        {v.name}
                      </span>
                      {v.category && (
                        <span className="font-mono-num text-[10px] uppercase tracking-wider px-1.5 py-0.5 border border-[var(--border)] text-[var(--text-muted)]">
                          {v.category}
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 font-mono-num text-[11px] text-[var(--text-muted)]">
                      {v.gstin || 'No GSTIN'} {v.email ? `· ${v.email}` : ''}
                    </div>
                  </td>
                  <td className="py-3.5 px-3">
                    <VendorStatusBadge status={v.status} />
                  </td>
                  <td className="py-3.5 px-3 text-right font-mono-num">
                    <div className="text-[var(--text)]">{v.invoice_count}</div>
                    <div className="text-[10px] text-[var(--text-muted)]">
                      <span className="text-[var(--emerald)]">{v.approved_count}</span>
                      {' / '}
                      <span className="text-[var(--amber)]">{v.needs_review_count}</span>
                      {' / '}
                      <span className="text-[var(--rose)]">{v.rejected_count}</span>
                    </div>
                  </td>
                  <td className="py-3.5 px-3 text-right font-mono-num">
                    <div className="font-medium text-[var(--text)]">{formatMoney(v.total_spend)}</div>
                    <div className="text-[10px] text-[var(--text-muted)]">
                      Avg {formatCompactMoney(v.average_invoice_value)}
                    </div>
                  </td>
                  <td className="py-3.5 px-3">
                    <ScoreBar value={v.performance_score} tone="auto" />
                  </td>
                  <td className="py-3.5 px-3">
                    <ScoreBar value={v.validation_pass_rate} tone="emerald" />
                  </td>
                  <td className="py-3.5 pl-3 text-right font-mono-num text-xs text-[var(--text-secondary)]">
                    {formatDate(v.last_invoice_date)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Create Vendor Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Register Vendor" wide>
        <form onSubmit={handleCreate} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Vendor Name *</label>
              <input required value={createForm.name} onChange={(e) => setCreateForm({ ...createForm, name: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">GSTIN</label>
              <input value={createForm.gstin} onChange={(e) => setCreateForm({ ...createForm, gstin: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Email</label>
              <input type="email" value={createForm.email} onChange={(e) => setCreateForm({ ...createForm, email: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Phone</label>
              <input value={createForm.phone} onChange={(e) => setCreateForm({ ...createForm, phone: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Category</label>
              <input value={createForm.category} onChange={(e) => setCreateForm({ ...createForm, category: e.target.value })} placeholder="e.g., SaaS, Logistics" className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Website</label>
              <input value={createForm.website} onChange={(e) => setCreateForm({ ...createForm, website: e.target.value })} placeholder="https://" className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Payment Terms (days)</label>
              <input type="number" min={0} value={createForm.payment_terms_days} onChange={(e) => setCreateForm({ ...createForm, payment_terms_days: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)]" />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Status</label>
              <select value={createForm.status} onChange={(e) => setCreateForm({ ...createForm, status: e.target.value as VendorProfile['status'] })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]">
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
                <option value="flagged">Flagged</option>
              </select>
            </div>
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Address</label>
            <input value={createForm.address} onChange={(e) => setCreateForm({ ...createForm, address: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]" />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">Notes</label>
            <textarea rows={2} value={createForm.notes} onChange={(e) => setCreateForm({ ...createForm, notes: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm text-[var(--text)]" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" type="button" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button variant="primary" type="submit" disabled={creating}>
              {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Create Vendor
            </Button>
          </div>
        </form>
      </Modal>

      {/* Slide-over Vendor Detail Drawer */}
      <Drawer
        open={selectedId !== null}
        onClose={() => {
          setSelectedId(null);
          setDetail(null);
          setEditing(false);
          setAiSummary(null);
        }}
        title={detail?.vendor.name || 'Vendor Profile'}
        subtitle={detail ? `${detail.vendor.gstin || 'No GSTIN'} · ${detail.vendor.category || 'Uncategorized'} · Net ${detail.vendor.payment_terms_days}d` : 'Loading…'}
        widthClass="max-w-2xl"
      >
        {detailLoading || !detail ? (
          <div className="p-6"><SkeletonRows count={6} /></div>
        ) : (
          <div className="p-6 space-y-8">
            {/* Drawer Metrics Strip */}
            <div className="grid grid-cols-2 sm:grid-cols-4 border-y border-[var(--border)] divide-y sm:divide-y-0 sm:divide-x divide-[var(--border)]">
              <div className="py-4 px-3 first:pl-0">
                <div className="font-mono-num text-[9px] uppercase tracking-[0.16em] text-[var(--text-muted)]">Total Spend</div>
                <div className="mt-1 font-mono-num text-base font-semibold text-[var(--text)]">{formatCompactMoney(detail.vendor.total_spend)}</div>
              </div>
              <div className="py-4 px-3">
                <div className="font-mono-num text-[9px] uppercase tracking-[0.16em] text-[var(--text-muted)]">Total GST</div>
                <div className="mt-1 font-mono-num text-base font-semibold text-[var(--signal)]">{formatCompactMoney(detail.vendor.total_gst)}</div>
              </div>
              <div className="py-4 px-3">
                <div className="font-mono-num text-[9px] uppercase tracking-[0.16em] text-[var(--text-muted)]">Performance</div>
                <div className="mt-1 font-mono-num text-base font-semibold text-[var(--iris)]">
                  {detail.vendor.performance_score !== null ? `${Math.round(detail.vendor.performance_score)}/100` : '—'}
                </div>
              </div>
              <div className="py-4 px-3 last:pr-0">
                <div className="font-mono-num text-[9px] uppercase tracking-[0.16em] text-[var(--text-muted)]">Pass Rate</div>
                <div className="mt-1 font-mono-num text-base font-semibold text-[var(--emerald)]">
                  {detail.vendor.validation_pass_rate.toFixed(0)}%
                </div>
              </div>
            </div>

            {/* 1-Click AI Relationship Summary */}
            <section className="space-y-3">
              <div className="flex items-center justify-between">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--iris)] flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5" /> AI Relationship Summary
                </div>
                <Button variant="signal" size="sm" onClick={handleAiSummary} disabled={aiLoading}>
                  {aiLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  {aiSummary ? 'Regenerate' : 'Generate Summary'}
                </Button>
              </div>
              {aiLoading ? (
                <div className="border-l-2 border-[var(--iris)] pl-4 py-3 text-xs text-[var(--text-secondary)] flex items-center gap-2">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--iris)]" /> Synthesizing vendor relationship history…
                </div>
              ) : aiSummary ? (
                <div className="border-l-2 border-[var(--iris)] bg-[var(--bg)] border-y border-r border-[var(--border)] p-4 nexus-md text-sm text-[var(--text)]">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{aiSummary}</ReactMarkdown>
                </div>
              ) : null}
            </section>

            {/* Contact Info (Editable) */}
            <section className="border-t border-[var(--border)] pt-5">
              <div className="flex items-center justify-between mb-3">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                  Contact & Stewardship Profile
                </div>
                {canManage && !editing && (
                  <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
                    <Edit3 className="h-3.5 w-3.5" /> Edit
                  </Button>
                )}
                {editing && (
                  <Button variant="ghost" size="sm" onClick={() => { setEditing(false); setEditForm(vendorToForm(detail.vendor)); }}>
                    <X className="h-3.5 w-3.5" /> Cancel
                  </Button>
                )}
              </div>

              {editing ? (
                <form onSubmit={handleSaveEdit} className="space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Name</label>
                      <input value={editForm.name} onChange={(e) => setEditForm({ ...editForm, name: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">GSTIN</label>
                      <input value={editForm.gstin} onChange={(e) => setEditForm({ ...editForm, gstin: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm font-mono-num text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Email</label>
                      <input type="email" value={editForm.email} onChange={(e) => setEditForm({ ...editForm, email: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Phone</label>
                      <input value={editForm.phone} onChange={(e) => setEditForm({ ...editForm, phone: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm font-mono-num text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Category</label>
                      <input value={editForm.category} onChange={(e) => setEditForm({ ...editForm, category: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Website</label>
                      <input value={editForm.website} onChange={(e) => setEditForm({ ...editForm, website: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Payment Terms (days)</label>
                      <input type="number" min={0} value={editForm.payment_terms_days} onChange={(e) => setEditForm({ ...editForm, payment_terms_days: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm font-mono-num text-[var(--text)]" />
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Status</label>
                      <select value={editForm.status} onChange={(e) => setEditForm({ ...editForm, status: e.target.value as VendorProfile['status'] })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]">
                        <option value="active">Active</option>
                        <option value="inactive">Inactive</option>
                        <option value="flagged">Flagged</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Address</label>
                    <input value={editForm.address} onChange={(e) => setEditForm({ ...editForm, address: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]" />
                  </div>
                  <div>
                    <label className="block font-mono-num text-[10px] uppercase text-[var(--text-muted)] mb-1">Notes</label>
                    <textarea rows={2} value={editForm.notes} onChange={(e) => setEditForm({ ...editForm, notes: e.target.value })} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-sm text-[var(--text)]" />
                  </div>
                  <div className="flex justify-end">
                    <Button variant="primary" size="sm" type="submit" disabled={savingEdit}>
                      {savingEdit ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                      Save Changes
                    </Button>
                  </div>
                </form>
              ) : (
                <div className="space-y-2.5 text-sm">
                  <div className="flex items-center gap-2">
                    <VendorStatusBadge status={detail.vendor.status} />
                    <span className="font-mono-num text-[11px] text-[var(--text-muted)]">
                      Updated {formatDate(detail.vendor.updated_at)}
                    </span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1 text-[var(--text-secondary)]">
                    <div className="flex items-center gap-2"><Mail className="h-3.5 w-3.5 text-[var(--text-muted)]" /> {detail.vendor.email || '—'}</div>
                    <div className="flex items-center gap-2 font-mono-num"><Phone className="h-3.5 w-3.5 text-[var(--text-muted)]" /> {detail.vendor.phone || '—'}</div>
                    <div className="flex items-center gap-2"><Globe className="h-3.5 w-3.5 text-[var(--text-muted)]" /> {detail.vendor.website || '—'}</div>
                    <div className="flex items-center gap-2"><MapPin className="h-3.5 w-3.5 text-[var(--text-muted)]" /> {detail.vendor.address || '—'}</div>
                  </div>
                  {detail.vendor.notes && (
                    <p className="text-xs text-[var(--text-secondary)] border-l border-[var(--border-strong)] pl-3 pt-1">
                      {detail.vendor.notes}
                    </p>
                  )}
                </div>
              )}
            </section>

            {/* Monthly Spend History Chart */}
            <section className="border-t border-[var(--border)] pt-5">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)] mb-3">
                Spend History
              </div>
              {detail.monthly_history.length === 0 ? (
                <div className="text-xs text-[var(--text-muted)] py-6 text-center border border-dashed border-[var(--border)]">
                  No dated monthly spend records yet.
                </div>
              ) : (
                <div className="h-48">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={detail.monthly_history}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                      <XAxis dataKey="month" tick={{ fill: 'var(--text-muted)', fontSize: 10, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} />
                      <YAxis tickFormatter={(v) => formatCompactMoney(v)} tick={{ fill: 'var(--text-muted)', fontSize: 10, fontFamily: 'JetBrains Mono' }} axisLine={false} tickLine={false} width={58} />
                      <Tooltip
                        contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border-strong)', borderRadius: 0 }}
                        formatter={(v: number) => formatMoney(v)}
                      />
                      <Bar dataKey="total_amount" name="Spend" fill="#38bdf8" barSize={22} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            {/* Associated Invoices */}
            <section className="border-t border-[var(--border)] pt-5">
              <div className="flex items-center justify-between mb-3">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                  Associated Invoices ({detail.invoices.length})
                </div>
              </div>
              {detail.invoices.length === 0 ? (
                <div className="text-xs text-[var(--text-muted)] py-6 text-center border border-dashed border-[var(--border)]">
                  No invoices linked to this vendor yet.
                </div>
              ) : (
                <div className="divide-y divide-[var(--border)] border-y border-[var(--border)]">
                  {detail.invoices.map((inv, idx) => {
                    const invId = Number(inv.id);
                    const invNum = typeof inv.invoice_number === 'string' && inv.invoice_number ? inv.invoice_number : `Invoice #${invId || idx + 1}`;
                    const invDate = typeof inv.invoice_date === 'string' ? inv.invoice_date : null;
                    const invStatus = typeof inv.status === 'string' ? inv.status : 'Processing';
                    const invAmount = Number(inv.total_amount ?? 0);
                    return (
                      <button
                        key={invId || idx}
                        type="button"
                        disabled={!Number.isFinite(invId) || invId <= 0}
                        onClick={() => onSelectInvoice(invId)}
                        className="w-full py-3 flex items-center justify-between gap-3 text-left hover:bg-[var(--surface-elevated)] px-2 transition-colors cursor-pointer disabled:cursor-default"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono-num text-sm font-medium text-[var(--text)] truncate">{invNum}</span>
                            <StatusPill status={invStatus} />
                          </div>
                          <div className="font-mono-num text-[10px] text-[var(--text-muted)] mt-0.5">
                            {formatDate(invDate)}
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="font-mono-num text-sm font-medium text-[var(--text)]">
                            {formatMoney(invAmount)}
                          </span>
                          <ArrowUpRight className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        )}
      </Drawer>
    </div>
  );
}
