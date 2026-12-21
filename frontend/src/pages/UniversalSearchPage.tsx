import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpRight,
  Building2,
  CheckSquare,
  FileBarChart2,
  FileText,
  FolderKanban,
  History,
  Loader2,
  Mail,
  MessageSquare,
  Mic,
  Receipt,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { ecoApi } from '../lib/ecosystemApi';
import { formatRelativeTime } from '../lib/format';
import type { NavRoute } from '../types';
import type { SearchResultItem, UniversalSearchResponse } from '../types/ecosystem';
import { Button, EmptyState, SkeletonRows } from '../components/ui/Primitives';

interface UniversalSearchPageProps {
  onNavigate: (route: NavRoute) => void;
  onSelectInvoice: (id: number) => void;
  onInspectDocId: (docId: string, docName?: string) => void;
  onToast: (type: 'success' | 'error' | 'info', message: string) => void;
}

type ScopeKey =
  | 'all'
  | 'invoice'
  | 'vendor'
  | 'document'
  | 'collection'
  | 'conversation'
  | 'task'
  | 'report'
  | 'meeting'
  | 'email';

const SCOPES: Array<{
  key: ScopeKey;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  accent: string;
}> = [
  { key: 'all', label: 'All', icon: Search, accent: 'var(--text)' },
  { key: 'invoice', label: 'Invoices', icon: Receipt, accent: 'var(--emerald)' },
  { key: 'vendor', label: 'Vendors', icon: Building2, accent: 'var(--signal)' },
  { key: 'document', label: 'Documents', icon: FileText, accent: 'var(--iris)' },
  { key: 'collection', label: 'Collections', icon: FolderKanban, accent: 'var(--amber)' },
  { key: 'conversation', label: 'Chats', icon: MessageSquare, accent: 'var(--signal)' },
  { key: 'task', label: 'Tasks', icon: CheckSquare, accent: 'var(--emerald)' },
  { key: 'report', label: 'Reports', icon: FileBarChart2, accent: 'var(--iris)' },
  { key: 'meeting', label: 'Meetings', icon: Mic, accent: 'var(--rose)' },
  { key: 'email', label: 'Emails', icon: Mail, accent: 'var(--amber)' },
];

const SCOPE_META = Object.fromEntries(SCOPES.map((s) => [s.key, s])) as Record<
  string,
  (typeof SCOPES)[number]
>;

interface HistoryEntry {
  id: number;
  query: string;
  result_count: number;
  created_at: string;
}

function normalizeScore(score: number): number {
  if (!Number.isFinite(score) || score <= 0) return 0;
  return score <= 1 ? Math.round(score * 100) : Math.min(100, Math.round(score));
}

