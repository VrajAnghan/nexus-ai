import { useEffect, useState } from 'react';
import { ArrowUpRight, FileText, FolderKanban, MessageSquare, Sparkles } from 'lucide-react';
import { api } from '../lib/api';
import { formatBytes, formatRelativeTime } from '../lib/format';
import type { CollectionRecord, DocumentJobRecord, DocumentRecord, NavRoute, OverviewData } from '../types';
import { Button, PageHeader, SkeletonRows, StatusPill } from '../components/ui/Primitives';

export function KnowledgeDashboardPage({
  onNavigate,
  onInspectDoc,
}: {
  onNavigate: (r: NavRoute) => void;
  onInspectDoc: (doc: DocumentRecord) => void;
}) {
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [collections, setCollections] = useState<CollectionRecord[]>([]);
  const [jobs, setJobs] = useState<DocumentJobRecord[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([api.overview(), api.collections(), api.knowledgeJobs()])
      .then(([ov, cols, js]) => {
        setOverview(ov);
        setCollections(cols);
        setJobs(js.slice(0, 8));
      })
      .finally(() => setLoading(false));
  }, []);

  if (loading || !overview) {
    return (
      <div>
        <PageHeader eyebrow="Knowledge Intelligence / Overview" title="Knowledge Dashboard" />
        <SkeletonRows count={6} />
      </div>
    );
  }

  return (
    <div className="space-y-10">
      <PageHeader
        eyebrow="Knowledge Intelligence / Index"
        title="Knowledge Dashboard"
        description="Persistent ChromaDB semantic index with token-aware chunking and passage-level citation grounding."
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={() => onNavigate('documents')}>
              <FileText className="h-3.5 w-3.5" /> Manage Documents
            </Button>
            <Button variant="signal" size="sm" onClick={() => onNavigate('ask-knowledge')}>
              <Sparkles className="h-3.5 w-3.5" /> Ask Knowledge
            </Button>
          </>
        }
      />

      <div className="grid grid-cols-2 lg:grid-cols-5 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
        {[
          { label: 'Total Docs', value: overview.total_documents },
          { label: 'Indexed', value: overview.indexed_documents, accent: 'var(--emerald)' },
          { label: 'Processing', value: overview.processing_documents, accent: 'var(--amber)' },
          { label: 'Failed', value: overview.failed_documents, accent: 'var(--rose)' },
          { label: 'Vector Chunks', value: overview.total_chunks, accent: 'var(--signal)' },
        ].map((k) => (
          <div key={k.label} className="py-6 px-4 first:pl-0 last:pr-0">
            <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">{k.label}</div>
            <div className="mt-2 font-display text-3xl font-semibold font-mono-num" style={{ color: k.accent || 'var(--text)' }}>
              {k.value}
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-8">
        <div className="xl:col-span-5 border-t border-[var(--border)] pt-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-display text-lg font-medium flex items-center gap-2">
              <FolderKanban className="h-4 w-4 text-[var(--signal)]" /> Collections
            </h2>
            <button onClick={() => onNavigate('collections')} className="inline-flex items-center gap-1 text-xs font-mono-num text-[var(--signal)] hover:underline cursor-pointer">
              Manage <ArrowUpRight className="h-3 w-3" />
            </button>
          </div>
          <div className="divide-y divide-[var(--border)]">
            {collections.map((c) => (
              <div key={c.id} className="py-3 flex items-center justify-between">
                <div className="flex items-center gap-3 min-w-0">
                  <span className="h-2.5 w-2.5 shrink-0" style={{ backgroundColor: c.color }} />
                  <div className="min-w-0">
                    <div className="text-sm font-medium truncate">{c.name}</div>
                    <div className="text-xs text-[var(--text-muted)] truncate">{c.description || 'Scoped document group'}</div>
                  </div>
                </div>
                <span className="font-mono-num text-xs text-[var(--text-secondary)] shrink-0 ml-3">
                  {c.indexed_count}/{c.document_count} docs
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="xl:col-span-4 border-t border-[var(--border)] pt-5">
          <h2 className="font-display text-lg font-medium mb-4">Recent Documents</h2>
          <div className="divide-y divide-[var(--border)]">
            {overview.recent_documents.map((doc) => (
              <button
                key={doc.id}
                onClick={() => onInspectDoc(doc)}
                className="w-full text-left py-3 hover:bg-[var(--surface-elevated)] px-2 -mx-2 transition-colors cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium truncate">{doc.filename}</span>
                  <StatusPill status={doc.status} className="text-[9px] py-0 shrink-0" />
                </div>
                <div className="mt-1 font-mono-num text-[10px] text-[var(--text-muted)]">
                  {doc.file_type.toUpperCase()} · {formatBytes(doc.file_size)} · {doc.chunks_count} chunks
                </div>
              </button>
            ))}
          </div>
        </div>

        <div className="xl:col-span-3 border-t border-[var(--border)] pt-5">
          <h2 className="font-display text-lg font-medium flex items-center gap-2 mb-4">
            <MessageSquare className="h-4 w-4 text-[var(--iris)]" /> Indexing Jobs
          </h2>
          {jobs.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">No recent ingestion jobs yet.</p>
          ) : (
            <div className="divide-y divide-[var(--border)]">
              {jobs.map((j) => (
                <div key={j.id} className="py-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-mono-num uppercase text-[10px]">{j.job_type} · {j.stage}</span>
                    <StatusPill status={j.status} className="text-[9px] py-0" />
                  </div>
                  <div className="mt-1 font-mono-num text-[10px] text-[var(--text-muted)]">
                    {j.progress}% · {formatRelativeTime(j.updated_at)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
