import { useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowRight,
  Calendar,
  CheckCircle2,
  GitCompare,
  Link2,
  Loader2,
  Plus,
  Save,
  Sparkles,
  Tag,
  X,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatDate } from '../lib/format';
import type { DocumentRecord } from '../types';
import type { DocumentIntelligenceDetail } from '../types/ecosystem';
import { Button, Drawer, EmptyState, SkeletonRows } from './ui/Primitives';

type TabKey = 'intelligence' | 'relationships' | 'compare';

const DOC_TYPES = [
  'contract',
  'policy',
  'agreement',
  'invoice',
  'compliance',
  'sop',
  'handbook',
  'report',
  'proposal',
  'legal',
  'other',
];

const RELATION_TYPES = [
  { value: 'related', label: 'Related To' },
  { value: 'supersedes', label: 'Supersedes' },
  { value: 'references', label: 'References' },
  { value: 'appendix', label: 'Appendix Of' },
];

interface CompareResult {
  diff_summary: string;
  added_lines: number;
  removed_lines: number;
  ai_analysis: string;
  preview_diff: string;
}

function expiryMeta(expiresAt: string | null): { label: string; color: string; bg: string } | null {
  if (!expiresAt) return null;
  const now = new Date();
  now.setHours(0, 0, 0, 0);
  const target = new Date(expiresAt);
  if (Number.isNaN(target.getTime())) return null;
  const diffDays = Math.ceil((target.getTime() - now.getTime()) / (1000 * 60 * 60 * 24));
  if (diffDays < 0) {
    return { label: `Expired ${Math.abs(diffDays)}d ago`, color: 'var(--rose)', bg: 'var(--rose-soft)' };
  }
  if (diffDays <= 30) {
    return { label: `Expires in ${diffDays}d`, color: 'var(--amber)', bg: 'var(--amber-soft)' };
  }
  return { label: `Active · ${diffDays}d left`, color: 'var(--emerald)', bg: 'var(--emerald-soft)' };
}

