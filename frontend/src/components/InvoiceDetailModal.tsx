import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Clock,
  FileText,
  History,
  Plus,
  Save,
  Trash2,
  X,
} from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatDate, formatMoney, roleRank } from '../lib/format';
import type { InvoiceItem, InvoiceRecord, UserRole } from '../types';
import { Button, ConfirmDialog, Drawer, StatusPill } from './ui/Primitives';

export function InvoiceDetailModal({
  invoiceId,
  userRole,
  onClose,
  onChanged,
  onToast,
}: {
  invoiceId: number | null;
  userRole: UserRole;
  onClose: () => void;
  onChanged: () => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [invoice, setInvoice] = useState<InvoiceRecord | null>(null);
  const [form, setForm] = useState<Partial<InvoiceRecord>>({});
  const [items, setItems] = useState<InvoiceItem[]>([]);
  const [activity, setActivity] = useState<Array<{ id: number; user_name: string; action: string; summary: string; created_at: string }>>([]);
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [previewIsImage, setPreviewIsImage] = useState(false);
  const [tab, setTab] = useState<'details' | 'activity'>('details');
  const [saving, setSaving] = useState(false);
  const [rejectReason, setRejectReason] = useState('');
  const [showReject, setShowReject] = useState(false);
  const [showDelete, setShowDelete] = useState(false);

  const canManage = roleRank(userRole) >= 2;
  const canDelete = roleRank(userRole) >= 3;

  useEffect(() => {
    if (!invoiceId) return;
    setTab('details');
    setShowReject(false);
    setRejectReason('');
    let activeBlob: string | null = null;
    api
      .invoice(invoiceId)
      .then((rec) => {
        setInvoice(rec);
        setForm(rec);
        setItems(rec.items || []);
        if (rec.has_file) {
          fetch(api.invoiceFileUrl(rec.id), {
            credentials: 'include',
            headers: localStorage.getItem('nexus_auth_token')
              ? { Authorization: `Bearer ${localStorage.getItem('nexus_auth_token')}` }
              : {},
          })
            .then(async (res) => {
              if (!res.ok) throw new Error('unavailable');
              const blob = await res.blob();
              setPreviewIsImage(blob.type.startsWith('image/'));
              const u = URL.createObjectURL(blob);
              activeBlob = u;
              setBlobUrl(u);
            })
            .catch(() => setBlobUrl(null));
        } else {
          setBlobUrl(null);
          setPreviewIsImage(false);
        }
      })
      .catch((e) => onToast('error', e instanceof ApiError ? e.message : 'Failed loading invoice'));
    api
      .invoiceActivity(invoiceId)
      .then((r) => setActivity(r.items))
      .catch(() => setActivity([]));

    return () => {
      if (activeBlob) URL.revokeObjectURL(activeBlob);
    };
  }, [invoiceId]);

  const setField = (k: keyof InvoiceRecord, v: string | number | null) => {
    setForm((prev) => ({ ...prev, [k]: v }));
  };

  const handleSave = async () => {
    if (!invoice) return;
    setSaving(true);
    try {
      const updated = await api.updateInvoice(invoice.id, {
        vendor_name: form.vendor_name ?? null,
        invoice_number: form.invoice_number ?? null,
        invoice_date: form.invoice_date ?? null,
        due_date: form.due_date ?? null,
        gstin: form.gstin ?? null,
        category: form.category ?? null,
        billing_address: form.billing_address ?? null,
        subtotal: form.subtotal !== undefined && form.subtotal !== null ? Number(form.subtotal) : null,
        gst_amount: form.gst_amount !== undefined && form.gst_amount !== null ? Number(form.gst_amount) : null,
        cgst_amount: form.cgst_amount !== undefined && form.cgst_amount !== null ? Number(form.cgst_amount) : null,
        sgst_amount: form.sgst_amount !== undefined && form.sgst_amount !== null ? Number(form.sgst_amount) : null,
        igst_amount: form.igst_amount !== undefined && form.igst_amount !== null ? Number(form.igst_amount) : null,
        discount_amount: form.discount_amount !== undefined && form.discount_amount !== null ? Number(form.discount_amount) : null,
        total_amount: form.total_amount !== undefined && form.total_amount !== null ? Number(form.total_amount) : null,
        items: items.map((it) => ({
          item_name: it.item_name,
          quantity: it.quantity !== null && it.quantity !== undefined ? Number(it.quantity) : null,
          unit_price: it.unit_price !== null && it.unit_price !== undefined ? Number(it.unit_price) : null,
          item_amount: it.item_amount !== null && it.item_amount !== undefined ? Number(it.item_amount) : null,
        })),
      });
      setInvoice(updated);
      setForm(updated);
      setItems(updated.items);
      onToast('success', `Saved & re-validated → ${updated.status}`);
      onChanged();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  const handleDecision = async (action: 'approve' | 'reject') => {
    if (!invoice) return;
    try {
      const updated = await api.decideInvoice(invoice.id, action, action === 'reject' ? rejectReason : undefined);
      setInvoice(updated);
      setShowReject(false);
      onToast('success', `Invoice #${updated.id} ${action === 'approve' ? 'approved' : 'rejected'}.`);
      onChanged();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Action failed');
    }
  };

  const handleDelete = async () => {
    if (!invoice) return;
    try {
      await api.deleteInvoice(invoice.id);
      onToast('success', `Invoice #${invoice.id} deleted.`);
      setShowDelete(false);
      onChanged();
      onClose();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Delete failed');
    }
  };

  return (
    <>
      <Drawer
        open={!!invoiceId}
        onClose={onClose}
        title={invoice ? `Invoice #${invoice.id} · ${invoice.invoice_number || 'Untitled'}` : 'Loading invoice...'}
        subtitle={invoice ? `${invoice.vendor_name || 'Unknown Vendor'} · ${formatMoney(invoice.total_amount, invoice.currency)}` : undefined}
        widthClass="max-w-6xl"
      >
        {invoice && (
          <div className="grid grid-cols-1 lg:grid-cols-2 min-h-[calc(100vh-80px)]">
            {/* Left: Original Document Preview */}
            <div className="border-b lg:border-b-0 lg:border-r border-[var(--border)] bg-[var(--bg-subtle)] flex flex-col min-h-[380px]">
              <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3 font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                <span className="flex items-center gap-1.5">
                  <FileText className="h-3.5 w-3.5" /> Source Invoice Document
                </span>
                <StatusPill status={invoice.status} />
              </div>
              <div className="flex-1 p-3">
                {blobUrl ? (
                  previewIsImage ? (
                    <img src={blobUrl} alt="Invoice scan" className="w-full h-auto max-h-[75vh] object-contain mx-auto border border-[var(--border)] bg-white" />
                  ) : (
                    <iframe src={blobUrl} title="Invoice Preview" className="w-full h-full min-h-[520px] bg-white border border-[var(--border)]" />
                  )
                ) : (
                  <div className="h-full min-h-[300px] flex items-center justify-center border border-dashed border-[var(--border-strong)] text-xs text-[var(--text-muted)]">
                    No original preview file available for this invoice.
                  </div>
                )}
              </div>
            </div>

            {/* Right: Editable Structured Fields + Validation Engine */}
            <div className="flex flex-col">
              <div className="flex items-center justify-between border-b border-[var(--border)] px-6">
                <div className="flex gap-4">
                  <button
                    onClick={() => setTab('details')}
                    className={`py-3 text-xs font-mono-num uppercase tracking-wider border-b-2 cursor-pointer ${
                      tab === 'details' ? 'border-[var(--signal)] text-[var(--signal)]' : 'border-transparent text-[var(--text-muted)]'
                    }`}
                  >
                    Fields & Validation
                  </button>
                  <button
                    onClick={() => setTab('activity')}
                    className={`flex items-center gap-1.5 py-3 text-xs font-mono-num uppercase tracking-wider border-b-2 cursor-pointer ${
                      tab === 'activity' ? 'border-[var(--signal)] text-[var(--signal)]' : 'border-transparent text-[var(--text-muted)]'
                    }`}
                  >
                    <History className="h-3.5 w-3.5" /> History ({activity.length})
                  </button>
                </div>
              </div>

              {tab === 'details' ? (
                <div className="p-6 space-y-6 flex-1 overflow-y-auto">
                  {invoice.validation_errors.length > 0 && (
                    <div className="border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-4">
                      <div className="flex items-center gap-2 font-mono-num text-[11px] uppercase tracking-wider text-[var(--amber)] mb-2">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        Python Validation Issues ({invoice.validation_errors.length})
                      </div>
                      <ul className="space-y-1 text-xs text-[var(--text)] list-disc pl-4">
                        {invoice.validation_errors.map((e, i) => (
                          <li key={i}>{e}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {invoice.rejection_reason && (
                    <div className="border border-[var(--rose)]/40 bg-[var(--rose-soft)] p-3.5 text-xs text-[var(--rose)]">
                      <strong>Rejection Reason:</strong> {invoice.rejection_reason}
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    {(
                      [
                        ['vendor_name', 'Vendor Name', 'text'],
                        ['invoice_number', 'Invoice Number', 'text'],
                        ['invoice_date', 'Invoice Date (YYYY-MM-DD)', 'text'],
                        ['due_date', 'Due Date (YYYY-MM-DD)', 'text'],
                        ['gstin', 'GSTIN (15-char)', 'text'],
                        ['category', 'Category', 'text'],
                        ['subtotal', 'Subtotal', 'number'],
                        ['gst_amount', 'Total GST', 'number'],
                        ['cgst_amount', 'CGST', 'number'],
                        ['sgst_amount', 'SGST', 'number'],
                        ['igst_amount', 'IGST', 'number'],
                        ['total_amount', 'Grand Total', 'number'],
                      ] as const
                    ).map(([key, label, type]) => (
                      <div key={key}>
                        <label className="block font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)] mb-1">
                          {label}
                        </label>
                        <input
                          type={type}
                          step="any"
                          value={(form[key] as string | number | null) ?? ''}
                          onChange={(e) => setField(key, e.target.value === '' ? null : type === 'number' ? Number(e.target.value) : e.target.value)}
                          className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num text-[var(--text)] focus:border-[var(--signal)] focus:outline-none"
                        />
                      </div>
                    ))}
                  </div>

                  {/* Line Items */}
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <span className="font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                        Line Items ({items.length})
                      </span>
                      <button
                        type="button"
                        onClick={() => setItems((p) => [...p, { item_name: '', quantity: 1, unit_price: 0, item_amount: 0 }])}
                        className="flex items-center gap-1 text-xs text-[var(--signal)] hover:underline cursor-pointer"
                      >
                        <Plus className="h-3.5 w-3.5" /> Add Item
                      </button>
                    </div>
                    <div className="border border-[var(--border)] divide-y divide-[var(--border)]">
                      {items.map((it, idx) => (
                        <div key={idx} className="grid grid-cols-12 gap-2 p-2 items-center">
                          <input
                            placeholder="Description"
                            value={it.item_name ?? ''}
                            onChange={(e) => setItems((p) => p.map((x, i) => (i === idx ? { ...x, item_name: e.target.value } : x)))}
                            className="col-span-5 bg-transparent border border-[var(--border)] px-2 py-1.5 text-xs focus:border-[var(--signal)] focus:outline-none"
                          />
                          <input
                            type="number"
                            placeholder="Qty"
                            value={it.quantity ?? ''}
                            onChange={(e) => setItems((p) => p.map((x, i) => (i === idx ? { ...x, quantity: Number(e.target.value) } : x)))}
                            className="col-span-2 bg-transparent border border-[var(--border)] px-2 py-1.5 text-xs font-mono-num focus:border-[var(--signal)] focus:outline-none"
                          />
                          <input
                            type="number"
                            placeholder="Unit"
                            value={it.unit_price ?? ''}
                            onChange={(e) => setItems((p) => p.map((x, i) => (i === idx ? { ...x, unit_price: Number(e.target.value) } : x)))}
                            className="col-span-2 bg-transparent border border-[var(--border)] px-2 py-1.5 text-xs font-mono-num focus:border-[var(--signal)] focus:outline-none"
                          />
                          <input
                            type="number"
                            placeholder="Amt"
                            value={it.item_amount ?? ''}
                            onChange={(e) => setItems((p) => p.map((x, i) => (i === idx ? { ...x, item_amount: Number(e.target.value) } : x)))}
                            className="col-span-2 bg-transparent border border-[var(--border)] px-2 py-1.5 text-xs font-mono-num focus:border-[var(--signal)] focus:outline-none"
                          />
                          <button
                            onClick={() => setItems((p) => p.filter((_, i) => i !== idx))}
                            className="col-span-1 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer flex justify-center"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>

                  {showReject && (
                    <div className="border border-[var(--rose)]/40 bg-[var(--rose-soft)] p-4 space-y-2">
                      <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--rose)]">
                        Rejection Reason
                      </label>
                      <input
                        value={rejectReason}
                        onChange={(e) => setRejectReason(e.target.value)}
                        placeholder="e.g. Duplicate vendor bill or invalid GSTIN"
                        className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-xs text-[var(--text)] focus:outline-none"
                      />
                      <div className="flex gap-2 justify-end">
                        <Button size="sm" variant="ghost" onClick={() => setShowReject(false)}>Cancel</Button>
                        <Button size="sm" variant="danger" onClick={() => handleDecision('reject')}>Confirm Reject</Button>
                      </div>
                    </div>
                  )}

                  {/* Footer Actions */}
                  <div className="flex flex-wrap items-center gap-2 border-t border-[var(--border)] pt-5">
                    <Button variant="primary" size="sm" onClick={handleSave} disabled={saving}>
                      <Save className="h-3.5 w-3.5" /> {saving ? 'Validating...' : 'Save & Re-Validate'}
                    </Button>
                    {canManage && invoice.status !== 'Approved' && (
                      <Button variant="signal" size="sm" onClick={() => handleDecision('approve')} disabled={invoice.validation_errors.length > 0}>
                        <Check className="h-3.5 w-3.5" /> Approve
                      </Button>
                    )}
                    {canManage && invoice.status !== 'Rejected' && (
                      <Button variant="danger" size="sm" onClick={() => setShowReject(true)}>
                        Reject
                      </Button>
                    )}
                    {canDelete && (
                      <Button variant="ghost" size="sm" onClick={() => setShowDelete(true)} className="ml-auto text-[var(--rose)]">
                        <Trash2 className="h-3.5 w-3.5" /> Delete
                      </Button>
                    )}
                  </div>
                </div>
              ) : (
                <div className="p-6 space-y-4">
                  {activity.length === 0 ? (
                    <p className="text-sm text-[var(--text-muted)]">No audit events recorded for this invoice yet.</p>
                  ) : (
                    activity.map((ev) => (
                      <div key={ev.id} className="border-b border-[var(--border)] pb-3">
                        <div className="text-sm text-[var(--text)]">{ev.summary}</div>
                        <div className="mt-1 flex items-center gap-2 font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                          <Clock className="h-3 w-3" /> {formatDate(ev.created_at)} · {ev.user_name || 'System'}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </Drawer>

      <ConfirmDialog
        open={showDelete}
        title="Delete Invoice Permanently"
        message={`Delete Invoice #${invoice?.id} (${invoice?.invoice_number || 'N/A'}) and its stored file? This cannot be undone.`}
        confirmLabel="Delete Invoice"
        danger
        onConfirm={handleDelete}
        onCancel={() => setShowDelete(false)}
      />
    </>
  );
}
