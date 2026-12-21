export function formatMoney(value: number | null | undefined, currency = 'INR'): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  try {
    return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-US', {
      style: 'currency',
      currency: currency || 'INR',
      maximumFractionDigits: 2,
      minimumFractionDigits: 0,
    }).format(value);
  } catch {
    return `${currency} ${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
  }
}

export function formatCompactMoney(value: number, currency = 'INR'): string {
  const sym = currency === 'INR' ? '₹' : `${currency} `;
  if (Math.abs(value) >= 1_000_000) return `${sym}${(value / 1_000_000).toFixed(2)}M`;
  if (Math.abs(value) >= 1_000) return `${sym}${(value / 1_000).toFixed(1)}K`;
  return `${sym}${value.toFixed(0)}`;
}

export function formatBytes(bytes: number): string {
  if (!bytes) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${(bytes / Math.pow(k, i)).toFixed(i === 0 ? 0 : 1)} ${sizes[i]}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const diffSec = Math.floor((Date.now() - d.getTime()) / 1000);
  if (diffSec < 60) return 'just now';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  if (diffSec < 604800) return `${Math.floor(diffSec / 86400)}d ago`;
  return formatDate(iso);
}

export function statusColor(status: string): { bg: string; fg: string; dot: string } {
  const s = status.toLowerCase();
  if (s === 'approved' || s === 'indexed' || s === 'completed') {
    return { bg: 'var(--emerald-soft)', fg: 'var(--emerald)', dot: 'var(--emerald)' };
  }
  if (s === 'needs review' || s === 'processing' || s === 'running' || s === 'queued') {
    return { bg: 'var(--amber-soft)', fg: 'var(--amber)', dot: 'var(--amber)' };
  }
  if (s === 'rejected' || s === 'failed') {
    return { bg: 'var(--rose-soft)', fg: 'var(--rose)', dot: 'var(--rose)' };
  }
  return { bg: 'var(--signal-soft)', fg: 'var(--signal)', dot: 'var(--signal)' };
}

export function roleRank(role: string): number {
  return role === 'Admin' ? 3 : role === 'Manager' ? 2 : 1;
}
