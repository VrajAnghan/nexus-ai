import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Check,
  Copy,
  Database,
  FileText,
  Layers,
  Loader2,
  Plus,
  Send,
  ShieldAlert,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react';
import { api } from '../lib/api';
import { formatMoney } from '../lib/format';
import { NexusLogo } from './NexusLogo';
import type {
  ChatScope,
  CollectionRecord,
  ConfirmationCard,
  ConversationMessage,
  SourceCitation,
} from '../types';
import { Button, StatusPill } from './ui/Primitives';

const SUGGESTED_STARTERS: Record<ChatScope, string[]> = {
  unified: [
    'What is our total invoice spend and GST breakdown?',
    'Which invoices are currently pending approval?',
    'Summarize our uploaded knowledge documents.',
    'Compare policy guidelines with our recorded expenses.',
  ],
  invoice: [
    'How much did we spend in total across all invoices?',
    'Who are our top 5 vendors by spend?',
    'Show me invoices that need review.',
  ],
  knowledge: [
    'Summarize the key findings from our uploaded reports.',
    'What policy or compliance rules are mentioned in our documents?',
    'List all documents indexed in this workspace.',
  ],
};

function ModeBadge({ mode }: { mode?: string }) {
  if (!mode) return null;
  const map: Record<string, { label: string; color: string; bg: string }> = {
    database: { label: 'Verified Database', color: 'var(--emerald)', bg: 'var(--emerald-soft)' },
    documents: { label: 'Document Grounded', color: 'var(--signal)', bg: 'var(--signal-soft)' },
    hybrid: { label: 'Hybrid · DB + Docs', color: 'var(--iris)', bg: 'var(--iris-soft)' },
    action: { label: 'Action Workflow', color: 'var(--amber)', bg: 'var(--amber-soft)' },
    clarification: { label: 'Assistant', color: 'var(--text-muted)', bg: 'var(--surface-elevated)' },
  };
  const m = map[mode] || map.clarification;
  return (
    <span
      className="inline-flex items-center gap-1 px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
      style={{ color: m.color, backgroundColor: m.bg }}
    >
      {mode === 'database' ? <Database className="h-2.5 w-2.5" /> : mode === 'documents' ? <FileText className="h-2.5 w-2.5" /> : <Sparkles className="h-2.5 w-2.5" />}
      {m.label}
    </span>
  );
}

