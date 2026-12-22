import { useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileUp, Loader2, X } from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatBytes } from '../lib/format';
import type { BatchUploadResultItem } from '../types';
import { Button, PageHeader, StatusPill } from '../components/ui/Primitives';

export function InvoiceUploadPage({
  onSelectInvoice,
  onUploaded,
  onToast,
}: {
  onSelectInvoice: (id: number) => void;
  onUploaded: () => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [batchStatus, setBatchStatus] = useState('');
  const [results, setResults] = useState<BatchUploadResultItem[]>([]);

  const addFiles = (incoming: FileList | null) => {
    if (!incoming) return;
    const valid: File[] = [];
    Array.from(incoming).forEach((f) => {
      const ext = f.name.toLowerCase().split('.').pop() || '';
      if (['pdf', 'jpg', 'jpeg', 'png'].includes(ext)) valid.push(f);
      else onToast('error', `Unsupported format: ${f.name}`);
    });
    setFiles((prev) => [...prev, ...valid]);
  };

  const runUpload = async () => {
    if (files.length === 0) return;
    const CHUNK_SIZE = 5;
    const chunks: File[][] = [];
    for (let i = 0; i < files.length; i += CHUNK_SIZE) {
      chunks.push(files.slice(i, i + CHUNK_SIZE));
    }

    setUploading(true);
    setProgress(0);
    setResults([]);

    let totalSucceeded = 0;
    let totalFailed = 0;
    let totalApproved = 0;
    let totalNeedsReview = 0;
    const allResults: BatchUploadResultItem[] = [];
    const failedFiles: File[] = [];

    const waitWithCountdown = async (seconds: number, label: string) => {
      for (let s = seconds; s > 0; s--) {
        setBatchStatus(`${label} (${s}s)`);
        await new Promise((r) => setTimeout(r, 1000));
      }
    };

    try {
      for (let idx = 0; idx < chunks.length; idx++) {
        let pendingChunk = chunks[idx];
        let attempt = 0;
        const maxChunkRetries = 2;

        while (pendingChunk.length > 0 && attempt <= maxChunkRetries) {
          attempt++;
          setBatchStatus(
            chunks.length > 1
              ? `Batch ${idx + 1}/${chunks.length}${attempt > 1 ? ` (retry ${attempt - 1})` : ''}`
              : '',
          );

          try {
            const res = await api.uploadInvoicesBatch(pendingChunk, (chunkPct) => {
              const overall = Math.round(((idx + chunkPct / 100) / chunks.length) * 100);
              setProgress(overall);
            });

            const rateLimitedNames = new Set<string>();
            for (const item of res.results) {
              const errLower = (item.error || '').toLowerCase();
              const isRateLimit =
                !item.success &&
                (errLower.includes('rate limit') ||
                  errLower.includes('quota') ||
                  errLower.includes('429'));
              if (isRateLimit && attempt <= maxChunkRetries) {
                rateLimitedNames.add(item.filename);
              } else {
                allResults.push(item);
                if (item.success) {
                  totalSucceeded++;
                  if (item.status === 'Approved') totalApproved++;
                  else totalNeedsReview++;
                } else {
                  totalFailed++;
                  const orig = pendingChunk.find((f) => f.name === item.filename);
                  if (orig) failedFiles.push(orig);
                }
              }
            }

            setResults([...allResults]);

            if (rateLimitedNames.size > 0) {
              pendingChunk = pendingChunk.filter((f) => rateLimitedNames.has(f.name));
              await waitWithCountdown(25, 'Gemini quota cooldown');
            } else {
              pendingChunk = [];
            }
          } catch (err) {
            const msg = err instanceof ApiError ? err.message.toLowerCase() : '';
            const isRetryableHttp =
              err instanceof ApiError && [429, 502, 503, 504].includes(err.status);
            if ((isRetryableHttp || msg.includes('rate') || msg.includes('quota')) && attempt <= maxChunkRetries) {
              await waitWithCountdown(25, 'Rate-limit cooldown');
            } else {
              for (const f of pendingChunk) {
                allResults.push({
                  filename: f.name,
                  success: false,
                  saved: false,
                  is_duplicate: false,
                  validation_errors: [],
                  warnings: [],
                  error: err instanceof ApiError ? err.message : 'Batch upload failed',
                });
                failedFiles.push(f);
                totalFailed++;
              }
              setResults([...allResults]);
              pendingChunk = [];
            }
          }
        }

        // Stay under Gemini's 10 RPM free-tier limit when uploading > 10 files
        if (idx < chunks.length - 1) {
          const pauseSeconds = chunks.length > 2 ? 15 : 2;
          await waitWithCountdown(pauseSeconds, 'Pacing next batch');
        }
      }

      if (totalSucceeded > 0) {
        setFiles(failedFiles);
        onToast(
          totalFailed > 0 ? 'info' : 'success',
          `Processed ${totalSucceeded}/${files.length} invoice(s) — ${totalApproved} approved, ${totalNeedsReview} need review.`,
        );
        onUploaded();
      } else {
        const firstErr = allResults.find((r) => r.error)?.error;
        onToast('error', firstErr || 'No invoices were saved. Check extraction results below.');
      }
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Batch upload failed');
    } finally {
      setUploading(false);
      setBatchStatus('');
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Invoice Intelligence / Ingestion"
        title="Upload Invoices"
        description="Batch-upload PDF, JPG, JPEG, or PNG invoices. Gemini extracts structured fields while our deterministic Python engine validates GSTIN checksums, line-item math, dates, and duplicates."
      />

      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          addFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`border-2 border-dashed p-12 text-center cursor-pointer transition-all ${
          dragging
            ? 'border-[var(--signal)] bg-[var(--signal-soft)]'
            : 'border-[var(--border-strong)] hover:border-[var(--signal)] bg-[var(--surface)]'
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".pdf,.jpg,.jpeg,.png"
          onChange={(e) => addFiles(e.target.files)}
          className="hidden"
        />
        <FileUp className="h-9 w-9 mx-auto text-[var(--signal)] mb-4" />
        <div className="font-display text-xl font-medium">Drop invoices here, or click to browse</div>
        <p className="mt-1.5 font-mono-num text-xs uppercase tracking-wider text-[var(--text-muted)]">
          PDF · JPG · JPEG · PNG — Up to 15 MB per file
        </p>
      </div>

      {files.length > 0 && (
        <div className="space-y-4">
          {files.length > 10 && (
            <div className="flex items-start gap-2.5 rounded-lg border border-[var(--amber)]/30 bg-[var(--amber-soft)] px-4 py-3 text-xs text-[var(--amber)]">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>
                You have queued <strong>{files.length} files</strong>. To stay within AI extraction rate limits, files are processed in batches of 5 with brief cooldown pauses (~15s between batches). Please keep this tab open until all batches finish.
              </span>
            </div>
          )}
          <div className="flex items-center justify-between">
            <span className="font-mono-num text-xs uppercase tracking-wider text-[var(--text-muted)]">
              Staged Queue ({files.length})
            </span>
            <Button variant="signal" onClick={runUpload} disabled={uploading}>
              {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileUp className="h-4 w-4" />}
              {uploading
                ? `${batchStatus ? `${batchStatus} · ` : ''}Extracting (${progress}%)…`
                : `Extract & Validate ${files.length} File(s)`}
            </Button>
          </div>
          {uploading && (
            <div className="h-1 w-full bg-[var(--border)] overflow-hidden">
              <div className="h-full bg-[var(--signal)] transition-all" style={{ width: `${Math.max(8, progress)}%` }} />
            </div>
          )}
          <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
            {files.map((f, idx) => (
              <div key={`${f.name}_${idx}`} className="flex items-center justify-between py-2.5 text-sm">
                <span className="truncate font-medium">{f.name}</span>
                <div className="flex items-center gap-3 shrink-0 font-mono-num text-xs text-[var(--text-muted)]">
                  <span>{formatBytes(f.size)}</span>
                  <button
                    onClick={() => setFiles((p) => p.filter((_, i) => i !== idx))}
                    className="hover:text-[var(--rose)] cursor-pointer"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {results.length > 0 && (
        <div className="space-y-3 border-t border-[var(--border)] pt-6">
          <div className="font-mono-num text-[11px] uppercase tracking-[0.2em] text-[var(--text-muted)]">
            Extraction Results
          </div>
          <div className="divide-y divide-[var(--border)] border-y border-[var(--border)]">
            {results.map((r, i) => (
              <div key={i} className="py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    {r.success ? (
                      <CheckCircle2 className="h-4 w-4 text-[var(--emerald)] shrink-0" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-[var(--rose)] shrink-0" />
                    )}
                    <span className="font-medium text-sm truncate">{r.filename}</span>
                    {r.status && <StatusPill status={r.status} />}
                    {r.is_duplicate && (
                      <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--amber)] border border-[var(--amber)]/30 px-2 py-0.5">
                        Duplicate
                      </span>
                    )}
                  </div>
                  {r.error && <p className="mt-1 text-xs text-[var(--rose)]">{r.error}</p>}
                  {r.validation_errors.length > 0 && (
                    <p className="mt-1 text-xs text-[var(--amber)]">{r.validation_errors.join(' · ')}</p>
                  )}
                </div>
                {r.invoice_id && (
                  <Button size="sm" variant="secondary" onClick={() => onSelectInvoice(r.invoice_id!)}>
                    Inspect #{r.invoice_id}
                  </Button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
