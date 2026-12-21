import { useEffect, useState } from 'react';
import { MessageSquare, Pencil, Trash2 } from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { formatRelativeTime } from '../lib/format';
import type { ChatScope, ConversationSummary } from '../types';
import { Button, ConfirmDialog, EmptyState, Modal, PageHeader, SkeletonRows } from '../components/ui/Primitives';

export function ChatHistoryPage({
  onResumeConversation,
  onToast,
}: {
  onResumeConversation: (id: string, scope: ChatScope) => void;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [scope, setScope] = useState('all');
  const [renaming, setRenaming] = useState<ConversationSummary | null>(null);
  const [title, setTitle] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<ConversationSummary | null>(null);

  const load = () => {
    setLoading(true);
    api
      .conversations(scope === 'all' ? undefined : scope)
      .then(setItems)
      .finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, [scope]);

  const saveRename = async () => {
    if (!renaming || !title.trim()) return;
    try {
      await api.renameConversation(renaming.conversation_id, title.trim());
      setRenaming(null);
      onToast('success', 'Conversation renamed.');
      load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Rename failed');
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteConversation(deleteTarget.conversation_id);
      setDeleteTarget(null);
      onToast('success', 'Conversation deleted.');
      load();
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Delete failed');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Knowledge Intelligence / History"
        title="Chat History"
        description="Persisted server-side conversations across Unified AI, Invoice Intelligence, and Knowledge RAG."
        actions={
          <div className="flex border border-[var(--border-strong)] p-0.5">
            {['all', 'unified', 'invoice', 'knowledge'].map((s) => (
              <button
                key={s}
                onClick={() => setScope(s)}
                className={`px-3 py-1 font-mono-num text-[10px] uppercase tracking-wider cursor-pointer ${
                  scope === s ? 'bg-[var(--accent)] text-[var(--accent-ink)]' : 'text-[var(--text-muted)]'
                }`}
              >
                {s}
              </button>
            ))}
          </div>
        }
      />

      {loading ? (
        <SkeletonRows count={5} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<MessageSquare className="h-10 w-10" />}
          title="No conversations yet"
          description="Start a thread in the AI Assistant or Ask Knowledge view to keep an auditable history."
        />
      ) : (
        <div className="border-t border-[var(--border)] divide-y divide-[var(--border)]">
          {items.map((c) => (
            <div key={c.conversation_id} className="flex items-center justify-between gap-4 py-4 hover:bg-[var(--surface-elevated)] px-2 -mx-2 transition-colors">
              <button
                onClick={() => onResumeConversation(c.conversation_id, (c.scope as ChatScope) || 'unified')}
                className="flex-1 text-left min-w-0 cursor-pointer"
              >
                <div className="flex items-center gap-2">
                  <span className="font-medium text-sm truncate">{c.title}</span>
                  <span className="font-mono-num text-[9px] uppercase tracking-wider border border-[var(--border-strong)] px-1.5 py-0.5 text-[var(--text-muted)]">
                    {c.scope}
                  </span>
                </div>
                <p className="mt-1 text-xs text-[var(--text-muted)] truncate">
                  {c.last_message_preview || 'Empty conversation'}
                </p>
                <div className="mt-1 font-mono-num text-[10px] text-[var(--text-muted)]">
                  {c.message_count} messages · updated {formatRelativeTime(c.updated_at)}
                </div>
              </button>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  onClick={() => { setRenaming(c); setTitle(c.title); }}
                  className="p-1.5 text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
                <button onClick={() => setDeleteTarget(c)} className="p-1.5 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal open={!!renaming} onClose={() => setRenaming(null)} title="Rename Conversation">
        <div className="space-y-4">
          <input value={title} onChange={(e) => setTitle(e.target.value)} className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm" />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={() => setRenaming(null)}>Cancel</Button>
            <Button variant="signal" size="sm" onClick={saveRename}>Save</Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Conversation"
        message={`Delete '${deleteTarget?.title}' and all of its messages permanently?`}
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
