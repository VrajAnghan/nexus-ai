import { useEffect, useState } from 'react';
import { FileText, Layers, Sparkles } from 'lucide-react';
import { api } from '../lib/api';
import type { DocumentChunkRecord, SourceCitation } from '../types';
import { Drawer, SkeletonRows } from './ui/Primitives';

export function CitationDrawer({
  citation,
  onClose,
}: {
  citation: SourceCitation | null;
  onClose: () => void;
}) {
  const [chunks, setChunks] = useState<DocumentChunkRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [tab, setTab] = useState<'passage' | 'preview'>('passage');
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [previewErr, setPreviewErr] = useState<string | null>(null);

  useEffect(() => {
    if (!citation) return;
    setTab('passage');
    setPreviewErr(null);
    setLoading(true);
    api
      .documentChunks(citation.document_id)
      .then((res) => setChunks(res))
      .catch(() => setChunks([]))
      .finally(() => setLoading(false));

    let activeUrl: string | null = null;
    api
      .fetchProtectedBlobUrl(api.documentFileUrl(citation.document_id))
      .then((url) => {
        activeUrl = url;
        setBlobUrl(url);
      })
      .catch(() => setPreviewErr('Original source file preview is unavailable for this document.'));

    return () => {
      if (activeUrl) URL.revokeObjectURL(activeUrl);
      setBlobUrl(null);
    };
  }, [citation]);

  const isPdf = citation?.document_name.toLowerCase().endsWith('.pdf');

  return (
    <Drawer
      open={!!citation}
      onClose={onClose}
      title={citation?.document_name || 'Source Citation'}
      subtitle={
        citation
          ? `${citation.page ? `Page ${citation.page} · ` : ''}Chunk ${citation.chunk_index ?? 0}${
              citation.similarity_score ? ` · Relevance ${(citation.similarity_score * 100).toFixed(0)}%` : ''
            }`
          : undefined
      }
      widthClass="max-w-2xl"
    >
      <div className="flex border-b border-[var(--border)] px-6">
        <button
          onClick={() => setTab('passage')}
          className={`flex items-center gap-2 px-3 py-3 text-xs font-mono-num uppercase tracking-wider border-b-2 cursor-pointer ${
            tab === 'passage' ? 'border-[var(--signal)] text-[var(--signal)]' : 'border-transparent text-[var(--text-muted)]'
          }`}
        >
          <Layers className="h-3.5 w-3.5" /> Supporting Passages
        </button>
        <button
          onClick={() => setTab('preview')}
          className={`flex items-center gap-2 px-3 py-3 text-xs font-mono-num uppercase tracking-wider border-b-2 cursor-pointer ${
            tab === 'preview' ? 'border-[var(--signal)] text-[var(--signal)]' : 'border-transparent text-[var(--text-muted)]'
          }`}
        >
          <FileText className="h-3.5 w-3.5" /> Document Preview
        </button>
      </div>

      {tab === 'passage' ? (
        <div className="p-6 space-y-5">
          {citation?.excerpt && (
            <div className="border-l-2 border-[var(--signal)] bg-[var(--signal-soft)] p-4">
              <div className="flex items-center gap-2 font-mono-num text-[10px] uppercase tracking-widest text-[var(--signal)] mb-2">
                <Sparkles className="h-3 w-3" /> Cited Excerpt
              </div>
              <p className="text-sm leading-relaxed text-[var(--text)] whitespace-pre-wrap">{citation.excerpt}</p>
            </div>
          )}

          <div>
            <div className="font-mono-num text-[10px] uppercase tracking-widest text-[var(--text-muted)] mb-3">
              Indexed Document Chunks ({chunks.length})
            </div>
            {loading ? (
              <SkeletonRows count={4} />
            ) : chunks.length === 0 ? (
              <p className="text-sm text-[var(--text-muted)]">No indexed chunks returned for this document.</p>
            ) : (
              <div className="space-y-3">
                {chunks.map((c) => {
                  const active =
                    (citation?.chunk_id && c.chunk_id === citation.chunk_id) ||
                    (citation?.chunk_index !== undefined && c.chunk_index === citation.chunk_index);
                  return (
                    <div
                      key={c.chunk_id}
                      className={`border p-4 text-sm leading-relaxed ${
                        active
                          ? 'border-[var(--signal)] bg-[var(--signal-soft)]'
                          : 'border-[var(--border)] bg-[var(--surface-elevated)]'
                      }`}
                    >
                      <div className="flex items-center justify-between font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-2">
                        <span>
                          Chunk #{c.chunk_index} {c.page_number ? `· Page ${c.page_number}` : ''}
                        </span>
                        <span>{c.token_count} tokens</span>
                      </div>
                      <p className="whitespace-pre-wrap text-[var(--text-secondary)]">{c.text}</p>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="h-[calc(100vh-140px)] p-4">
          {previewErr ? (
            <div className="border border-dashed border-[var(--border-strong)] p-8 text-center text-sm text-[var(--text-muted)]">
              {previewErr}
            </div>
          ) : !blobUrl ? (
            <SkeletonRows count={6} />
          ) : isPdf ? (
            <iframe
              src={citation?.page ? `${blobUrl}#page=${citation.page}` : blobUrl}
              title={citation?.document_name}
              className="h-full w-full border border-[var(--border)] bg-white"
            />
          ) : (
            <iframe
              src={blobUrl}
              title={citation?.document_name}
              className="h-full w-full border border-[var(--border)] bg-[var(--bg)]"
            />
          )}
        </div>
      )}
    </Drawer>
  );
}
