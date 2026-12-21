import { useState } from 'react';
import { Download, FileSpreadsheet, Loader2 } from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { Button, PageHeader } from '../components/ui/Primitives';

const REPORTS = [
  {
    id: 'all',
    code: 'RPT-01',
    title: 'All Invoices Master Workbook',
    desc: 'Complete Invoices + Line Items sheets with GST components, validation statuses, and error details.',
  },
  {
    id: 'approved',
    code: 'RPT-02',
    title: 'Approved Invoices Ledger',
    desc: 'Audit-ready subset containing only validated Approved invoices ready for AP settlement.',
  },
  {
    id: 'vendor',
    code: 'RPT-03',
    title: 'Vendor-Wise Spend Summary',
    desc: 'Aggregated vendor ranking showing invoice counts, taxable subtotal, GST, and total spend.',
  },
  {
    id: 'monthly',
    code: 'RPT-04',
    title: 'Monthly Financial Summary',
    desc: 'Chronological month-by-month breakdown of spend, subtotal, and GST liabilities.',
  },
  {
    id: 'gst',
    code: 'RPT-05',
    title: 'GST Compliance Report',
    desc: 'Tax-filing oriented worksheet detailing GSTIN, GST rate, taxable value, CGST, SGST, and IGST.',
  },
];

export function ExportCenterPage({
  onToast,
}: {
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (id: string) => {
    setBusy(id);
    try {
      await api.downloadExcel(id);
      onToast('success', `Downloaded ${id} Excel workbook.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Export failed');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Invoice Intelligence / Reports"
        title="Export Center"
        description="Generate styled Excel (.xlsx) financial workbooks live from SQLite using Pandas and OpenPyXL."
      />

      <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
        {REPORTS.map((r) => (
          <div key={r.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 py-6">
            <div className="flex items-start gap-4 min-w-0">
              <div className="h-10 w-10 border border-[var(--border-strong)] flex items-center justify-center shrink-0 text-[var(--emerald)]">
                <FileSpreadsheet className="h-4 w-4" />
              </div>
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-[0.2em] text-[var(--text-muted)]">
                  {r.code}
                </div>
                <h3 className="font-display text-lg font-medium mt-0.5">{r.title}</h3>
                <p className="text-sm text-[var(--text-secondary)] mt-1 max-w-2xl">{r.desc}</p>
              </div>
            </div>
            <Button variant="secondary" size="sm" onClick={() => run(r.id)} disabled={busy !== null} className="shrink-0">
              {busy === r.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
              Download .xlsx
            </Button>
          </div>
        ))}
      </div>
    </div>
  );
}
