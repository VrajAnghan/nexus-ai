import { useCallback, useEffect, useRef, useState } from 'react';
import { FileText, History, Loader2, MessageSquare, Plus, Trash2, Upload } from 'lucide-react';
import { AssistantPanel } from '../components/AssistantPanel';
import { Button } from '../components/ui/Primitives';
import { api, ApiError } from '../lib/api';
import { formatRelativeTime } from '../lib/format';
import type {
  ChatScope,
  CollectionRecord,
  ConversationSummary,
  NavRoute,
  SourceCitation,
} from '../types';

export function UnifiedAssistantPage({
  conversationId,
  initialScope,
  collections,
  onConversationChange,
  onSelectCitation,
  onSelectInvoice,
  onNavigate,
  onDocumentsUploaded,
  onToast,
}: {
  conversationId: string | null;
  initialScope: ChatScope;
  collections: CollectionRecord[];
  onConversationChange: (id: string | null) => void;
  onSelectCitation: (citation: SourceCitation) => void;
  onSelectInvoice: (id: number) => void;
  onNavigate: (route: NavRoute) => void;
  onDocumentsUploaded: () => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [uploading, setUploading] = useState(false);

  const loadConversations = useCallback(async () => {
    try {
      const list = await api.conversations();
      setConversations(list);
    } catch {
      // ignore silently if empty
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    void loadConversations();
  }, [loadConversations, conversationId]);

  const handleUploadFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    try {
      const res = await api.uploadDocuments(Array.from(files));
      onDocumentsUploaded();
      onToast('success', `Uploaded & indexed ${res.results.length} document(s) for AI Assistant.`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Document upload failed.');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleDeleteConv = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    try {
      await api.deleteConversation(id);
      setConversations((prev) => prev.filter((c) => c.conversation_id !== id));
      if (conversationId === id) onConversationChange(null);
      onToast('info', 'Conversation deleted.');
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Delete failed.');
    }
  };

  return (
    <div className="flex-1 min-h-0 h-full grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
      {/* Left Sidebar: Chat History + Quick Document Upload */}
      <aside className="lg:col-span-3 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-4 flex flex-col gap-4 min-h-0">
        <div className="flex items-center gap-2">
          <Button
            variant="primary"
            size="sm"
            className="flex-1"
            onClick={() => onConversationChange(null)}
          >
            <Plus className="h-3.5 w-3.5" /> New Chat
          </Button>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.docx,.txt,.csv,.xlsx"
            className="hidden"
            onChange={(e) => handleUploadFiles(e.target.files)}
          />
          <Button
            variant="secondary"
            size="sm"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            title="Upload knowledge documents"
          >
            {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
            Docs
          </Button>
        </div>

        <button
          type="button"
          onClick={() => onNavigate('documents')}
          className="w-full flex items-center justify-between rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--text-secondary)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
        >
          <span className="inline-flex items-center gap-2">
            <FileText className="h-3.5 w-3.5" /> Manage Documents
          </span>
          <span>&rarr;</span>
        </button>

        <div className="pt-2 border-t border-[var(--border)] flex-1 min-h-0 flex flex-col">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-2.5">
            <History className="h-3.5 w-3.5" /> Chat History
          </div>

          {loadingList ? (
            <p className="text-xs text-[var(--text-muted)] py-2">Loading history...</p>
          ) : conversations.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)] py-2">
              No previous chats yet. Start a conversation!
            </p>
          ) : (
            <div className="space-y-1 flex-1 overflow-y-auto pr-0.5">
              {conversations.slice(0, 20).map((c) => {
                const active = c.conversation_id === conversationId;
                return (
                  <div
                    key={c.conversation_id}
                    onClick={() => onConversationChange(c.conversation_id)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') onConversationChange(c.conversation_id);
                    }}
                    className={`group flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition-colors cursor-pointer ${
                      active
                        ? 'bg-[var(--bg-subtle)] font-medium text-[var(--text)] border border-[var(--border)]'
                        : 'text-[var(--text-secondary)] hover:bg-[var(--surface)] hover:text-[var(--text)] border border-transparent'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <MessageSquare className="h-3 w-3 shrink-0 text-[var(--text-muted)]" />
                        <span className="truncate">{c.title || 'Untitled chat'}</span>
                      </div>
                      <div className="mt-0.5 pl-4.5 font-mono-num text-[10px] text-[var(--text-muted)]">
                        {formatRelativeTime(c.updated_at)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => handleDeleteConv(e, c.conversation_id)}
                      className="opacity-0 group-hover:opacity-100 p-1 rounded text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer"
                      aria-label="Delete conversation"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </aside>

      {/* Main Unified AI Assistant */}
      <div className="lg:col-span-9 h-full min-h-0 flex flex-col">
        <AssistantPanel
          conversationId={conversationId}
          initialScope={initialScope}
          collections={collections}
          onConversationChange={(id) => {
            onConversationChange(id);
            void loadConversations();
          }}
          onSelectCitation={onSelectCitation}
          onSelectInvoice={onSelectInvoice}
          onToast={onToast}
        />
      </div>
    </div>
  );
}
