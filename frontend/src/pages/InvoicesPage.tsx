import { useEffect, useState } from 'react';
import {
  ArrowUpDown,
  Check,
  Download,
  FileSpreadsheet,
  Search,
  Trash2,
  Upload,
} from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatMoney, roleRank } from '../lib/format';
import type { InvoiceRecord, NavRoute, UserRole } from '../types';
import { Button, ConfirmDialog, EmptyState, PageHeader, SkeletonRows, StatusPill } from '../components/ui/Primitives';

export function InvoicesPage({
  defaultStatus = 'all',
  title = 'All Invoices',
  eyebrow = 'Invoice Intelligence / Ledger',
  userRole,
  refreshKey,
  onSelectInvoice,
  onNavigate,
  onToast,
}: {
  defaultStatus?: string;
  title?: string;
  eyebrow?: string;
  userRole: UserRole;
  refreshKey: number;
  onSelectInvoice: (id: number) => void;
  onNavigate: (r: NavRoute) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [rows, setRows] = useState<InvoiceRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState(defaultStatus);
  const [vendor, setVendor] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [sortBy, setSortBy] = useState('id');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');
  const [vendors, setVendors] = useState<string[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [confirmBulkDelete, setConfirmBulkDelete] = useState(false);

  const canManage = roleRank(userRole) >= 2;
  const canDelete = roleRank(userRole) >= 3;

  useEffect(() => {
    setStatus(defaultStatus);
    setPage(1);
  }, [defaultStatus]);

  useEffect(() => {
    api.invoiceFacets().then((f) => setVendors(f.vendors)).catch(() => {});
  }, [refreshKey]);

  const load = () => {
    setLoading(true);
    api
      .invoices({
        search,
        status,
        vendor,
        start_date: startDate,
        end_date: endDate,
        sort_by: sortBy,
        sort_order: sortOrder,
        page,
        page_size: 18,
      })
      .then((res) => {
        setRows(res.items);
        setTotal(res.total);
        setTotalPages(res.total_pages);
        setSelected([]);
      })
      .catch((e) => onToast('error', e instanceof ApiError ? e.message : 'Failed loading invoices'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, [status, vendor, startDate, endDate, sortBy, sortOrder, page, refreshKey]);

  const toggleSort = (col: string) => {
    if (sortBy === col) setSortOrder((o) => (o === 'asc' ? 'desc' : 'asc'));
    else {
      setSortBy(col);
      setSortOrder('desc');
    }
  };

  const toggleAll = () => {
    if (selected.length === rows.length) setSelected([]);
    else setSelected(rows.map((r) => r.id));
  };

  const handleBulk = async (action: 'approve' | 'reject' | 'delete') => {
    try {
      const res = await api.bulkInvoiceAction(selected, action);
      onToast(
        res.succeeded.length > 0 ? 'success' : 'error',
        `${action} completed: ${res.succeeded.length} succeeded, ${res.failed.length} skipped.`,
      );
      setConfirmBulkDelete(false);
      load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Bulk action failed');
    }
  };

  const exportFiltered = async () => {
    try {
      await api.downloadExcel('filtered', { search, status, vendor, start_date: startDate, end_date: endDate });
      onToast('success', 'Excel report downloaded.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Export failed');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={eyebrow}
        title={title}
        description={`${total} matching invoice record${total === 1 ? '' : 's'} — click any row to inspect the original document, edit extracted fields, and re-run Python validation.`}
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={exportFiltered}>
              <Download className="h-3.5 w-3.5" /> Export Filtered
            </Button>
            <Button variant="signal" size="sm" onClick={() => onNavigate('invoice-upload')}>
              <Upload className="h-3.5 w-3.5" /> Upload
            </Button>
          </>
        }
      />

      {/* Filter Bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          load();
        }}
        className="grid grid-cols-1 md:grid-cols-12 gap-3 pb-4 border-b border-[var(--border)]"
      >
        <div className="md:col-span-4 relative">
          <Search className="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search vendor, invoice #, GSTIN…"
            className="w-full bg-[var(--surface)] border border-[var(--border-strong)] pl-9 pr-3 py-2 text-sm focus:border-[var(--signal)] focus:outline-none"
          />
        </div>
        <select
          value={status}
          onChange={(e) => { setStatus(e.target.value); setPage(1); }}
          className="md:col-span-2 bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm focus:border-[var(--signal)] focus:outline-none"
        >
          <option value="all">All Statuses</option>
          <option value="Approved">Approved</option>
          <option value="Needs Review">Needs Review</option>
          <option value="Rejected">Rejected</option>
        </select>
        <select
          value={vendor}
          onChange={(e) => { setVendor(e.target.value); setPage(1); }}
          className="md:col-span-2 bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-sm focus:border-[var(--signal)] focus:outline-none"
        >
          <option value="">All Vendors</option>
          {vendors.map((v) => (
            <option key={v} value={v}>{v}</option>
          ))}
        </select>
        <input
          type="date"
          value={startDate}
          onChange={(e) => { setStartDate(e.target.value); setPage(1); }}
          className="md:col-span-2 bg-[var(--surface)] border border-[var(--border-strong)] px-2.5 py-2 text-xs font-mono-num focus:border-[var(--signal)] focus:outline-none"
          aria-label="Start date"
        />
        <input
          type="date"
          value={endDate}
          onChange={(e) => { setEndDate(e.target.value); setPage(1); }}
          className="md:col-span-2 bg-[var(--surface)] border border-[var(--border-strong)] px-2.5 py-2 text-xs font-mono-num focus:border-[var(--signal)] focus:outline-none"
          aria-label="End date"
        />
      </form>

      {/* Bulk Toolbar */}
      {selected.length > 0 && canManage && (
        <div className="flex flex-wrap items-center justify-between gap-3 border border-[var(--signal)] bg-[var(--signal-soft)] px-4 py-2.5 text-xs">
          <span className="font-mono-num">{selected.length} invoice(s) selected</span>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="signal" onClick={() => handleBulk('approve')}>
              <Check className="h-3.5 w-3.5" /> Bulk Approve
            </Button>
            <Button size="sm" variant="danger" onClick={() => handleBulk('reject')}>
              Bulk Reject
            </Button>
            {canDelete && (
              <Button size="sm" variant="danger" onClick={() => setConfirmBulkDelete(true)}>
                <Trash2 className="h-3.5 w-3.5" /> Delete
              </Button>
            )}
          </div>
        </div>
      )}

      {/* Data Table */}
      {loading ? (
        <SkeletonRows count={7} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<FileSpreadsheet className="h-10 w-10" />}
          title="No invoices found"
          description="Try broadening your filters or upload new PDF/image invoices to extract and validate them with Gemini."
          action={<Button variant="signal" size="sm" onClick={() => onNavigate('invoice-upload')}>Upload Invoices</Button>}
        />
      ) : (
        <div className="overflow-x-auto border-b border-[var(--border)]">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                {canManage && (
                  <th className="py-3 pr-2 w-8">
                    <input type="checkbox" checked={selected.length === rows.length && rows.length > 0} onChange={toggleAll} />
                  </th>
                )}
                <th className="py-3 pr-3 cursor-pointer" onClick={() => toggleSort('id')}>
                  <span className="inline-flex items-center gap-1">ID <ArrowUpDown className="h-3 w-3" /></span>
                </th>
                <th className="py-3 pr-3 cursor-pointer" onClick={() => toggleSort('vendor_name')}>Vendor</th>
                <th className="py-3 pr-3">Invoice #</th>
                <th className="py-3 pr-3 cursor-pointer" onClick={() => toggleSort('invoice_date')}>
                  <span className="inline-flex items-center gap-1">Date <ArrowUpDown className="h-3 w-3" /></span>
                </th>
                <th className="py-3 pr-3">GSTIN</th>
                <th className="py-3 pr-3 text-right">GST</th>
                <th className="py-3 pr-3 text-right cursor-pointer" onClick={() => toggleSort('total_amount')}>
                  <span className="inline-flex items-center gap-1 justify-end">Total <ArrowUpDown className="h-3 w-3" /></span>
                </th>
                <th className="py-3 pl-2 cursor-pointer" onClick={() => toggleSort('status')}>Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {rows.map((inv) => (
                <tr
                  key={inv.id}
                  onClick={() => onSelectInvoice(inv.id)}
                  className="hover:bg-[var(--surface-elevated)] transition-colors cursor-pointer"
                >
                  {canManage && (
                    <td className="py-3 pr-2" onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={selected.includes(inv.id)}
                        onChange={() =>
                          setSelected((prev) => (prev.includes(inv.id) ? prev.filter((x) => x !== inv.id) : [...prev, inv.id]))
                        }
                      />
                    </td>
                  )}
                  <td className="py-3 pr-3 font-mono-num text-xs text-[var(--text-muted)]">#{inv.id}</td>
                  <td className="py-3 pr-3 font-medium max-w-[220px] truncate">{inv.vendor_name || '—'}</td>
                  <td className="py-3 pr-3 font-mono-num text-xs">{inv.invoice_number || '—'}</td>
                  <td className="py-3 pr-3 font-mono-num text-xs text-[var(--text-secondary)]">{inv.invoice_date || '—'}</td>
                  <td className="py-3 pr-3 font-mono-num text-[11px] text-[var(--text-muted)]">{inv.gstin || '—'}</td>
                  <td className="py-3 pr-3 text-right font-mono-num text-xs text-[var(--text-secondary)]">
                    {formatMoney(inv.gst_amount, inv.currency)}
                  </td>
                  <td className="py-3 pr-3 text-right font-mono-num font-medium">
                    {formatMoney(inv.total_amount, inv.currency)}
                  </td>
                  <td className="py-3 pl-2">
                    <div className="flex items-center gap-2">
                      <StatusPill status={inv.status} />
                      {inv.validation_errors.length > 0 && (
                        <span className="font-mono-num text-[10px] text-[var(--amber)]">{inv.validation_errors.length} err</span>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between text-xs font-mono-num text-[var(--text-muted)]">
          <span>Page {page} of {totalPages} · {total} records</span>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
            <Button size="sm" variant="secondary" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</Button>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmBulkDelete}
        title="Delete Selected Invoices"
        message={`Permanently delete ${selected.length} invoice(s)? This cannot be undone.`}
        confirmLabel="Delete All Selected"
        danger
        onConfirm={() => handleBulk('delete')}
        onCancel={() => setConfirmBulkDelete(false)}
      />
    </div>
  );
}
