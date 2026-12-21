import { useEffect, useState } from 'react';
import { FolderPlus, Trash2 } from 'lucide-react';
import { api, ApiError } from '../lib/api';
import { roleRank } from '../lib/format';
import type { CollectionRecord, UserRole } from '../types';
import { Button, ConfirmDialog, Modal, PageHeader } from '../components/ui/Primitives';

const COLORS = ['#38BDF8', '#818CF8', '#10B981', '#F59E0B', '#F43F5E', '#A78BFA'];

export function CollectionsPage({
  userRole,
  onToast,
}: {
  userRole: UserRole;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [cols, setCols] = useState<CollectionRecord[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [color, setColor] = useState(COLORS[0]);
  const [deleteTarget, setDeleteTarget] = useState<CollectionRecord | null>(null);
  const canManage = roleRank(userRole) >= 2;

  const load = () => {
    api.collections().then(setCols).catch(() => {});
  };
  useEffect(() => { load(); }, []);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createCollection({ name, description: desc, color });
      setName('');
      setDesc('');
      setShowCreate(false);
      onToast('success', 'Collection created.');
      load();
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Create failed');
    }
  };

  const remove = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteCollection(deleteTarget.id);
      onToast('success', `Deleted '${deleteTarget.name}'.`);
      setDeleteTarget(null);
      load();
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Delete failed');
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Knowledge Intelligence / Organization"
        title="Collections"
        description="Group company policies, HR handbooks, legal contracts, or technical specs into scoped RAG retrieval namespaces."
        actions={
          <Button variant="signal" size="sm" onClick={() => setShowCreate(true)}>
            <FolderPlus className="h-3.5 w-3.5" /> New Collection
          </Button>
        }
      />

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 border-t border-l border-[var(--border)]">
        {cols.map((c) => (
          <div key={c.id} className="border-r border-b border-[var(--border)] p-6 flex flex-col justify-between min-h-[168px] hover:bg-[var(--surface-elevated)] transition-colors">
            <div>
              <div className="flex items-center justify-between">
                <span className="h-2.5 w-8" style={{ backgroundColor: c.color }} />
                {canManage && c.name !== 'General' && (
                  <button onClick={() => setDeleteTarget(c)} className="text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer">
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
              <h3 className="mt-4 font-display text-xl font-medium">{c.name}</h3>
              <p className="mt-1.5 text-sm text-[var(--text-secondary)]">{c.description || 'No description provided.'}</p>
            </div>
            <div className="mt-6 flex items-center justify-between font-mono-num text-[11px] uppercase tracking-wider text-[var(--text-muted)]">
              <span>{c.document_count} documents</span>
              <span style={{ color: 'var(--emerald)' }}>{c.indexed_count} indexed</span>
            </div>
          </div>
        ))}
      </div>

      <Modal open={showCreate} onClose={() => setShowCreate(false)} title="Create Knowledge Collection">
        <form onSubmit={create} className="space-y-4">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Name</label>
            <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Company Policies" className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">Description</label>
            <textarea rows={2} value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Leave, travel reimbursement, and onboarding policies." className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-2">Accent</label>
            <div className="flex gap-2">
              {COLORS.map((hex) => (
                <button key={hex} type="button" onClick={() => setColor(hex)} className={`h-6 w-6 cursor-pointer border-2 ${color === hex ? 'border-[var(--text)]' : 'border-transparent'}`} style={{ backgroundColor: hex }} />
              ))}
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" variant="signal" size="sm">Create Collection</Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Collection"
        message={`Delete '${deleteTarget?.name}'? Documents inside it will remain preserved without a collection assignment.`}
        confirmLabel="Delete Collection"
        danger
        onConfirm={remove}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