export function DocumentIntelligenceModal({
  docId,
  allDocs,
  onClose,
  onToast,
}: {
  docId: string | null;
  allDocs: DocumentRecord[];
  onClose: () => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [tab, setTab] = useState<TabKey>('intelligence');
  const [detail, setDetail] = useState<DocumentIntelligenceDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [saving, setSaving] = useState(false);

  // Editable metadata state
  const [docType, setDocType] = useState('');
  const [tags, setTags] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState('');
  const [expiresAt, setExpiresAt] = useState('');
  const [parentDocId, setParentDocId] = useState('');

  // Relationships state
  const [relTargetId, setRelTargetId] = useState('');
  const [relType, setRelType] = useState('related');
  const [relNote, setRelNote] = useState('');
  const [linking, setLinking] = useState(false);

  // Compare / Diff state
  const [compareTargetId, setCompareTargetId] = useState('');
  const [comparing, setComparing] = useState(false);
  const [compareResult, setCompareResult] = useState<CompareResult | null>(null);

  const otherDocs = useMemo(
    () => allDocs.filter((d) => d.id !== docId),
    [allDocs, docId],
  );

  const currentDoc = useMemo(
    () => allDocs.find((d) => d.id === docId) || null,
    [allDocs, docId],
  );

  const hydrate = (d: DocumentIntelligenceDetail) => {
    setDetail(d);
    setDocType(d.doc_type || '');
    setTags(Array.isArray(d.tags) ? d.tags : []);
    setExpiresAt(d.expires_at ? d.expires_at.slice(0, 10) : '');
    setParentDocId(d.parent_document_id || '');
  };

  const loadDetail = async (id: string) => {
    setLoading(true);
    try {
      const res = await ecoApi.docIntel(id);
      hydrate(res);
      if (res.parent_document_id && allDocs.some((d) => d.id === res.parent_document_id)) {
        setCompareTargetId(res.parent_document_id);
      }
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed to load document intelligence');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!docId) {
      setDetail(null);
      setCompareResult(null);
      return;
    }
    setTab('intelligence');
    setCompareResult(null);
    setTagInput('');
    setRelNote('');
    const fallbackTarget = allDocs.find((d) => d.id !== docId)?.id || '';
    setRelTargetId(fallbackTarget);
    setCompareTargetId(fallbackTarget);
    void loadDetail(docId);
  }, [docId]);

  const handleAnalyze = async () => {
    if (!docId) return;
    setAnalyzing(true);
    try {
      const res = await ecoApi.analyzeDocument(docId);
      hydrate(res);
      onToast('success', 'Document analyzed: classification, dates, and obligations updated.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Document analysis failed');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleSaveMeta = async () => {
    if (!docId) return;
    setSaving(true);
    try {
      const res = await ecoApi.updateDocIntel(docId, {
        doc_type: docType || undefined,
        tags,
        expires_at: expiresAt ? expiresAt : null,
        parent_document_id: parentDocId ? parentDocId : null,
      });
      hydrate(res);
      onToast('success', 'Document intelligence metadata saved.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed saving metadata');
    } finally {
      setSaving(false);
    }
  };

  const addTag = () => {
    const clean = tagInput.trim().toLowerCase().replace(/\s+/g, '-');
    if (!clean) return;
    if (!tags.includes(clean)) {
      setTags((prev) => [...prev, clean]);
    }
    setTagInput('');
  };

  const removeTag = (t: string) => {
    setTags((prev) => prev.filter((item) => item !== t));
  };

  const handleAddRelationship = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!docId || !relTargetId) return;
    setLinking(true);
    try {
      await ecoApi.addDocRelationship(docId, {
        target_doc_id: relTargetId,
        relation_type: relType,
        note: relNote.trim() || undefined,
      });
      setRelNote('');
      onToast('success', 'Document relationship linked.');
      await loadDetail(docId);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed linking document');
    } finally {
      setLinking(false);
    }
  };

  const handleCompare = async () => {
    if (!docId || !compareTargetId) return;
    setComparing(true);
    setCompareResult(null);
    try {
      const res = await ecoApi.compareDocuments(docId, compareTargetId);
      setCompareResult(res);
      onToast('success', 'Document comparison completed.');
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Comparison failed');
    } finally {
      setComparing(false);
    }
  };

  const expInfo = expiryMeta(expiresAt || detail?.expires_at || null);
  const metadataEntries = Object.entries(detail?.extracted_metadata || {}).filter(
    ([, v]) => v !== null && v !== undefined && v !== '',
  );

  const docNameById = (id: string, fallback?: string) =>
    allDocs.find((d) => d.id === id)?.filename || fallback || id;

  const tabs: Array<{ key: TabKey; label: string; count?: number }> = [
    { key: 'intelligence', label: 'Intelligence' },
    { key: 'relationships', label: 'Relationships', count: detail?.relationships?.length || 0 },
    { key: 'compare', label: 'Version Diff / Compare' },
  ];

  return (
    <Drawer
      open={!!docId}
      onClose={onClose}
      title={detail?.filename || currentDoc?.filename || 'Document Intelligence'}
      subtitle={
        docId
          ? `DOC ${docId.slice(0, 8).toUpperCase()} · v${detail?.version ?? currentDoc?.version ?? 1}${
              detail?.doc_type ? ` · ${detail.doc_type.toUpperCase()}` : ''
            }`
          : undefined
      }
      widthClass="max-w-2xl"
    >
      {/* Tab Strip */}
      <div className="flex items-center border-b border-[var(--border)] px-6 gap-6 bg-[var(--bg-subtle)]">
        {tabs.map((t) => {
          const active = tab === t.key;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`relative py-3.5 text-xs font-mono-num uppercase tracking-[0.14em] transition-colors cursor-pointer ${
                active ? 'text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
              }`}
            >
              <span>{t.label}</span>
              {typeof t.count === 'number' && t.count > 0 && (
                <span className="ml-1.5 text-[10px] text-[var(--signal)]">({t.count})</span>
              )}
              {active && (
                <motion.span
                  layoutId="doc-intel-tab"
                  className="absolute left-0 right-0 bottom-0 h-[2px] bg-[var(--signal)]"
                />
              )}
            </button>
          );
        })}
      </div>

      <div className="p-6">
        {loading ? (
          <SkeletonRows count={6} />
        ) : !detail ? (
          <EmptyState
            icon={<Sparkles className="h-6 w-6" />}
            title="Intelligence unavailable"
            description="Could not load metadata for this document."
          />
        ) : tab === 'intelligence' ? (
          <div className="space-y-8">
            {/* Top Status & AI Analyze Action */}
            <div className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-[var(--border)]">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-mono-num uppercase tracking-wider"
                  style={{ backgroundColor: 'var(--iris-soft)', color: 'var(--iris)' }}
                >
                  {detail.doc_type || 'unclassified'}
                </span>
                <span className="inline-flex items-center px-2 py-1 text-[11px] font-mono-num uppercase tracking-wider border border-[var(--border-strong)] text-[var(--text-secondary)]">
                  v{detail.version}
                </span>
                {expInfo && (
                  <span
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-mono-num uppercase tracking-wider"
                    style={{ backgroundColor: expInfo.bg, color: expInfo.color }}
                  >
                    <Calendar className="h-3 w-3" />
                    {expInfo.label}
                  </span>
                )}
              </div>
              <Button variant="signal" size="sm" onClick={handleAnalyze} disabled={analyzing}>
                {analyzing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                {analyzing ? 'Analyzing…' : 'Analyze Document'}
              </Button>
            </div>

            {/* Metadata Controls */}
            <section className="space-y-4">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                01 / Classification & Lifecycle
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1.5">
                    Document Type
                  </label>
                  <select
                    value={docType}
                    onChange={(e) => setDocType(e.target.value)}
                    className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm capitalize"
                  >
                    <option value="">Unclassified</option>
                    {DOC_TYPES.map((dt) => (
                      <option key={dt} value={dt}>
                        {dt}
                      </option>
                    ))}
                    {docType && !DOC_TYPES.includes(docType.toLowerCase()) && (
                      <option value={docType}>{docType}</option>
                    )}
                  </select>
                </div>

                <div>
                  <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1.5">
                    Expiration Date
                  </label>
                  <input
                    type="date"
                    value={expiresAt}
                    onChange={(e) => setExpiresAt(e.target.value)}
                    className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
                  />
                </div>
              </div>

              <div>
                <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1.5">
                  Parent / Prior Version
                </label>
                <select
                  value={parentDocId}
                  onChange={(e) => setParentDocId(e.target.value)}
                  className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                >
                  <option value="">None (Root Document)</option>
                  {otherDocs.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.filename} (v{d.version})
                    </option>
                  ))}
                </select>
              </div>

              {/* Tags Editor */}
              <div>
                <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1.5">
                  Tags
                </label>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {tags.length === 0 && (
                    <span className="text-xs text-[var(--text-muted)] italic">No tags assigned.</span>
                  )}
                  {tags.map((t) => (
                    <span
                      key={t}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-mono-num border border-[var(--border-strong)] bg-[var(--bg-subtle)] text-[var(--text)]"
                    >
                      <Tag className="h-3 w-3 text-[var(--signal)]" />
                      {t}
                      <button
                        type="button"
                        onClick={() => removeTag(t)}
                        className="text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer"
                        aria-label={`Remove tag ${t}`}
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex gap-2">
                  <input
                    value={tagInput}
                    onChange={(e) => setTagInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        addTag();
                      }
                    }}
                    placeholder="Add tag (e.g. renewal-2026, nda) and press Enter"
                    className="flex-1 bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-1.5 text-sm"
                  />
                  <Button type="button" variant="secondary" size="sm" onClick={addTag}>
                    <Plus className="h-3.5 w-3.5" /> Add
                  </Button>
                </div>
              </div>

              <div className="flex justify-end pt-1">
                <Button variant="primary" size="sm" onClick={handleSaveMeta} disabled={saving}>
                  {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  Save Metadata
                </Button>
              </div>
            </section>

            {/* AI Executive Summary */}
            <section className="space-y-3 pt-6 border-t border-[var(--border)]">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                02 / AI Summary
              </div>
              {detail.summary ? (
                <div className="nexus-md text-sm text-[var(--text-secondary)] border-l-2 border-[var(--signal)] pl-4 py-1">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{detail.summary}</ReactMarkdown>
                </div>
              ) : (
                <div className="border border-dashed border-[var(--border-strong)] p-4 text-xs text-[var(--text-muted)]">
                  No AI summary yet. Click <strong className="text-[var(--text)]">Analyze Document</strong> to classify, summarize, and extract dates and obligations.
                </div>
              )}
            </section>

            {/* Important Dates */}
            <section className="space-y-3 pt-6 border-t border-[var(--border)]">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                03 / Extracted Important Dates ({detail.important_dates?.length || 0})
              </div>
              {detail.important_dates && detail.important_dates.length > 0 ? (
                <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
                  {detail.important_dates.map((item, idx) => (
                    <div key={`${item.label}-${idx}`} className="flex items-center justify-between gap-4 py-2.5 text-sm">
                      <span className="flex items-center gap-2 text-[var(--text)]">
                        <Calendar className="h-3.5 w-3.5 text-[var(--signal)] shrink-0" />
                        {item.label}
                      </span>
                      <span className="font-mono-num text-xs text-[var(--text-secondary)] shrink-0">
                        {formatDate(item.date)}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-[var(--text-muted)]">No dates extracted yet.</p>
              )}
            </section>

            {/* Obligations */}
            <section className="space-y-3 pt-6 border-t border-[var(--border)]">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                04 / Obligations & Key Clauses ({detail.obligations?.length || 0})
              </div>
              {detail.obligations && detail.obligations.length > 0 ? (
                <ul className="space-y-2">
                  {detail.obligations.map((ob, idx) => (
                    <li
                      key={idx}
                      className="flex items-start gap-2.5 text-sm text-[var(--text-secondary)] pb-2 border-b border-[var(--border)] last:border-b-0"
                    >
                      <CheckCircle2 className="h-4 w-4 text-[var(--emerald)] shrink-0 mt-0.5" />
                      <span className="leading-relaxed">{ob}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-[var(--text-muted)]">No obligations identified yet.</p>
              )}
            </section>

            {/* Missing Information */}
            {detail.missing_info && detail.missing_info.length > 0 && (
              <section
                className="p-4 border border-[var(--amber)]/30 space-y-2.5"
                style={{ backgroundColor: 'var(--amber-soft)' }}
              >
                <div className="flex items-center gap-2 font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--amber)]">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Missing Information Detected ({detail.missing_info.length})
                </div>
                <ul className="space-y-1.5 text-sm text-[var(--text)]">
                  {detail.missing_info.map((m, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="font-mono-num text-[11px] text-[var(--amber)] mt-0.5">
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                      <span>{m}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {/* Additional Extracted Metadata */}
            {metadataEntries.length > 0 && (
              <section className="space-y-3 pt-6 border-t border-[var(--border)]">
                <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                  05 / Extracted Attributes
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 border-t border-l border-[var(--border)]">
                  {metadataEntries.map(([k, v]) => (
                    <div key={k} className="p-3 border-r border-b border-[var(--border)]">
                      <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                        {k.replace(/_/g, ' ')}
                      </div>
                      <div className="mt-1 text-xs text-[var(--text)] break-words">
                        {typeof v === 'object' ? JSON.stringify(v) : String(v)}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>
        ) : tab === 'relationships' ? (
          <div className="space-y-8">
            <form onSubmit={handleAddRelationship} className="space-y-4 pb-6 border-b border-[var(--border)]">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                Link Related Document
              </div>
              {otherDocs.length === 0 ? (
                <p className="text-xs text-[var(--text-muted)]">
                  Upload at least one additional workspace document to create cross-document relationships.
                </p>
              ) : (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                        Relation Type
                      </label>
                      <select
                        value={relType}
                        onChange={(e) => setRelType(e.target.value)}
                        className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                      >
                        {RELATION_TYPES.map((rt) => (
                          <option key={rt.value} value={rt.value}>
                            {rt.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                        Target Document
                      </label>
                      <select
                        value={relTargetId}
                        onChange={(e) => setRelTargetId(e.target.value)}
                        className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                      >
                        {otherDocs.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.filename}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                      Note (optional)
                    </label>
                    <input
                      value={relNote}
                      onChange={(e) => setRelNote(e.target.value)}
                      placeholder="e.g. Updated fee schedule effective Q3"
                      className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                    />
                  </div>
                  <div className="flex justify-end">
                    <Button type="submit" variant="signal" size="sm" disabled={linking || !relTargetId}>
                      {linking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Link2 className="h-3.5 w-3.5" />}
                      Link Document
                    </Button>
                  </div>
                </>
              )}
            </form>

            <section className="space-y-3">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                Active Relationships ({detail.relationships?.length || 0})
              </div>
              {!detail.relationships || detail.relationships.length === 0 ? (
                <EmptyState
                  icon={<Link2 className="h-6 w-6" />}
                  title="No linked documents"
                  description="Connect contracts, addenda, superseded drafts, or reference policies above."
                />
              ) : (
                <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
                  {detail.relationships.map((rel) => {
                    const isOutgoing = rel.source_doc_id === docId;
                    const linkedId = isOutgoing ? rel.target_doc_id : rel.source_doc_id;
                    return (
                      <div key={rel.id} className="py-4 flex flex-col gap-1.5">
                        <div className="flex flex-wrap items-center gap-2 text-sm">
                          <span
                            className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                            style={{ backgroundColor: 'var(--signal-soft)', color: 'var(--signal)' }}
                          >
                            {rel.relation_type}
                          </span>
                          <ArrowRight className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                          <span className="font-medium text-[var(--text)]">
                            {docNameById(linkedId, rel.target_name)}
                          </span>
                          {!isOutgoing && (
                            <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)]">
                              (incoming)
                            </span>
                          )}
                        </div>
                        {rel.note && <p className="text-xs text-[var(--text-secondary)] pl-1">{rel.note}</p>}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        ) : (
          <div className="space-y-6">
            <div className="space-y-4 pb-6 border-b border-[var(--border)]">
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                Compare Against Workspace Document
              </div>
              {otherDocs.length === 0 ? (
                <EmptyState
                  icon={<GitCompare className="h-6 w-6" />}
                  title="No document to compare"
                  description="Upload another document or version into this workspace to generate a structured diff."
                />
              ) : (
                <div className="flex flex-col sm:flex-row gap-3">
                  <select
                    value={compareTargetId}
                    onChange={(e) => setCompareTargetId(e.target.value)}
                    className="flex-1 bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                  >
                    {otherDocs.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.filename} (v{d.version})
                      </option>
                    ))}
                  </select>
                  <Button variant="signal" size="sm" onClick={handleCompare} disabled={comparing || !compareTargetId}>
                    {comparing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <GitCompare className="h-3.5 w-3.5" />}
                    {comparing ? 'Comparing…' : 'Compare Versions'}
                  </Button>
                </div>
              )}
            </div>

            {compareResult && (
              <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="space-y-6">
                {/* Diff KPI Hairline Strip */}
                <div className="grid grid-cols-3 border-y border-[var(--border)] divide-x divide-[var(--border)]">
                  <div className="py-4 pr-3">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                      Added Lines
                    </div>
                    <div className="mt-1 font-display text-2xl font-mono-num" style={{ color: 'var(--emerald)' }}>
                      +{compareResult.added_lines}
                    </div>
                  </div>
                  <div className="py-4 px-3">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                      Removed Lines
                    </div>
                    <div className="mt-1 font-display text-2xl font-mono-num" style={{ color: 'var(--rose)' }}>
                      -{compareResult.removed_lines}
                    </div>
                  </div>
                  <div className="py-4 pl-3">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                      Summary
                    </div>
                    <div className="mt-1 text-xs text-[var(--text-secondary)] leading-snug">
                      {compareResult.diff_summary}
                    </div>
                  </div>
                </div>

                {/* AI Diff Analysis */}
                {compareResult.ai_analysis && (
                  <div className="space-y-2">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                      AI Change Analysis
                    </div>
                    <div className="nexus-md text-sm text-[var(--text-secondary)] border-l-2 border-[var(--iris)] pl-4 py-1">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{compareResult.ai_analysis}</ReactMarkdown>
                    </div>
                  </div>
                )}

                {/* Raw Unified Diff Preview */}
                <div className="space-y-2">
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                    Unified Text Diff Preview
                  </div>
                  <div className="border border-[var(--border-strong)] bg-[var(--bg)] overflow-x-auto max-h-96 overflow-y-auto font-mono text-[11px] leading-5">
                    {(compareResult.preview_diff || 'No textual differences detected.').split('\n').map((line, i) => {
                      let bg = 'transparent';
                      let fg = 'var(--text-secondary)';
                      if (line.startsWith('+') && !line.startsWith('+++')) {
                        bg = 'var(--emerald-soft)';
                        fg = 'var(--emerald)';
                      } else if (line.startsWith('-') && !line.startsWith('---')) {
                        bg = 'var(--rose-soft)';
                        fg = 'var(--rose)';
                      } else if (line.startsWith('@@')) {
                        bg = 'var(--signal-soft)';
                        fg = 'var(--signal)';
                      }
                      return (
                        <div
                          key={i}
                          className="px-3 py-0.5 whitespace-pre border-b border-[var(--border)]/40 last:border-b-0"
                          style={{ backgroundColor: bg, color: fg }}
                        >
                          {line || ' '}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </motion.div>
            )}
          </div>
        )}
      </div>
    </Drawer>
  );
}