export function AssistantPanel({
  conversationId,
  initialScope = 'unified',
  collections = [],
  onConversationChange,
  onSelectCitation,
  onSelectInvoice,
  onToast,
  compact = false,
}: {
  conversationId: string | null;
  initialScope?: ChatScope;
  collections?: CollectionRecord[];
  onConversationChange?: (id: string | null, title?: string) => void;
  onSelectCitation: (c: SourceCitation) => void;
  onSelectInvoice: (invoiceId: number) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
  compact?: boolean;
}) {
  const [scope, setScope] = useState<ChatScope>(initialScope);
  const [selectedCols, setSelectedCols] = useState<number[]>([]);
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [pendingConf, setPendingConf] = useState<ConfirmationCard | null>(null);
  const [followups, setFollowups] = useState<string[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [activeTool, setActiveTool] = useState<string | null>(null);
  const [activeConvId, setActiveConvId] = useState<string | null>(conversationId);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setScope(initialScope);
  }, [initialScope]);

  useEffect(() => {
    setActiveConvId(conversationId);
    if (!conversationId) {
      setMessages([]);
      setPendingConf(null);
      setFollowups([]);
      return;
    }
    api
      .conversation(conversationId)
      .then((d) => {
        setMessages(d.messages || []);
        setPendingConf(d.pending_confirmation || null);
        if (d.scope) setScope(d.scope);
        setSelectedCols(d.collection_ids || []);
      })
      .catch(() => {
        setMessages([]);
      });
  }, [conversationId]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, busy, pendingConf, activeTool]);

  const sendMessage = async (textOverride?: string) => {
    const text = (textOverride ?? input).trim();
    if (!text || busy) return;
    setInput('');
    setBusy(true);
    setActiveTool('Routing query…');
    setFollowups([]);

    const tempUser: ConversationMessage = {
      id: -Date.now(),
      conversation_id: activeConvId || 'pending',
      role: 'user',
      content: text,
      sources: [],
      invoice_refs: [],
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, tempUser]);

    await api.assistantChatStream(
      {
        conversation_id: activeConvId || undefined,
        message: text,
        scope,
        collection_ids: selectedCols.length > 0 ? selectedCols : undefined,
      },
      {
        onStatus: (t) => setActiveTool(t),
        onToolStart: (tool) => setActiveTool(`Executing ${tool}…`),
        onToolDone: () => setActiveTool('Synthesizing verified response…'),
        onResult: (res) => {
          setActiveConvId(res.conversation_id);
          onConversationChange?.(res.conversation_id, res.title);
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now(),
              conversation_id: res.conversation_id,
              role: 'assistant',
              content: res.response,
              tool_calls: res.tools_used.map((name) => ({ name })),
              sources: res.sources || [],
              invoice_refs: res.invoice_refs || [],
              verification_mode: res.verification_mode,
              created_at: new Date().toISOString(),
            },
          ]);
          setPendingConf(res.pending_confirmation || null);
          setFollowups(res.suggested_followups || []);
          setBusy(false);
          setActiveTool(null);
        },
        onError: (msg) => {
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now(),
              conversation_id: activeConvId || 'err',
              role: 'assistant',
              content: `**Error:** ${msg}`,
              sources: [],
              invoice_refs: [],
              created_at: new Date().toISOString(),
            },
          ]);
          setBusy(false);
          setActiveTool(null);
          onToast('error', msg);
        },
      },
    );
  };

  const resolveCard = async (decision: 'confirm' | 'cancel') => {
    if (!pendingConf) return;
    setBusy(true);
    try {
      const res = await api.resolveConfirmation(pendingConf.confirmation_id, decision);
      setPendingConf(null);
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          conversation_id: activeConvId || '',
          role: 'assistant',
          content: res.message,
          sources: [],
          invoice_refs: [],
          verification_mode: 'action',
          created_at: new Date().toISOString(),
        },
      ]);
      onToast(res.success ? 'success' : 'error', res.message);
    } catch {
      onToast('error', 'Failed to resolve confirmation.');
    } finally {
      setBusy(false);
    }
  };

  const copyMsg = (m: ConversationMessage) => {
    navigator.clipboard.writeText(m.content).then(() => {
      setCopiedId(m.id);
      setTimeout(() => setCopiedId(null), 1500);
    });
  };

  const sendFeedback = async (m: ConversationMessage, fb: 'up' | 'down') => {
    if (m.id < 0) return;
    setMessages((prev) => prev.map((x) => (x.id === m.id ? { ...x, feedback: fb } : x)));
    try {
      await api.messageFeedback(m.id, fb);
    } catch {
      // ignore on ephemeral local id
    }
  };

  const toggleCol = (id: number) => {
    setSelectedCols((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  return (
    <div className="flex h-full flex-col min-h-0 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] overflow-hidden">
      {/* Scope Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-4 py-3 bg-[var(--surface)]">
        <div className="flex items-center gap-1 rounded-full bg-[var(--bg-subtle)] border border-[var(--border)] p-1">
          {(['unified', 'invoice', 'knowledge'] as ChatScope[]).map((s) => (
            <button
              key={s}
              onClick={() => setScope(s)}
              className={`px-3.5 py-1 rounded-full text-xs font-medium capitalize cursor-pointer transition-all ${
                scope === s
                  ? 'bg-[var(--accent)] text-[var(--accent-ink)] shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text)]'
              }`}
            >
              {s === 'unified' ? 'All' : s === 'invoice' ? 'Invoices' : 'Documents'}
            </button>
          ))}
        </div>

        <button
          onClick={() => {
            setActiveConvId(null);
            setMessages([]);
            setPendingConf(null);
            setFollowups([]);
            onConversationChange?.(null);
          }}
          className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
        >
          <Plus className="h-3.5 w-3.5" /> New Thread
        </button>
      </div>

      {/* Collection Scope Chips */}
      {scope !== 'invoice' && collections.length > 0 && (
        <div className="flex items-center gap-2 overflow-x-auto border-b border-[var(--border)] px-4 py-2.5 text-xs bg-[var(--surface)]/50">
          <Layers className="h-3.5 w-3.5 text-[var(--text-muted)] shrink-0" />
          <span className="text-xs font-medium text-[var(--text-muted)] shrink-0">Scope:</span>
          {collections.map((c) => {
            const active = selectedCols.includes(c.id);
            return (
              <button
                key={c.id}
                onClick={() => toggleCol(c.id)}
                className={`px-3 py-1 rounded-full border text-xs font-medium shrink-0 cursor-pointer transition-colors ${
                  active
                    ? 'border-[#4338CA]/30 bg-[#4338CA]/10 text-[#4338CA]'
                    : 'border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]'
                }`}
              >
                {c.name}
              </button>
            );
          })}
          {selectedCols.length > 0 && (
            <button onClick={() => setSelectedCols([])} className="text-xs text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer ml-1">
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      )}

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 sm:px-6 py-6 space-y-6">
        {messages.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-center max-w-lg mx-auto py-8">
            <div className="h-12 w-12 rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-sm flex items-center justify-center mb-4">
              <NexusLogo className="h-6 w-6 text-[var(--text)]" />
            </div>
            <h3 className="font-display text-2xl font-semibold tracking-tight">
              {scope === 'knowledge' ? 'Ask your Knowledge Base' : scope === 'invoice' ? 'Invoice Intelligence AI' : 'Unified NEXUS Assistant'}
            </h3>
            <p className="mt-2 text-sm text-[var(--text-secondary)] leading-relaxed">
              Every financial total is calculated deterministically from SQLite. Every document answer cites exact retrieved passages. Sensitive actions always ask for confirmation first.
            </p>
            <div className={`mt-7 grid gap-2.5 w-full ${compact ? 'grid-cols-1' : 'sm:grid-cols-2'}`}>
              {SUGGESTED_STARTERS[scope].map((s) => (
                <button
                  key={s}
                  onClick={() => sendMessage(s)}
                  className="text-left rounded-lg border border-[var(--border)] hover:border-[var(--border-strong)] bg-[var(--surface)] px-3.5 py-2.5 text-xs text-[var(--text-secondary)] hover:text-[var(--text)] transition-colors cursor-pointer"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
              {m.role === 'user' ? (
                <div className="max-w-[85%] bg-[var(--accent)] text-[var(--accent-ink)] px-4 py-2.5 text-sm leading-relaxed">
                  {m.content}
                </div>
              ) : (
                <div className="w-full max-w-3xl space-y-2.5 border-l-2 border-[var(--border-strong)] pl-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                      NEXUS
                    </span>
                    <ModeBadge mode={m.verification_mode} />
                    {m.tool_calls && m.tool_calls.length > 0 && (
                      <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                        tools: {m.tool_calls.map((t) => t.name).join(', ')}
                      </span>
                    )}
                  </div>

                  <div className="nexus-md text-sm text-[var(--text)] leading-relaxed">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                  </div>

                  {/* Invoice Refs */}
                  {m.invoice_refs && m.invoice_refs.length > 0 && (
                    <div className="pt-1 flex flex-wrap gap-1.5">
                      {m.invoice_refs.map((inv) => (
                        <button
                          key={inv.id}
                          onClick={() => onSelectInvoice(inv.id)}
                          className="inline-flex items-center gap-2 border border-[var(--border-strong)] hover:border-[var(--emerald)] bg-[var(--surface)] px-2.5 py-1 text-[11px] font-mono-num cursor-pointer transition-colors"
                        >
                          <Database className="h-3 w-3 text-[var(--emerald)]" />
                          <span>#{inv.id} {inv.invoice_number || ''}</span>
                          <span className="text-[var(--text-muted)]">{formatMoney(inv.total_amount)}</span>
                          <StatusPill status={inv.status} className="py-0 text-[9px]" />
                        </button>
                      ))}
                    </div>
                  )}

                  {/* Clickable Document Citations */}
                  {m.sources && m.sources.length > 0 && (
                    <div className="pt-1 flex flex-wrap gap-1.5">
                      {m.sources.map((src, i) => (
                        <button
                          key={`${src.document_id}_${i}`}
                          onClick={() => onSelectCitation(src)}
                          className="inline-flex items-center gap-1.5 border border-[var(--signal)]/30 bg-[var(--signal-soft)] px-2.5 py-1 text-[11px] font-mono-num text-[var(--signal)] hover:opacity-85 cursor-pointer"
                        >
                          <FileText className="h-3 w-3" />
                          <span className="max-w-[200px] truncate">{src.document_name}</span>
                          {src.page && <span className="opacity-75">p.{src.page}</span>}
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="flex items-center gap-1 pt-0.5 text-[var(--text-muted)]">
                    <button onClick={() => copyMsg(m)} className="p-1 hover:text-[var(--text)] cursor-pointer" title="Copy response">
                      {copiedId === m.id ? <Check className="h-3.5 w-3.5 text-[var(--emerald)]" /> : <Copy className="h-3.5 w-3.5" />}
                    </button>
                    {m.id > 0 && (
                      <>
                        <button
                          onClick={() => sendFeedback(m, 'up')}
                          className={`p-1 hover:text-[var(--emerald)] cursor-pointer ${m.feedback === 'up' ? 'text-[var(--emerald)]' : ''}`}
                          title="Helpful"
                        >
                          <ThumbsUp className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => sendFeedback(m, 'down')}
                          className={`p-1 hover:text-[var(--rose)] cursor-pointer ${m.feedback === 'down' ? 'text-[var(--rose)]' : ''}`}
                          title="Needs improvement"
                        >
                          <ThumbsDown className="h-3.5 w-3.5" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>
          ))
        )}

        {/* Active tool telemetry */}
        {busy && (
          <div className="flex items-center gap-2.5 text-xs font-medium text-[#4338CA]">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            <span>{activeTool || 'Thinking…'}</span>
          </div>
        )}

        {/* Interactive Confirmation Card */}
        {pendingConf && (
          <div className="max-w-xl rounded-xl border border-[var(--amber)]/40 bg-[var(--amber-soft)] p-4 space-y-3">
            <div className="flex items-center gap-2 text-xs font-semibold text-[var(--amber)]">
              <ShieldAlert className="h-4 w-4" /> Confirmation Required
            </div>
            <p className="text-sm text-[var(--text)]">
              Execute <strong>{pendingConf.action.replace('_', ' ')}</strong> on <strong>{pendingConf.target_label}</strong>?
              {pendingConf.reason && <span className="block mt-1 text-xs text-[var(--text-secondary)]">Reason: {pendingConf.reason}</span>}
            </p>
            <div className="flex gap-2">
              <Button size="sm" variant="signal" onClick={() => resolveCard('confirm')} disabled={busy}>
                <Check className="h-3.5 w-3.5" /> Confirm Action
              </Button>
              <Button size="sm" variant="secondary" onClick={() => resolveCard('cancel')} disabled={busy}>
                Cancel
              </Button>
            </div>
          </div>
        )}

        {/* Followups */}
        {!busy && followups.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-2">
            {followups.map((f) => (
              <button
                key={f}
                onClick={() => sendMessage(f)}
                className="border border-[var(--border)] hover:border-[var(--signal)] px-2.5 py-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer transition-colors"
              >
                {f}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage();
        }}
        className="border-t border-[var(--border)] p-3 sm:p-4 bg-[var(--surface)]"
      >
        <div className="flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] px-3.5 py-2 shadow-sm focus-within:border-[var(--border-strong)]">
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
              }
            }}
            placeholder={
              scope === 'knowledge'
                ? 'Ask a question grounded in your documents…'
                : scope === 'invoice'
                ? 'Query spending, GST totals, or review pending invoices…'
                : 'Ask across invoices & knowledge documents…'
            }
            className="flex-1 resize-none border-0 bg-transparent text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] outline-none ring-0 focus:outline-none focus:ring-0 focus:border-0 max-h-32 py-1"
          />
          <Button type="submit" variant="primary" size="sm" disabled={busy || !input.trim()} className="rounded-lg">
            <Send className="h-3.5 w-3.5" />
          </Button>
        </div>
      </form>
    </div>
  );
}
