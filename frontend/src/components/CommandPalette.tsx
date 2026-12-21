import { useEffect, useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { ArrowRight, Search } from 'lucide-react';
import type { NavRoute } from '../types';

export interface CommandItem {
  id: NavRoute;
  label: string;
  group: string;
  hint?: string;
}

export function CommandPalette({
  open,
  onClose,
  items,
  onSelect,
}: {
  open: boolean;
  onClose: () => void;
  items: CommandItem[];
  onSelect: (route: NavRoute) => void;
}) {
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (!open) setQuery('');
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (i) => i.label.toLowerCase().includes(q) || i.group.toLowerCase().includes(q) || (i.hint || '').toLowerCase().includes(q),
    );
  }, [items, query]);

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-[70] flex items-start justify-center pt-[14vh] px-4">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="absolute inset-0 bg-black/65 backdrop-blur-sm"
          />
          <motion.div
            initial={{ opacity: 0, y: -12, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.98 }}
            transition={{ duration: 0.16 }}
            className="relative z-10 w-full max-w-xl glass-panel border border-[var(--border-strong)] shadow-[var(--shadow-float)] overflow-hidden"
          >
            <div className="flex items-center gap-3 border-b border-[var(--border)] px-4 py-3.5">
              <Search className="h-4 w-4 text-[var(--signal)] shrink-0" />
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Jump to module, report, or workspace view..."
                className="flex-1 bg-transparent text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none"
              />
              <span className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] border border-[var(--border)] px-1.5 py-0.5">
                ESC
              </span>
            </div>
            <div className="max-h-80 overflow-y-auto divide-y divide-[var(--border)]">
              {filtered.length === 0 ? (
                <div className="py-10 text-center text-sm text-[var(--text-muted)]">No matching destination.</div>
              ) : (
                filtered.map((item) => (
                  <button
                    key={item.id}
                    onClick={() => {
                      onSelect(item.id);
                      onClose();
                    }}
                    className="w-full flex items-center justify-between px-4 py-3 text-left hover:bg-[var(--surface-elevated)] transition-colors cursor-pointer group"
                  >
                    <div>
                      <div className="text-sm font-medium text-[var(--text)]">{item.label}</div>
                      <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mt-0.5">
                        {item.group}
                      </div>
                    </div>
                    <ArrowRight className="h-3.5 w-3.5 text-[var(--text-muted)] group-hover:text-[var(--signal)] group-hover:translate-x-0.5 transition-all" />
                  </button>
                ))
              )}
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