export function UniversalSearchPage({
  onNavigate,
  onSelectInvoice,
  onInspectDocId,
  onToast,
}: UniversalSearchPageProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [activeScopes, setActiveScopes] = useState<ScopeKey[]>(['all']);
  const [semantic, setSemantic] = useState(true);
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<UniversalSearchResponse | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [clearingHistory, setClearingHistory] = useState(false);

  const loadHistory = useCallback(async () => {
    try {
      const h = await ecoApi.searchHistory();
      setHistory(h);
    } catch {
      // Non-blocking history fetch
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  // Focus on '/' shortcut anywhere outside text inputs
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      const editable = (e.target as HTMLElement | null)?.isContentEditable;
      if (e.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT' && !editable) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const executeSearch = useCallback(
    async (qText: string, scopes: ScopeKey[] = activeScopes, useSemantic: boolean = semantic) => {
      const trimmed = qText.trim();
      if (!trimmed) {
        setResponse(null);
        return;
      }
      setLoading(true);
      try {
        const typesParam = scopes.includes('all') || scopes.length === 0 ? undefined : scopes;
        const res = await ecoApi.search(trimmed, typesParam, useSemantic);
        setResponse(res);
        loadHistory();
      } catch (err) {
        onToast('error', err instanceof Error ? err.message : 'Search failed');
      } finally {
        setLoading(false);
      }
    },
    [activeScopes, semantic, loadHistory, onToast],
  );

  const toggleScope = (key: ScopeKey) => {
    let next: ScopeKey[];
    if (key === 'all') {
      next = ['all'];
    } else {
      const withoutAll = activeScopes.filter((s) => s !== 'all');
      if (withoutAll.includes(key)) {
        next = withoutAll.filter((s) => s !== key);
        if (next.length === 0) next = ['all'];
      } else {
        next = [...withoutAll, key];
      }
    }
    setActiveScopes(next);
    if (query.trim()) {
      executeSearch(query, next, semantic);
    }
  };

  const handleToggleSemantic = () => {
    const next = !semantic;
    setSemantic(next);
    if (query.trim()) {
      executeSearch(query, activeScopes, next);
    }
  };

  const handleClearHistory = async () => {
    setClearingHistory(true);
    try {
      await ecoApi.clearSearchHistory();
      setHistory([]);
      onToast('success', 'Search history cleared.');
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed clearing history');
    } finally {
      setClearingHistory(false);
    }
  };

  const handleResultClick = (item: SearchResultItem) => {
    const meta = item.meta || {};
    switch (item.type) {
      case 'invoice': {
        const raw = meta.invoice_id ?? item.id;
        const num = Number(String(raw).replace(/\D+/g, ''));
        if (Number.isFinite(num) && num > 0) {
          onSelectInvoice(num);
        } else {
          onNavigate('invoices');
        }
        break;
      }
      case 'document': {
        const docId = String(meta.document_id ?? item.id);
        onInspectDocId(docId, item.title);
        break;
      }
      case 'vendor':
        onNavigate('vendors' as NavRoute);
        break;
      case 'collection':
        onNavigate('collections');
        break;
      case 'conversation':
        onNavigate('chat-history');
        break;
      case 'task':
        onNavigate('workflows' as NavRoute);
        break;
      case 'report':
        onNavigate('reports' as NavRoute);
        break;
      case 'meeting':
        onNavigate('meetings' as NavRoute);
        break;
      case 'email':
        onNavigate('emails' as NavRoute);
        break;
      default:
        onNavigate('overview');
    }
  };

  const groupedEntries = useMemo(() => {
    if (!response) return [] as Array<[string, SearchResultItem[]]>;
    const raw = response.groups && Object.keys(response.groups).length > 0
      ? response.groups
      : (response.results || []).reduce<Record<string, SearchResultItem[]>>((acc, item) => {
          const list = acc[item.type] || [];
          list.push(item);
          acc[item.type] = list;
          return acc;
        }, {});
    return Object.entries(raw).filter(([, items]) => items && items.length > 0);
  }, [response]);

  return (
    <div className="space-y-10 pb-12">
      {/* Architectural Centered Hero Search */}
      <section className="pt-4 sm:pt-8 pb-8 border-b border-[var(--border)]">
        <div className="max-w-4xl mx-auto text-center">
          <div className="font-mono-num text-[10px] uppercase tracking-[0.26em] text-[var(--signal)] mb-3">
            NEXUS Index · Cross-Module Retrieval
          </div>
          <h1 className="font-display text-4xl sm:text-5xl font-semibold tracking-[-0.035em] text-[var(--text)] leading-[1.06]">
            Search Everything.
          </h1>
          <p className="mt-3 text-sm text-[var(--text-secondary)] max-w-xl mx-auto">
            Unified lexical and semantic RAG search spanning invoices, vendors, documents, collections, conversations, tasks, reports, meetings, and emails.
          </p>

          {/* Giant Editorial Input */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              executeSearch(query);
            }}
            className="mt-8 relative flex items-center border-b-2 border-[var(--border-strong)] focus-within:border-[var(--signal)] transition-colors bg-[var(--surface)]/60"
          >
            <Search className="h-5 w-5 sm:h-6 sm:w-6 text-[var(--text-muted)] ml-4 shrink-0" />
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') {
                  if (query) {
                    setQuery('');
                    setResponse(null);
                  } else {
                    inputRef.current?.blur();
                  }
                }
              }}
              placeholder="Search invoices, vendors, clauses, tasks, emails…"
              className="flex-1 bg-transparent px-4 py-5 text-lg sm:text-2xl font-display tracking-[-0.02em] text-[var(--text)] placeholder:text-[var(--text-muted)]/70 focus:outline-none min-w-0"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear search query"
                onClick={() => {
                  setQuery('');
                  setResponse(null);
                  inputRef.current?.focus();
                }}
                className="p-2 text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            )}
            <kbd className="hidden sm:inline-flex items-center px-2 py-0.5 mr-2 font-mono-num text-[11px] border border-[var(--border-strong)] text-[var(--text-muted)]">
              /
            </kbd>
            <Button variant="signal" size="md" type="submit" disabled={loading || !query.trim()} className="mr-2">
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Search'}
            </Button>
          </form>

          {/* Scope Pills & Semantic Toggle */}
          <div className="mt-5 flex flex-wrap items-center justify-center gap-1.5">
            {SCOPES.map((sc) => {
              const Icon = sc.icon;
              const active = activeScopes.includes(sc.key);
              return (
                <button
                  key={sc.key}
                  type="button"
                  onClick={() => toggleScope(sc.key)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 font-mono-num text-[10px] uppercase tracking-wider border transition-colors cursor-pointer ${
                    active
                      ? 'bg-[var(--accent)] text-[var(--accent-ink)] border-transparent'
                      : 'bg-[var(--surface)] text-[var(--text-secondary)] border-[var(--border)] hover:border-[var(--border-strong)] hover:text-[var(--text)]'
                  }`}
                >
                  <Icon className="h-3 w-3 shrink-0" />
                  {sc.label}
                </button>
              );
            })}

            <button
              type="button"
              onClick={handleToggleSemantic}
              aria-pressed={semantic}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 ml-1 font-mono-num text-[10px] uppercase tracking-wider border transition-colors cursor-pointer ${
                semantic
                  ? 'bg-[var(--iris-soft)] text-[var(--iris)] border-[var(--iris)]/40'
                  : 'bg-transparent text-[var(--text-muted)] border-[var(--border)] hover:text-[var(--text)]'
              }`}
            >
              <Sparkles className="h-3 w-3" />
              Semantic RAG {semantic ? 'ON' : 'OFF'}
            </button>
          </div>
        </div>
      </section>

      {/* Recent Searches Strip */}
      {history.length > 0 && (
        <section className="max-w-5xl mx-auto">
          <div className="flex items-center justify-between gap-3 mb-2.5">
            <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)] flex items-center gap-1.5">
              <History className="h-3 w-3" /> Recent Searches
            </div>
            <button
              type="button"
              disabled={clearingHistory}
              onClick={handleClearHistory}
              className="inline-flex items-center gap-1 font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer disabled:opacity-40"
            >
              <Trash2 className="h-3 w-3" /> Clear History
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {history.slice(0, 10).map((h) => (
              <button
                key={h.id}
                type="button"
                onClick={() => {
                  setQuery(h.query);
                  executeSearch(h.query);
                }}
                className="inline-flex items-center gap-2 px-3 py-1.5 border border-[var(--border)] bg-[var(--surface)] hover:border-[var(--signal)] text-xs text-[var(--text-secondary)] hover:text-[var(--text)] transition-colors cursor-pointer"
              >
                <span>{h.query}</span>
                <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                  {h.result_count} · {formatRelativeTime(h.created_at)}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Results Surface */}
      <section className="max-w-5xl mx-auto">
        {loading ? (
          <SkeletonRows count={6} />
        ) : !response ? (
          <div className="border-t border-[var(--border)] pt-8 grid grid-cols-1 md:grid-cols-3 gap-8">
            <div>
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--emerald)] mb-2">01 / Financial Lookup</div>
              <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
                Locate invoices by number, vendor GSTIN, expense category, or outlier amount — click to open the split-pane reviewer instantly.
              </p>
            </div>
            <div>
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--iris)] mb-2">02 / Semantic Knowledge</div>
              <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
                Keep Semantic RAG enabled to match concepts, obligations, and clauses across indexed PDFs, meeting notes, and saved chats.
              </p>
            </div>
            <div>
              <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--amber)] mb-2">03 / Operational Flow</div>
              <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
                Surface linked tasks, email threads, meeting decisions, and executive reports from a single keyboard-first command surface.
              </p>
            </div>
          </div>
        ) : (
          <div className="space-y-8">
            {/* Result Summary Header */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-4 border-b border-[var(--border)]">
              <div className="font-mono-num text-xs text-[var(--text-secondary)]">
                <span className="text-[var(--text)] font-semibold">{response.total}</span> result(s) for{' '}
                <span className="text-[var(--signal)]">"{response.query}"</span>
                <span className="text-[var(--text-muted)]">
                  {' '}· {groupedEntries.length} module(s) · {semantic ? 'Lexical + Semantic RAG' : 'Lexical only'}
                </span>
              </div>
              {response.suggestions && response.suggestions.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">Try:</span>
                  {response.suggestions.slice(0, 4).map((sug) => (
                    <button
                      key={sug}
                      type="button"
                      onClick={() => {
                        setQuery(sug);
                        executeSearch(sug);
                      }}
                      className="font-mono-num text-[10px] px-2 py-0.5 border border-[var(--border)] hover:border-[var(--signal)] text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
                    >
                      {sug}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {groupedEntries.length === 0 ? (
              <EmptyState
                icon={<Search className="h-8 w-8" />}
                title="No matching records"
                description={`No indexed items matched "${response.query}" under the active scopes. Try toggling Semantic RAG or broadening your scope filter to All.`}
                action={
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      setActiveScopes(['all']);
                      setSemantic(true);
                      executeSearch(query, ['all'], true);
                    }}
                  >
                    Search All Scopes with RAG
                  </Button>
                }
              />
            ) : (
              <div className="space-y-9">
                {groupedEntries.map(([groupType, items]) => {
                  const meta = SCOPE_META[groupType] || SCOPE_META.all;
                  const GroupIcon = meta.icon;
                  return (
                    <div key={groupType}>
                      <div className="flex items-center justify-between mb-3 pb-2 border-b border-[var(--border-strong)]">
                        <div className="flex items-center gap-2 font-mono-num text-[11px] uppercase tracking-[0.18em]" style={{ color: meta.accent }}>
                          <GroupIcon className="h-3.5 w-3.5" />
                          <span>{meta.label}</span>
                        </div>
                        <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                          {items.length} hit(s)
                        </span>
                      </div>

                      <div className="divide-y divide-[var(--border)]">
                        {items.map((item) => {
                          const scorePct = normalizeScore(item.score);
                          return (
                            <button
                              key={`${item.type}_${item.id}`}
                              type="button"
                              onClick={() => handleResultClick(item)}
                              className="group w-full text-left py-4 px-3 -mx-3 hover:bg-[var(--surface-elevated)] transition-colors flex flex-col sm:flex-row sm:items-start justify-between gap-3 cursor-pointer"
                            >
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  <span
                                    className="font-mono-num text-[9px] uppercase tracking-wider px-2 py-0.5 border"
                                    style={{ color: meta.accent, borderColor: 'var(--border-strong)' }}
                                  >
                                    {item.type}
                                  </span>
                                  <span className="font-display text-base font-medium text-[var(--text)] group-hover:text-[var(--signal)] transition-colors truncate">
                                    {item.title}
                                  </span>
                                </div>
                                {item.subtitle && (
                                  <div className="mt-1 font-mono-num text-[11px] text-[var(--text-muted)] truncate">
                                    {item.subtitle}
                                  </div>
                                )}
                                {item.snippet && (
                                  <p className="mt-1.5 text-sm text-[var(--text-secondary)] line-clamp-2 leading-relaxed">
                                    {item.snippet}
                                  </p>
                                )}
                              </div>

                              <div className="flex sm:flex-col items-center sm:items-end gap-2 shrink-0">
                                <div className="flex items-center gap-2">
                                  <div className="w-16 h-[3px] bg-[var(--border)] overflow-hidden">
                                    <div
                                      className="h-full"
                                      style={{ width: `${scorePct}%`, backgroundColor: meta.accent }}
                                    />
                                  </div>
                                  <span className="font-mono-num text-[10px] text-[var(--text-muted)] w-8 text-right">
                                    {scorePct}%
                                  </span>
                                </div>
                                <ArrowUpRight className="h-4 w-4 text-[var(--text-muted)] group-hover:text-[var(--signal)] transition-colors" />
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
