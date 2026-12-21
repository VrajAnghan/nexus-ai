import { useEffect, useRef, useState } from 'react';
import {
  Eye,
  FileText,
  FileUp,
  Loader2,
  Pencil,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatBytes, formatDate, roleRank } from '../lib/format';
import type { CollectionRecord, DocumentRecord, UserRole } from '../types';
import { Button, ConfirmDialog, EmptyState, Modal, PageHeader, SkeletonRows, StatusPill } from '../components/ui/Primitives';

export function DocumentsPage({
  userRole,
  onInspectDoc,
  onAnalyzeDoc,
  onToast,
}: {
  userRole: UserRole;
  onInspectDoc: (doc: DocumentRecord) => void;
  onAnalyzeDoc?: (docId: string) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [collections, setCollections] = useState<CollectionRecord[]>([]);
  const [search, setSearch] = useState('');
  const [colFilter, setColFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [uploadColId, setUploadColId] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [editing, setEditing] = useState<DocumentRecord | null>(null);
  const [editName, setEditName] = useState('');
  const [editCol, setEditCol] = useState<string>('');
  const [deleteTarget, setDeleteTarget] = useState<DocumentRecord | null>(null);

  const canManage = roleRank(userRole) >= 2;

  const load = () => {
    setLoading(true);
    Promise.all([
      api.documents({ search, collection_id: colFilter || undefined, status: statusFilter, page_size: 100 }),
      api.collections(),
    ])
      .then(([res, cols]) => {
        setDocs(res.items);
        setTotal(res.total);
        setCollections(cols);
        if (!uploadColId && cols.length > 0) setUploadColId(String(cols[0].id));
      })
      .catch((e) => onToast('error', e instanceof ApiError ? e.message : 'Failed loading documents'))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, [colFilter, statusFilter]);

  const handleUpload = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setUploading(true);
    try {
      const res = await api.uploadDocuments(Array.from(fileList), uploadColId ? Number(uploadColId) : null);
      const dups = res.results.filter((r) => r.duplicate).length;
      const fails = res.results.filter((r) => !r.success);
      if (fails.length > 0) {
        onToast('error', fails[0].message);
      } else {
        onToast('success', `${res.message}${dups ? ` (${dups} duplicate skipped)` : ''}`);
      }
      load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const handleSaveEdit = async () => {
    if (!editing) return;
    try {
      await api.updateDocument(editing.id, {
        filename: editName.trim() || undefined,
        collection_id: editCol ? Number(editCol) : null,
      });
      onToast('success', 'Document updated.');
      setEditing(null);
      load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Update failed');
    }
  };

  const handleReindex = async (doc: DocumentRecord) => {
    try {
      await api.reindexDocument(doc.id);
      onToast('info', `Queued re-index for '${doc.filename}'.`);
      setTimeout(load, 1500);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Re-index failed');
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteDocument(deleteTarget.id);
      onToast('success', `Deleted '${deleteTarget.filename}'.`);
      setDeleteTarget(null);
      load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Delete failed');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Knowledge Intelligence / Library"
        title="Documents"
        description={`${total} document${total === 1 ? '' : 's'} — supports PDF, DOCX, TXT, CSV, and XLSX with SHA-256 deduplication and page-level citation extraction.`}
      />

      {/* Compact Upload Strip */}
      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleUpload(e.dataTransfer.files);
        }}
        className={`flex flex-col sm:flex-row sm:items-center justify-between gap-4 border border-dashed p-5 transition-colors ${
          dragging ? 'border-[var(--signal)] bg-[var(--signal-soft)]' : 'border-[var(--border-strong)] bg-[var(--surface)]'
        }`}
      >
        <div className="flex items-center gap-3">
          {uploading ? <Loader2 className="h-5 w-5 animate-spin text-[var(--signal)]" /> : <FileUp className="h-5 w-5 text-[var(--signal)]" />}
          <div>
            <div className="text-sm font-medium">
              {uploading ? 'Extracting, chunking & embedding…' : 'Drop PDF, DOCX, TXT, CSV, or XLSX files to index'}
            </div>
            <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
              Max 25 MB per file · Large files run asynchronously
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <select
            value={uploadColId}
            onChange={(e) => setUploadColId(e.target.value)}
            className="bg-[var(--bg)] border border-[var(--border-strong)] px-2.5 py-1.5 text-xs"
          >
            {collections.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".pdf,.docx,.txt,.csv,.xlsx"
            onChange={(e) => handleUpload(e.target.files)}
            className="hidden"
          />
          <Button variant="signal" size="sm" onClick={() => inputRef.current?.click()} disabled={uploading}>
            Browse Files
          </Button>
        </div>
      </div>

      {/* Filters */}
      <form
        onSubmit={(e) => { e.preventDefault(); load(); }}
        className="flex flex-wrap items-center gap-3 border-b border-[var(--border)] pb-4"
      >
        <div className="relative flex-1 min-w-[220px]">
          <Search className="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search documents…"
            className="w-full bg-[var(--surface)] border border-[var(--border-strong)] pl-9 pr-3 py-2 text-sm focus:border-[var(--signal)] focus:outline-none"
          />
        </div>
        <select
          value={colFilter}
          onChange={(e) => setColFilter(e.target.value)}
          className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-xs"
        >
          <option value="">All Collections</option>
          {collections.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="bg-[var(--surface)] border border-[var(--border-strong)] px-3 py-2 text-xs"
        >
          <option value="all">All Statuses</option>
          <option value="indexed">Indexed</option>
          <option value="processing">Processing</option>
          <option value="failed">Failed</option>
        </select>
      </form>

      {loading ? (
        <SkeletonRows count={5} />
      ) : docs.length === 0 ? (
        <EmptyState
          icon={<FileText className="h-10 w-10" />}
          title="No documents match"
          description="Upload company policies, reports, CSVs, or workbooks to enable cited RAG answers."
        />
      ) : (
        <div className="overflow-x-auto border-b border-[var(--border)]">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                <th className="py-3 pr-3">Document</th>
                <th className="py-3 pr-3">Type</th>
                <th className="py-3 pr-3">Collection</th>
                <th className="py-3 pr-3">Size</th>
                <th className="py-3 pr-3">Chunks</th>
                <th className="py-3 pr-3">Uploaded</th>
                <th className="py-3 pr-3">Status</th>
                <th className="py-3 pl-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {docs.map((doc) => (
                <tr key={doc.id} className="hover:bg-[var(--surface-elevated)] transition-colors">
                  <td className="py-3 pr-3 font-medium max-w-[260px]">
                    <div className="truncate">{doc.filename}</div>
                    {doc.error_message && (
                      <div className="text-[11px] text-[var(--rose)] truncate">{doc.error_message}</div>
                    )}
                  </td>
                  <td className="py-3 pr-3 font-mono-num text-xs uppercase text-[var(--text-secondary)]">{doc.file_type}</td>
                  <td className="py-3 pr-3 text-xs text-[var(--text-secondary)]">{doc.collection_name || '—'}</td>
                  <td className="py-3 pr-3 font-mono-num text-xs text-[var(--text-muted)]">{formatBytes(doc.file_size)}</td>
                  <td className="py-3 pr-3 font-mono-num text-xs">{doc.chunks_count}</td>
                  <td className="py-3 pr-3 font-mono-num text-xs text-[var(--text-muted)]">{formatDate(doc.uploaded_at)}</td>
                  <td className="py-3 pr-3"><StatusPill status={doc.status} /></td>
                  <td className="py-3 pl-2">
                    <div className="flex items-center justify-end gap-1">
                      <button onClick={() => onInspectDoc(doc)} title="Inspect passages & preview" className="p-1.5 text-[var(--text-secondary)] hover:text-[var(--signal)] cursor-pointer">
                        <Eye className="h-3.5 w-3.5" />
                      </button>
                      {onAnalyzeDoc && (
                        <button onClick={() => onAnalyzeDoc(doc.id)} title="Smart Intelligence, Expiry & Version Diff" className="p-1.5 text-[var(--text-secondary)] hover:text-[var(--iris)] cursor-pointer">
                          <Sparkles className="h-3.5 w-3.5" />
                        </button>
                      )}
                      <button
                        onClick={() => {
                          setEditing(doc);
                          setEditName(doc.filename);
                          setEditCol(doc.collection_id ? String(doc.collection_id) : '');
                        }}
                        title="Rename or move"
                        className="p-1.5 text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      {canManage && (
                        <>
                          <button onClick={() => handleReindex(doc)} title="Re-index document" className="p-1.5 text-[var(--text-secondary)] hover:text-[var(--amber)] cursor-pointer">
                            <RefreshCw className="h-3.5 w-3.5" />
                          </button>
                          <button onClick={() => setDeleteTarget(doc)} title="Delete document" className="p-1.5 text-[var(--text-secondary)] hover:text-[var(--rose)] cursor-pointer">
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={!!editing} onClose={() => setEditing(null)} title="Edit Document Metadata">
        <div className="space-y-4">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Display Name</label>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Collection</label>
            <select
              value={editCol}
              onChange={(e) => setEditCol(e.target.value)}
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            >
              {collections.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" size="sm" onClick={() => setEditing(null)}>Cancel</Button>
            <Button variant="signal" size="sm" onClick={handleSaveEdit}>Save Changes</Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Document"
        message={`Remove '${deleteTarget?.filename}' and purge all of its ChromaDB embeddings?`}
        confirmLabel="Delete Document"
        danger
        onConfirm={handleDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
