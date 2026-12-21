import { useEffect, useState } from 'react';
import { ArrowRight, Library, Receipt, Sparkles } from 'lucide-react';
import { SkeletonRows } from '../components/ui/Primitives';
import { api } from '../lib/api';
import { formatMoney, formatRelativeTime } from '../lib/format';
import type { ChatScope, ConversationSummary, NavRoute, OverviewData } from '../types';

export function HomePage({
  workspaceName,
  userName,
  onNavigate,
  onSelectInvoice,
  onOpenAssistant,
  onResumeConversation,
}: {
  workspaceName: string;
  userName?: string;
  onNavigate: (r: NavRoute) => void;
  onSelectInvoice: (id: number) => void;
  onOpenAssistant: () => void;
  onResumeConversation: (id: string, scope: ChatScope) => void;
}) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [recentConv, setRecentConv] = useState<ConversationSummary | null>(null);
  const [quickPrompt, setQuickPrompt] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      api.overview(),
      api.conversations().catch(() => []),
    ])
      .then(([ov, convs]) => {
        setData(ov);
        if (convs.length > 0) setRecentConv(convs[0]);
      })
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return <SkeletonRows count={6} />;
  }
  if (!data) {
    return <div className="text-sm text-[var(--rose)]">Failed to load workspace home.</div>;
  }

  const firstName = userName?.trim().split(/\s+/)[0];
  const hour = new Date().getHours();
  const salutation = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';

  const latestInvoice = data.recent_invoices[0] ?? null;
  const latestDoc = data.recent_documents[0] ?? null;
  const verifiedRate =
    data.total_invoices > 0 ? Math.round((data.approved_invoices / data.total_invoices) * 1000) / 10 : 0;

  const handleQuickAsk = (e: React.FormEvent) => {
    e.preventDefault();
    onOpenAssistant();
  };

  return (
    <div className="max-w-6xl mx-auto py-4 flex flex-col gap-12">
      {/* Personalised, Calm Welcome Header */}
      <section className="flex flex-col gap-3 max-w-3xl">
        <div className="inline-flex items-center gap-2 text-xs font-medium text-[var(--text-secondary)]">
          <span className="w-2 h-2 rounded-full bg-[var(--emerald)] inline-block" />
          <span>{workspaceName} · Welcome back, your workspace is ready</span>
        </div>
        <h1 className="font-display text-4xl sm:text-5xl font-semibold tracking-[-0.03em] leading-[1.1] text-[var(--text)]">
          {salutation}
          {firstName ? `, ${firstName}` : ''}. Welcome back to your workspace.
        </h1>
        <p className="font-editorial text-lg text-[var(--text-secondary)]">
          What would you like to explore today?
        </p>
      </section>

      {/* Three Primary Destinations (Ask Nexus prominent & inviting) */}
      <section aria-label="Primary destinations" className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Prominent Entry Point: Ask Nexus */}
        <div className="lg:col-span-6 rounded-lg bg-[#141414] text-[#FAF9F6] p-8 flex flex-col justify-between gap-8">
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-2 text-xs font-medium text-[#B8B5AE]">
                <Sparkles className="h-4 w-4 text-[#D97706]" />
                <span>Unified AI Assistant</span>
              </span>
              <button
                onClick={onOpenAssistant}
                className="text-xs font-medium text-[#B8B5AE] hover:text-[#FAF9F6] cursor-pointer"
              >
                Open full assistant →
              </button>
            </div>
            <h2 className="font-display text-3xl font-semibold tracking-tight text-[#FAF9F6]">Ask Nexus</h2>
            <p className="text-sm text-[#B8B5AE] leading-relaxed">
              Ask questions and get verified answers across your invoices, GST records, and indexed knowledge documents.
            </p>
          </div>

          <form onSubmit={handleQuickAsk} className="flex flex-col gap-3">
            <label htmlFor="quick-ask" className="sr-only">
              Ask Nexus a question
            </label>
            <div className="flex items-center gap-2 rounded-md bg-white/10 border border-white/20 px-4 py-2.5">
              <input
                id="quick-ask"
                type="text"
                value={quickPrompt}
                onChange={(e) => setQuickPrompt(e.target.value)}
                placeholder="e.g. How much did we spend on stationery in November?"
                className="w-full border-0 bg-transparent p-0 text-sm text-[#FAF9F6] placeholder:text-[#9C9A94] focus:outline-none"
              />
              <button
                type="submit"
                aria-label="Ask Nexus"
                className="shrink-0 w-9 h-9 rounded-md bg-[#FAF9F6] text-[#141414] inline-flex items-center justify-center hover:opacity-90 cursor-pointer"
              >
                <ArrowRight className="h-4 w-4" />
              </button>
            </div>
            {recentConv && (
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => onResumeConversation(recentConv.conversation_id, recentConv.scope as ChatScope)}
                  className="rounded-full border border-white/25 px-3 py-1 text-xs text-[#B8B5AE] hover:text-[#FAF9F6] cursor-pointer"
                >
                  Continue: {recentConv.title}
                </button>
              </div>
            )}
          </form>
        </div>

        {/* Entry Point 2: Invoices */}
        <button
          onClick={() => onNavigate('invoices')}
          className="lg:col-span-3 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] p-8 flex flex-col justify-between gap-8 text-left hover:border-[var(--accent)] transition-colors cursor-pointer"
        >
          <div className="flex flex-col gap-3">
            <Receipt className="h-6 w-6 text-[var(--text)]" />
            <h2 className="font-display text-2xl font-semibold tracking-tight text-[var(--text)]">Invoices</h2>
            <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
              Review, organise and understand your business invoices.
            </p>
          </div>
          <div className="pt-4 border-t border-[var(--border)] flex items-center justify-between text-xs font-medium text-[var(--text)]">
            <span className="tabular-nums">{data.pending_reviews} awaiting review</span>
            <ArrowRight className="h-4 w-4" />
          </div>
        </button>

        {/* Entry Point 3: Knowledge */}
        <button
          onClick={() => onNavigate('documents')}
          className="lg:col-span-3 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border)] p-8 flex flex-col justify-between gap-8 text-left hover:border-[var(--accent)] transition-colors cursor-pointer"
        >
          <div className="flex flex-col gap-3">
            <Library className="h-6 w-6 text-[var(--iris)]" />
            <h2 className="font-display text-2xl font-semibold tracking-tight text-[var(--text)]">Knowledge</h2>
            <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
              Explore the policies and documents your business already knows.
            </p>
          </div>
          <div className="pt-4 border-t border-[var(--border)] flex items-center justify-between text-xs font-medium text-[var(--text)]">
            <span className="tabular-nums">{data.total_documents} documents</span>
            <ArrowRight className="h-4 w-4" />
          </div>
        </button>
      </section>

      {/* Returning-User Continuity: Continue Where You Left Off */}
      <section aria-label="Continue where you left off" className="flex flex-col gap-5 pt-4 border-t border-[var(--border)]">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-lg font-semibold text-[var(--text)]">Continue where you left off</h2>
          <button
            onClick={() => onNavigate('overview')}
            className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
          >
            Full executive overview →
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <button
            onClick={() => (latestInvoice ? onSelectInvoice(latestInvoice.id) : onNavigate('invoice-upload'))}
            className="rounded-lg bg-[var(--surface)] border border-[var(--border)] p-5 hover:border-[var(--border-strong)] transition-colors flex flex-col gap-1.5 text-left cursor-pointer"
          >
            <span className="text-xs text-[var(--text-muted)]">Recently viewed invoice</span>
            {latestInvoice ? (
              <>
                <span className="font-display text-sm font-semibold text-[var(--text)] truncate">
                  {latestInvoice.invoice_number || `#${latestInvoice.id}`} · {latestInvoice.vendor_name || 'Unknown Vendor'}
                </span>
                <span className="text-xs text-[var(--text-secondary)] tabular-nums">
                  {formatMoney(latestInvoice.total_amount, data.currency)} · {latestInvoice.status}
                </span>
              </>
            ) : (
              <>
                <span className="font-display text-sm font-semibold text-[var(--text)]">Upload first invoice</span>
                <span className="text-xs text-[var(--text-secondary)]">Start Gemini GST extraction</span>
              </>
            )}
          </button>

          <button
            onClick={() => onNavigate('documents')}
            className="rounded-lg bg-[var(--surface)] border border-[var(--border)] p-5 hover:border-[var(--border-strong)] transition-colors flex flex-col gap-1.5 text-left cursor-pointer"
          >
            <span className="text-xs text-[var(--text-muted)]">Recently accessed document</span>
            {latestDoc ? (
              <>
                <span className="font-display text-sm font-semibold text-[var(--text)] truncate">{latestDoc.filename}</span>
                <span className="text-xs text-[var(--text-secondary)] tabular-nums">
                  {latestDoc.file_type.toUpperCase()} · {latestDoc.chunks_count} chunks
                </span>
              </>
            ) : (
              <>
                <span className="font-display text-sm font-semibold text-[var(--text)]">Add knowledge document</span>
                <span className="text-xs text-[var(--text-secondary)]">Index PDFs, DOCX, or CSVs</span>
              </>
            )}
          </button>

          <button
            onClick={() =>
              recentConv ? onResumeConversation(recentConv.conversation_id, recentConv.scope as ChatScope) : onOpenAssistant()
            }
            className="rounded-lg bg-[var(--surface)] border border-[var(--border)] p-5 hover:border-[var(--border-strong)] transition-colors flex flex-col gap-1.5 text-left cursor-pointer"
          >
            <span className="text-xs text-[var(--text-muted)]">Previous conversation</span>
            {recentConv ? (
              <>
                <span className="font-display text-sm font-semibold text-[var(--text)] truncate">{recentConv.title}</span>
                <span className="text-xs text-[var(--text-secondary)] tabular-nums">
                  {recentConv.message_count} messages · {recentConv.scope}
                </span>
              </>
            ) : (
              <>
                <span className="font-display text-sm font-semibold text-[var(--text)]">Start a conversation</span>
                <span className="text-xs text-[var(--text-secondary)]">Ask across invoices &amp; docs</span>
              </>
            )}
          </button>
        </div>
      </section>

      {/* Compact Workspace Summary */}
      <section aria-label="Compact workspace summary" className="grid grid-cols-1 lg:grid-cols-12 gap-10 pt-8 border-t border-[var(--border)]">
        <div className="lg:col-span-5 flex flex-col gap-6">
          <h2 className="font-display text-lg font-semibold text-[var(--text)]">At a glance</h2>
          <div className="grid grid-cols-2 gap-6">
            <div>
              <span className="block text-xs text-[var(--text-secondary)]">Invoice volume</span>
              <span className="font-display text-xl font-semibold text-[var(--text)] tabular-nums">
                {formatMoney(data.total_invoice_value, data.currency)}
              </span>
            </div>
            <div>
              <span className="block text-xs text-[var(--text-secondary)]">Approved rate</span>
              <span className="font-display text-xl font-semibold text-[var(--emerald)] tabular-nums">
                {verifiedRate}%
              </span>
            </div>
            <div>
              <span className="block text-xs text-[var(--text-secondary)]">Pending approvals</span>
              <span className="font-display text-xl font-semibold text-[var(--signal)] tabular-nums">
                {data.pending_reviews}
              </span>
            </div>
            <div>
              <span className="block text-xs text-[var(--text-secondary)]">Active collections</span>
              <span className="font-display text-xl font-semibold text-[var(--text)] tabular-nums">
                {data.total_collections}
              </span>
            </div>
          </div>
        </div>

        <div className="lg:col-span-7 flex flex-col gap-4">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-lg font-semibold text-[var(--text)]">Recent activity</h2>
            <button
              onClick={() => onNavigate('activity')}
              className="text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text)] cursor-pointer"
            >
              Full log →
            </button>
          </div>
          <div className="divide-y divide-[var(--border)] border-y border-[var(--border)]">
            {data.recent_activity.length === 0 ? (
              <div className="py-5 text-xs text-[var(--text-muted)]">
                Activity events will appear here as your team works.
              </div>
            ) : (
              data.recent_activity.slice(0, 4).map((ev) => (
                <div key={ev.id} className="py-3.5 flex items-center justify-between gap-4 text-xs">
                  <span className="text-[var(--text)]">{ev.summary}</span>
                  <span className="text-[var(--text-muted)] shrink-0 tabular-nums">
                    {formatRelativeTime(ev.created_at)}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
