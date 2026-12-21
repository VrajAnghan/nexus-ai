import { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowUpRight,
  Building2,
  Calendar,
  CheckCircle2,
  FileUp,
  Inbox,
  Loader2,
  Mail,
  MailPlus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatDate, formatRelativeTime } from '../lib/format';
import type { UserRole } from '../types';
import type { EmailAccountRecord, EmailRecord } from '../types/ecosystem';
import {
  Button,
  EmptyState,
  Modal,
  PageHeader,
  SkeletonRows,
} from '../components/ui/Primitives';

function statusBadgeStyle(status: string): { fg: string; bg: string } {
  if (status === 'replied') return { fg: 'var(--emerald)', bg: 'var(--emerald-soft)' };
  if (status === 'needs_reply' || status === 'unread') return { fg: 'var(--amber)', bg: 'var(--amber-soft)' };
  if (status === 'archived') return { fg: 'var(--text-muted)', bg: 'var(--bg-subtle)' };
  return { fg: 'var(--signal)', bg: 'var(--signal-soft)' };
}

export function EmailIntelligencePage({
  userRole: _userRole,
  onSelectInvoice,
  onToast,
}: {
  userRole: UserRole;
  onSelectInvoice: (id: number) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const emlInputRef = useRef<HTMLInputElement | null>(null);

  const [accounts, setAccounts] = useState<EmailAccountRecord[]>([]);
  const [emails, setEmails] = useState<EmailRecord[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [smtpConfigured, setSmtpConfigured] = useState<boolean | null>(null);

  // Filters
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  // Detail actions
  const [analyzing, setAnalyzing] = useState(false);
  const [draftInstruction, setDraftInstruction] = useState('');
  const [drafting, setDrafting] = useState(false);
  const [requestingSend, setRequestingSend] = useState(false);

  // Confirmation Modal for send
  const [sendConfirmation, setSendConfirmation] = useState<{
    confirmation_id: number;
    message: string;
    email: EmailRecord;
  } | null>(null);
  const [confirmingSend, setConfirmingSend] = useState(false);

  // Connect Account Modal
  const [showConnect, setShowConnect] = useState(false);
  const [connProvider, setConnProvider] = useState<'imap' | 'gmail' | 'outlook'>('imap');
  const [connEmail, setConnEmail] = useState('');
  const [connDisplay, setConnDisplay] = useState('');
  const [connHost, setConnHost] = useState('');
  const [connPort, setConnPort] = useState('993');
  const [connUsername, setConnUsername] = useState('');
  const [connAuthorized, setConnAuthorized] = useState(false);
  const [connecting, setConnecting] = useState(false);

  // Import Email / .eml Modal
  const [showImport, setShowImport] = useState(false);
  const [importTab, setImportTab] = useState<'eml' | 'manual'>('eml');
  const [uploadingEml, setUploadingEml] = useState(false);
  const [impSenderName, setImpSenderName] = useState('');
  const [impSenderEmail, setImpSenderEmail] = useState('');
  const [impRecipients, setImpRecipients] = useState('');
  const [impSubject, setImpSubject] = useState('');
  const [impBody, setImpBody] = useState('');
  const [impAccountId, setImpAccountId] = useState('');
  const [importing, setImporting] = useState(false);

  const loadEmails = async (keepSelection = true) => {
    setLoading(true);
    try {
      const [accRes, emailRes] = await Promise.all([
        ecoApi.emailAccounts(),
        ecoApi.emails({
          search: search.trim() || undefined,
          category: categoryFilter !== 'all' ? categoryFilter : undefined,
          status: statusFilter !== 'all' ? statusFilter : undefined,
        }),
      ]);
      setAccounts(accRes);
      setEmails(emailRes);
      if (emailRes.length > 0) {
        if (!keepSelection || !selectedId || !emailRes.some((m) => m.id === selectedId)) {
          setSelectedId(emailRes[0].id);
        }
      } else {
        setSelectedId(null);
      }
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed loading emails');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadEmails(true);
  }, [categoryFilter, statusFilter]);

  useEffect(() => {
    ecoApi
      .integrations()
      .then((list) => {
        const smtp = list.find((i) => i.provider.toLowerCase().includes('smtp'));
        setSmtpConfigured(smtp ? smtp.configured && smtp.is_enabled : false);
      })
      .catch(() => setSmtpConfigured(null));
  }, []);

  const selectedEmail = useMemo(
    () => emails.find((e) => e.id === selectedId) || null,
    [emails, selectedId],
  );

  const categories = useMemo(() => {
    const set = new Set<string>(['invoice', 'vendor', 'contract', 'approval', 'general']);
    emails.forEach((e) => {
      if (e.category) set.add(e.category);
    });
    return ['all', ...Array.from(set).sort()];
  }, [emails]);

  const handleAnalyze = async () => {
    if (!selectedEmail) return;
    setAnalyzing(true);
    try {
      const updated = await ecoApi.analyzeEmail(selectedEmail.id);
      setEmails((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
      onToast('success', 'Email analyzed and metadata extracted.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Email analysis failed');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleDraftReply = async () => {
    if (!selectedEmail) return;
    setDrafting(true);
    try {
      const updated = await ecoApi.draftEmailReply(selectedEmail.id, draftInstruction.trim() || undefined);
      setEmails((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
      setDraftInstruction('');
      onToast('success', 'AI reply draft generated.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Draft generation failed');
    } finally {
      setDrafting(false);
    }
  };

  const handleRequestSend = async () => {
    if (!selectedEmail) return;
    setRequestingSend(true);
    try {
      const res = await ecoApi.requestSendEmail(selectedEmail.id);
      if (res.requires_confirmation) {
        setSendConfirmation({
          confirmation_id: res.confirmation_id,
          message: res.message,
          email: selectedEmail,
        });
      } else {
        onToast('success', res.message);
        await loadEmails(true);
      }
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Could not prepare outbound send');
    } finally {
      setRequestingSend(false);
    }
  };

  const handleConfirmDecision = async (decision: 'confirm' | 'cancel') => {
    if (!sendConfirmation) return;
    setConfirmingSend(true);
    try {
      const res = await ecoApi.confirmSendEmail(sendConfirmation.confirmation_id, decision);
      onToast(decision === 'confirm' ? 'success' : 'info', res.message);
      setSendConfirmation(null);
      await loadEmails(true);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Confirmation action failed');
    } finally {
      setConfirmingSend(false);
    }
  };

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!connAuthorized) {
      onToast('error', 'Explicit account authorization is required.');
      return;
    }
    setConnecting(true);
    try {
      const created = await ecoApi.connectEmailAccount({
        provider: connProvider,
        email_address: connEmail.trim(),
        display_name: connDisplay.trim() || undefined,
        host: connProvider === 'imap' && connHost.trim() ? connHost.trim() : undefined,
        port: connProvider === 'imap' && connPort ? Number(connPort) : undefined,
        username: connUsername.trim() || undefined,
        authorized: true,
      });
      setAccounts((prev) => [created, ...prev]);
      setShowConnect(false);
      setConnEmail('');
      setConnDisplay('');
      setConnHost('');
      setConnUsername('');
      setConnAuthorized(false);
      onToast('success', `Authorized account ${created.email_address} connected.`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed connecting account');
    } finally {
      setConnecting(false);
    }
  };

  const handleEmlFile = async (file: File | null) => {
    if (!file) return;
    setUploadingEml(true);
    try {
      const created = await ecoApi.uploadEml(file);
      setEmails((prev) => [created, ...prev]);
      setSelectedId(created.id);
      setShowImport(false);
      onToast('success', `Imported "${created.subject}".`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : '.eml import failed');
    } finally {
      setUploadingEml(false);
      if (emlInputRef.current) emlInputRef.current.value = '';
    }
  };

  const handleManualImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!impSubject.trim() || !impBody.trim()) return;
    setImporting(true);
    try {
      const created = await ecoApi.importEmail({
        sender_name: impSenderName.trim() || undefined,
        sender_email: impSenderEmail.trim() || undefined,
        recipients: impRecipients
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        subject: impSubject.trim(),
        body_text: impBody.trim(),
        account_id: impAccountId ? Number(impAccountId) : undefined,
      });
      setEmails((prev) => [created, ...prev]);
      setSelectedId(created.id);
      setShowImport(false);
      setImpSenderName('');
      setImpSenderEmail('');
      setImpRecipients('');
      setImpSubject('');
      setImpBody('');
      onToast('success', `Imported email "${created.subject}".`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Manual import failed');
    } finally {
      setImporting(false);
    }
  };

  const extractedEntries = Object.entries(selectedEmail?.extracted || {}).filter(
    ([, v]) => v !== null && v !== undefined && v !== '',
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Communications / Inbox Intelligence"
        title="Email Intelligence"
        description="Analyze vendor threads, link invoices, draft AI replies, and confirm outbound dispatches with explicit human approval."
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={() => setShowConnect(true)}>
              <ShieldCheck className="h-3.5 w-3.5" /> Connect Account
            </Button>
            <Button variant="signal" size="sm" onClick={() => setShowImport(true)}>
              <MailPlus className="h-3.5 w-3.5" /> Import / .eml
            </Button>
          </>
        }
      />

      {/* Connected Accounts Strip */}
      <div className="flex flex-wrap items-center gap-4 border-y border-[var(--border)] py-3 text-xs">
        <span className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
          Authorized Accounts ({accounts.length})
        </span>
        {accounts.length === 0 ? (
          <span className="text-[var(--text-muted)]">
            No mailboxes connected yet — import `.eml` files or connect an authorized account.
          </span>
        ) : (
          accounts.map((a) => (
            <div
              key={a.id}
              className="inline-flex items-center gap-2 px-2.5 py-1 border border-[var(--border-strong)] bg-[var(--surface)]"
            >
              <span className="h-1.5 w-1.5 rounded-full bg-[var(--emerald)]" />
              <span className="font-mono-num text-[10px] uppercase text-[var(--signal)]">{a.provider}</span>
              <span className="text-[var(--text)]">{a.email_address}</span>
              <span className="font-mono-num text-[10px] text-[var(--text-muted)]">
                {a.last_synced_at ? `synced ${formatRelativeTime(a.last_synced_at)}` : a.status}
              </span>
            </div>
          ))
        )}
      </div>

      {/* Search & Filter Bar */}
      <div className="flex flex-col sm:flex-row gap-3">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void loadEmails(false);
          }}
          className="flex-1 flex gap-2"
        >
          <div className="relative flex-1">
            <Search className="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search subjects, senders, or body text…"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] pl-9 pr-3 py-2 text-sm"
            />
          </div>
          <Button type="submit" variant="secondary" size="sm">
            Search
          </Button>
        </form>
        <div className="flex items-center gap-2">
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase"
          >
            {categories.map((c) => (
              <option key={c} value={c}>
                {c === 'all' ? 'All Categories' : c}
              </option>
            ))}
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase"
          >
            <option value="all">All Status</option>
            <option value="unread">Unread</option>
            <option value="read">Read</option>
            <option value="needs_reply">Needs Reply</option>
            <option value="replied">Replied</option>
            <option value="archived">Archived</option>
          </select>
          <Button variant="ghost" size="sm" onClick={() => void loadEmails(true)} aria-label="Refresh emails">
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Split-Pane Inbox */}
      {loading ? (
        <SkeletonRows count={6} />
      ) : emails.length === 0 ? (
        <EmptyState
          icon={<Inbox className="h-7 w-7" />}
          title="No emails in intelligence inbox"
          description="Import an .eml message or paste an email thread to extract vendor metadata, invoice links, and AI reply drafts."
          action={
            <Button variant="signal" size="sm" onClick={() => setShowImport(true)}>
              <MailPlus className="h-3.5 w-3.5" /> Import Email / .eml
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 border border-[var(--border)] bg-[var(--surface)]/50 min-h-[620px]">
          {/* Thread List Left */}
          <div className="lg:col-span-5 xl:col-span-4 border-b lg:border-b-0 lg:border-r border-[var(--border)] max-h-[700px] overflow-y-auto divide-y divide-[var(--border)]">
            {emails.map((em) => {
              const active = em.id === selectedId;
              const st = statusBadgeStyle(em.status);
              return (
                <button
                  key={em.id}
                  type="button"
                  onClick={() => setSelectedId(em.id)}
                  className={`w-full text-left p-4 transition-colors cursor-pointer space-y-1.5 ${
                    active ? 'bg-[var(--surface-elevated)]' : 'hover:bg-[var(--surface)]'
                  }`}
                  style={{
                    borderLeft: active ? '2px solid var(--signal)' : '2px solid transparent',
                  }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-[var(--text)] truncate">
                      {em.sender_name || em.sender_email || 'Unknown Sender'}
                    </span>
                    <span className="font-mono-num text-[10px] text-[var(--text-muted)] shrink-0">
                      {formatRelativeTime(em.received_at)}
                    </span>
                  </div>
                  <div className="text-sm font-medium text-[var(--text)] truncate">{em.subject}</div>
                  <p className="text-xs text-[var(--text-muted)] line-clamp-2 leading-snug">{em.body_text}</p>
                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    <span
                      className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase tracking-wider"
                      style={{ backgroundColor: st.bg, color: st.fg }}
                    >
                      {em.status.replace(/_/g, ' ')}
                    </span>
                    <span className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase tracking-wider border border-[var(--border)] text-[var(--text-secondary)]">
                      {em.category}
                    </span>
                    {em.linked_invoice_id && (
                      <span className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase text-[var(--signal)]">
                        INV #{em.linked_invoice_id}
                      </span>
                    )}
                    {em.is_sent && (
                      <span className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase text-[var(--emerald)]">
                        Sent
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Detail & Composer Right */}
          <div className="lg:col-span-7 xl:col-span-8 flex flex-col">
            {!selectedEmail ? (
              <div className="flex-1 flex items-center justify-center p-12 text-sm text-[var(--text-muted)]">
                Select an email thread to inspect extracted intelligence.
              </div>
            ) : (
              <div className="p-6 space-y-6 overflow-y-auto max-h-[700px]">
                {/* Header */}
                <div className="space-y-3 border-b border-[var(--border)] pb-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                        style={{
                          backgroundColor: statusBadgeStyle(selectedEmail.status).bg,
                          color: statusBadgeStyle(selectedEmail.status).fg,
                        }}
                      >
                        {selectedEmail.status.replace(/_/g, ' ')}
                      </span>
                      <span className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider border border-[var(--border-strong)] text-[var(--text-secondary)]">
                        {selectedEmail.direction}
                      </span>
                      <span className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider border border-[var(--border)] text-[var(--iris)]">
                        {selectedEmail.category}
                      </span>
                      {selectedEmail.due_date && (
                        <span
                          className="inline-flex items-center gap-1 px-2 py-0.5 font-mono-num text-[10px] uppercase"
                          style={{ backgroundColor: 'var(--amber-soft)', color: 'var(--amber)' }}
                        >
                          <Calendar className="h-3 w-3" /> Due {formatDate(selectedEmail.due_date)}
                        </span>
                      )}
                      {selectedEmail.is_sent && (
                        <span
                          className="inline-flex items-center gap-1 px-2 py-0.5 font-mono-num text-[10px] uppercase"
                          style={{ backgroundColor: 'var(--emerald-soft)', color: 'var(--emerald)' }}
                        >
                          <CheckCircle2 className="h-3 w-3" /> Dispatched / Logged
                        </span>
                      )}
                    </div>
                    <Button variant="secondary" size="sm" onClick={() => void handleAnalyze()} disabled={analyzing}>
                      {analyzing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                      Analyze Email
                    </Button>
                  </div>

                  <h2 className="font-display text-2xl font-medium text-[var(--text)] leading-tight">
                    {selectedEmail.subject}
                  </h2>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1 text-xs text-[var(--text-secondary)]">
                    <div>
                      <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)] mr-2">From:</span>
                      {selectedEmail.sender_name ? `${selectedEmail.sender_name} ` : ''}
                      {selectedEmail.sender_email ? `<${selectedEmail.sender_email}>` : ''}
                    </div>
                    <div className="sm:text-right font-mono-num text-[11px] text-[var(--text-muted)]">
                      {formatDate(selectedEmail.received_at)} · THREAD {selectedEmail.thread_id.slice(0, 8)}
                    </div>
                    {selectedEmail.recipients && selectedEmail.recipients.length > 0 && (
                      <div className="sm:col-span-2">
                        <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)] mr-2">To:</span>
                        {selectedEmail.recipients.join(', ')}
                      </div>
                    )}
                  </div>

                  {/* Linked Entity Chips */}
                  {(selectedEmail.linked_invoice_id || selectedEmail.linked_vendor_id) && (
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      {selectedEmail.linked_invoice_id && (
                        <button
                          type="button"
                          onClick={() => onSelectInvoice(selectedEmail.linked_invoice_id!)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 border border-[var(--signal)]/40 font-mono-num text-[11px] uppercase tracking-wider text-[var(--signal)] cursor-pointer hover:opacity-85"
                          style={{ backgroundColor: 'var(--signal-soft)' }}
                        >
                          <Mail className="h-3 w-3" />
                          Linked Invoice #{selectedEmail.linked_invoice_id}
                          <ArrowUpRight className="h-3 w-3" />
                        </button>
                      )}
                      {selectedEmail.linked_vendor_id && (
                        <span
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 border border-[var(--border-strong)] font-mono-num text-[11px] uppercase tracking-wider text-[var(--text-secondary)]"
                        >
                          <Building2 className="h-3 w-3 text-[var(--iris)]" />
                          Vendor #{selectedEmail.linked_vendor_id}
                        </span>
                      )}
                    </div>
                  )}
                </div>

                {/* AI Summary */}
                {selectedEmail.ai_summary && (
                  <section className="border-l-2 border-[var(--iris)] pl-4 py-1 space-y-1.5">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--iris)]">
                      AI Summary
                    </div>
                    <div className="nexus-md text-sm text-[var(--text-secondary)]">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{selectedEmail.ai_summary}</ReactMarkdown>
                    </div>
                  </section>
                )}

                {/* Extracted Metadata */}
                {extractedEntries.length > 0 && (
                  <section className="space-y-2">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                      Extracted Metadata
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 border-t border-l border-[var(--border)]">
                      {extractedEntries.map(([k, v]) => (
                        <div key={k} className="p-2.5 border-r border-b border-[var(--border)] bg-[var(--bg)]/50">
                          <div className="font-mono-num text-[9px] uppercase tracking-wider text-[var(--text-muted)]">
                            {k.replace(/_/g, ' ')}
                          </div>
                          <div className="mt-0.5 text-xs text-[var(--text)] break-words">
                            {Array.isArray(v)
                              ? v.join(', ')
                              : typeof v === 'object'
                                ? JSON.stringify(v)
                                : String(v)}
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                {/* Email Body */}
                <section className="space-y-2">
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                    Message Body
                  </div>
                  <div className="border border-[var(--border)] bg-[var(--bg)] p-4 text-sm text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto">
                    {selectedEmail.body_text}
                  </div>
                </section>

                {/* Draft Reply Composer */}
                <section className="space-y-3 pt-4 border-t border-[var(--border)]">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--signal)]">
                      AI Draft Reply Composer
                    </div>
                    <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                      {smtpConfigured === true
                        ? 'SMTP Active · Live Dispatch Available'
                        : smtpConfigured === false
                          ? 'SMTP Unconfigured · Safe Outbound Draft Log'
                          : 'Requires Explicit Send Confirmation'}
                    </span>
                  </div>

                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      value={draftInstruction}
                      onChange={(e) => setDraftInstruction(e.target.value)}
                      placeholder="Optional tone/instruction (e.g. politely confirm receipt and request revised GST invoice)"
                      className="flex-1 bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                    />
                    <Button variant="secondary" size="sm" onClick={() => void handleDraftReply()} disabled={drafting}>
                      {drafting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                      {selectedEmail.draft_reply ? 'Regenerate Draft' : 'Generate Draft'}
                    </Button>
                  </div>

                  {selectedEmail.draft_reply && (
                    <div className="border border-[var(--signal)]/30 bg-[var(--surface-elevated)] p-4 space-y-4">
                      <div className="text-sm text-[var(--text)] whitespace-pre-wrap leading-relaxed">
                        {selectedEmail.draft_reply}
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-[var(--border)]">
                        <span className="text-[11px] text-[var(--text-muted)]">
                          Outbound actions always pause for explicit human confirmation.
                        </span>
                        <Button
                          variant="signal"
                          size="sm"
                          disabled={requestingSend || selectedEmail.is_sent}
                          onClick={() => void handleRequestSend()}
                        >
                          {requestingSend ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                          {selectedEmail.is_sent ? 'Already Dispatched' : 'Request Send Confirmation'}
                        </Button>
                      </div>
                    </div>
                  )}
                </section>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Authorized Account Connector Modal — ZERO plaintext password inputs */}
      <Modal
        open={showConnect}
        onClose={() => setShowConnect(false)}
        title="Connect Authorized Email Account"
      >
        <form onSubmit={handleConnect} className="space-y-4">
          <div
            className="flex items-start gap-2.5 p-3 border border-[var(--signal)]/30 text-xs text-[var(--text-secondary)]"
            style={{ backgroundColor: 'var(--signal-soft)' }}
          >
            <ShieldCheck className="h-4 w-4 text-[var(--signal)] shrink-0 mt-0.5" />
            <span>
              NEXUS AI never requests or stores plaintext email passwords in the browser or database. Server credentials for live IMAP/SMTP sync are configured strictly via environment variables.
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Provider
              </label>
              <select
                value={connProvider}
                onChange={(e) => setConnProvider(e.target.value as 'imap' | 'gmail' | 'outlook')}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm uppercase font-mono-num text-xs"
              >
                <option value="imap">IMAP</option>
                <option value="gmail">Gmail</option>
                <option value="outlook">Outlook</option>
              </select>
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Display Name
              </label>
              <input
                value={connDisplay}
                onChange={(e) => setConnDisplay(e.target.value)}
                placeholder="Finance AP Inbox"
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Email Address
            </label>
            <input
              type="email"
              required
              value={connEmail}
              onChange={(e) => setConnEmail(e.target.value)}
              placeholder="ap@company.com"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>

          {connProvider === 'imap' && (
            <div className="grid grid-cols-3 gap-3">
              <div className="col-span-2">
                <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  IMAP Host (optional)
                </label>
                <input
                  value={connHost}
                  onChange={(e) => setConnHost(e.target.value)}
                  placeholder="imap.company.com"
                  className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
                />
              </div>
              <div>
                <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Port
                </label>
                <input
                  type="number"
                  value={connPort}
                  onChange={(e) => setConnPort(e.target.value)}
                  className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Username / Alias (optional)
            </label>
            <input
              value={connUsername}
              onChange={(e) => setConnUsername(e.target.value)}
              placeholder="ap-service"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>

          <label className="flex items-start gap-2.5 p-3 border border-[var(--border-strong)] bg-[var(--bg)] text-xs text-[var(--text-secondary)] cursor-pointer">
            <input
              type="checkbox"
              checked={connAuthorized}
              onChange={(e) => setConnAuthorized(e.target.checked)}
              className="mt-0.5 accent-[var(--signal)]"
            />
            <span>
              I explicitly authorize NEXUS AI to register and process messages from this workspace email account. I understand no outbound email will ever be sent without per-message human confirmation.
            </span>
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowConnect(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="signal" size="sm" disabled={connecting || !connAuthorized}>
              {connecting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Connect Account
            </Button>
          </div>
        </form>
      </Modal>

      {/* Import Email / Upload .eml Modal */}
      <Modal
        open={showImport}
        onClose={() => setShowImport(false)}
        title="Import Email or Upload .eml"
        wide
      >
        <div className="space-y-5">
          <div className="flex gap-6 border-b border-[var(--border)]">
            {[
              { k: 'eml' as const, label: 'Upload .eml File' },
              { k: 'manual' as const, label: 'Paste / Manual Import' },
            ].map((t) => (
              <button
                key={t.k}
                type="button"
                onClick={() => setImportTab(t.k)}
                className={`pb-2.5 font-mono-num text-xs uppercase tracking-[0.14em] border-b-2 cursor-pointer transition-colors ${
                  importTab === t.k
                    ? 'border-[var(--signal)] text-[var(--text)]'
                    : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {importTab === 'eml' ? (
            <div className="border border-dashed border-[var(--border-strong)] p-10 text-center space-y-4">
              <FileUp className="h-8 w-8 mx-auto text-[var(--signal)]" />
              <div>
                <p className="font-display text-base font-medium text-[var(--text)]">
                  Drop or select a standard RFC-822 <span className="font-mono-num">.eml</span> file
                </p>
                <p className="mt-1 text-xs text-[var(--text-secondary)]">
                  Headers, sender, recipients, timestamp, and plain body text will be parsed directly into your workspace inbox.
                </p>
              </div>
              <input
                ref={emlInputRef}
                type="file"
                accept=".eml,message/rfc822"
                className="hidden"
                onChange={(e) => void handleEmlFile(e.target.files?.[0] || null)}
              />
              <Button
                variant="signal"
                size="sm"
                disabled={uploadingEml}
                onClick={() => emlInputRef.current?.click()}
              >
                {uploadingEml ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileUp className="h-3.5 w-3.5" />}
                {uploadingEml ? 'Importing…' : 'Choose .eml File'}
              </Button>
            </div>
          ) : (
            <form onSubmit={handleManualImport} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Sender Name
                  </label>
                  <input
                    value={impSenderName}
                    onChange={(e) => setImpSenderName(e.target.value)}
                    placeholder="Accounts Receivable"
                    className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Sender Email
                  </label>
                  <input
                    type="email"
                    value={impSenderEmail}
                    onChange={(e) => setImpSenderEmail(e.target.value)}
                    placeholder="billing@vendor.com"
                    className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Recipients (comma separated)
                  </label>
                  <input
                    value={impRecipients}
                    onChange={(e) => setImpRecipients(e.target.value)}
                    placeholder="finance@company.com"
                    className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Linked Account (optional)
                  </label>
                  <select
                    value={impAccountId}
                    onChange={(e) => setImpAccountId(e.target.value)}
                    className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                  >
                    <option value="">Standalone Import</option>
                    {accounts.map((a) => (
                      <option key={a.id} value={String(a.id)}>
                        {a.email_address} ({a.provider})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Subject
                </label>
                <input
                  required
                  value={impSubject}
                  onChange={(e) => setImpSubject(e.target.value)}
                  placeholder="Revised Invoice INV-2045 for October Services"
                  className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Body Text
                </label>
                <textarea
                  required
                  rows={6}
                  value={impBody}
                  onChange={(e) => setImpBody(e.target.value)}
                  placeholder="Paste full email content here…"
                  className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" size="sm" onClick={() => setShowImport(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="signal" size="sm" disabled={importing}>
                  {importing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Import Email
                </Button>
              </div>
            </form>
          )}
        </div>
      </Modal>

      {/* Explicit Send Confirmation Modal */}
      <Modal
        open={!!sendConfirmation}
        onClose={() => !confirmingSend && setSendConfirmation(null)}
        title="Confirm Outbound Email Action"
      >
        {sendConfirmation && (
          <div className="space-y-4">
            <div
              className="flex items-start gap-2.5 p-3.5 border border-[var(--amber)]/40 text-xs text-[var(--text)] leading-relaxed"
              style={{ backgroundColor: 'var(--amber-soft)' }}
            >
              <AlertTriangle className="h-4 w-4 text-[var(--amber)] shrink-0 mt-0.5" />
              <div>
                <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--amber)] mb-1">
                  {smtpConfigured === true ? 'Live SMTP Dispatch Mode' : 'Live SMTP vs. Authorized Outbound Draft Log'}
                </div>
                {smtpConfigured === true
                  ? 'SMTP is active and configured. Confirming will immediately transmit this reply to the external recipient over live SMTP.'
                  : 'If live SMTP is configured on the server, confirming dispatches this reply immediately. Otherwise, NEXUS AI safely records this confirmation as an authorized outbound draft log without sending externally.'}
              </div>
            </div>

            <p className="text-sm text-[var(--text-secondary)]">{sendConfirmation.message}</p>

            <div className="border border-[var(--border-strong)] bg-[var(--bg)] p-3.5 space-y-2 text-xs">
              <div>
                <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)] mr-2">To:</span>
                <span className="text-[var(--text)]">
                  {sendConfirmation.email.sender_email || sendConfirmation.email.recipients.join(', ') || '—'}
                </span>
              </div>
              <div>
                <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)] mr-2">Subject:</span>
                <span className="text-[var(--text)]">Re: {sendConfirmation.email.subject}</span>
              </div>
              <div className="pt-2 border-t border-[var(--border)] whitespace-pre-wrap text-[var(--text-secondary)] max-h-48 overflow-y-auto">
                {sendConfirmation.email.draft_reply}
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button
                variant="ghost"
                size="sm"
                disabled={confirmingSend}
                onClick={() => void handleConfirmDecision('cancel')}
              >
                Cancel Send
              </Button>
              <Button
                variant="signal"
                size="sm"
                disabled={confirmingSend}
                onClick={() => void handleConfirmDecision('confirm')}
              >
                {confirmingSend ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                Confirm & Dispatch
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
