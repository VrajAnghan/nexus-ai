import type {
  AssistantChatResponse,
  AuthStatus,
  BatchUploadResponse,
  ChatScope,
  CollectionRecord,
  ConfirmationCard,
  ConversationMessage,
  ConversationSummary,
  DocumentChunkRecord,
  DocumentJobRecord,
  DocumentRecord,
  HealthInfo,
  InvoiceAnalyticsData,
  InvoiceRecord,
  MemberRecord,
  OverviewData,
  Paginated,
  UserProfile,
  UserRole,
  WorkspaceSettings,
  WorkspaceSummary,
} from '../types';

const TOKEN_KEY = 'nexus_auth_token';

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore storage errors
  }
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const h: Record<string, string> = { ...(extra || {}) };
  const token = getStoredToken();
  if (token) h['Authorization'] = `Bearer ${token}`;
  return h;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    credentials: 'include',
    ...init,
    headers: authHeaders({
      ...(init.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
      ...(init.headers as Record<string, string> | undefined),
    }),
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      msg = data.detail || data.error || msg;
    } catch {
      // ignore json error
    }
    throw new ApiError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== 'all') {
      sp.set(k, String(v));
    }
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export const api = {
  health: () => request<HealthInfo>('/api/v1/health'),

  // Auth
  authStatus: () => request<AuthStatus>('/api/v1/auth/status'),
  login: async (email: string, password: string) => {
    const res = await request<{ token: string; user: UserProfile; expires_at: string }>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    setStoredToken(res.token);
    return res.user;
  },
  register: async (payload: { email: string; full_name: string; password: string; workspace_name?: string }) => {
    const res = await request<{ token: string; user: UserProfile; expires_at: string }>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    setStoredToken(res.token);
    return res.user;
  },
  logout: async () => {
    try {
      await request('/api/v1/auth/logout', { method: 'POST' });
    } finally {
      setStoredToken(null);
    }
  },
  me: () => request<UserProfile>('/api/v1/auth/me'),
  switchWorkspace: (workspace_id: number) =>
    request<UserProfile>('/api/v1/auth/switch-workspace', {
      method: 'POST',
      body: JSON.stringify({ workspace_id }),
    }),
  createWorkspace: (name: string, currency = 'INR') =>
    request<WorkspaceSummary>('/api/v1/auth/workspaces', {
      method: 'POST',
      body: JSON.stringify({ name, currency }),
    }),

  // Overview
  overview: () => request<OverviewData>('/api/v1/overview'),

  // Invoices
  invoices: (params: Record<string, string | number | undefined>) =>
    request<Paginated<InvoiceRecord>>(`/api/v1/invoices${qs(params)}`),
  invoiceFacets: () => request<{ vendors: string[]; categories: string[] }>('/api/v1/invoices/facets'),
  invoice: (id: number) => request<InvoiceRecord>(`/api/v1/invoices/${id}`),
  invoiceActivity: (id: number) =>
    request<{ items: Array<{ id: number; user_name: string; action: string; summary: string; created_at: string }> }>(
      `/api/v1/invoices/${id}/activity`,
    ),
  invoiceFileUrl: (id: number) => `/api/v1/invoices/${id}/file`,
  fetchProtectedBlobUrl: async (url: string): Promise<string> => {
    const res = await fetch(url, { credentials: 'include', headers: authHeaders() });
    if (!res.ok) throw new ApiError('File unavailable', res.status);
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },
  uploadInvoicesBatch: (files: File[], onProgress?: (pct: number) => void) =>
    new Promise<BatchUploadResponse>((resolve, reject) => {
      const form = new FormData();
      files.forEach((f) => form.append('files', f));
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/v1/invoices/upload/batch');
      xhr.withCredentials = true;
      const token = getStoredToken();
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && onProgress) onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        try {
          const data = JSON.parse(xhr.responseText);
          if (xhr.status >= 200 && xhr.status < 300) resolve(data);
          else reject(new ApiError(data.detail || data.error || 'Upload failed', xhr.status));
        } catch {
          const msg =
            xhr.status >= 502
              ? `Server returned ${xhr.status} (backend may be waking up or timed out). Please retry.`
              : `Invalid upload response (HTTP ${xhr.status})`;
          reject(new ApiError(msg, xhr.status));
        }
      };
      xhr.onerror = () => reject(new ApiError('Network error during upload', 0));
      xhr.send(form);
    }),
  updateInvoice: (id: number, payload: Partial<InvoiceRecord>) =>
    request<InvoiceRecord>(`/api/v1/invoices/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  decideInvoice: (id: number, action: 'approve' | 'reject', reason?: string) =>
    request<InvoiceRecord>(`/api/v1/invoices/${id}/decision`, {
      method: 'POST',
      body: JSON.stringify({ action, reason }),
    }),
  bulkInvoiceAction: (invoice_ids: number[], action: 'approve' | 'reject' | 'delete', reason?: string) =>
    request<{ succeeded: number[]; failed: Array<{ invoice_id: number; error: string }> }>(
      '/api/v1/invoices/bulk-action',
      { method: 'POST', body: JSON.stringify({ invoice_ids, action, reason }) },
    ),
  deleteInvoice: (id: number) => request(`/api/v1/invoices/${id}`, { method: 'DELETE' }),

  // Analytics & Exports
  invoiceAnalytics: (params?: { year?: number; status?: string }) =>
    request<InvoiceAnalyticsData>(`/api/v1/analytics/invoices${qs(params || {})}`),
  downloadExcel: async (report_type: string, filters?: Record<string, string | undefined>) => {
    const res = await fetch(`/api/v1/exports/excel${qs({ report_type, ...(filters || {}) })}`, {
      credentials: 'include',
      headers: authHeaders(),
    });
    if (!res.ok) throw new ApiError('Failed to generate Excel report', res.status);
    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const match = disp.match(/filename="?([^"]+)"?/);
    const filename = match ? match[1] : `nexus_${report_type}.xlsx`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  // Knowledge
  collections: () => request<CollectionRecord[]>('/api/v1/collections'),
  createCollection: (payload: { name: string; description?: string; color?: string }) =>
    request<CollectionRecord>('/api/v1/collections', { method: 'POST', body: JSON.stringify(payload) }),
  updateCollection: (id: number, payload: { name?: string; description?: string; color?: string }) =>
    request<CollectionRecord>(`/api/v1/collections/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteCollection: (id: number) => request(`/api/v1/collections/${id}`, { method: 'DELETE' }),

  documents: (params: Record<string, string | number | undefined>) =>
    request<Paginated<DocumentRecord>>(`/api/v1/knowledge/documents${qs(params)}`),
  documentChunks: (id: string) => request<DocumentChunkRecord[]>(`/api/v1/knowledge/documents/${id}/chunks`),
  documentFileUrl: (id: string) => `/api/v1/knowledge/documents/${id}/file`,
  knowledgeJobs: (document_id?: string) =>
    request<DocumentJobRecord[]>(`/api/v1/knowledge/jobs${qs({ document_id })}`),
  uploadDocuments: (files: File[], collection_id?: number | null, async_mode = false) => {
    const form = new FormData();
    files.forEach((f) => form.append('files', f));
    if (collection_id) form.append('collection_id', String(collection_id));
    form.append('async_mode', String(async_mode));
    return request<{
      success: boolean;
      message: string;
      results: Array<{
        success: boolean;
        document_id?: string;
        job_id?: string;
        filename: string;
        chunks_created: number;
        status: string;
        duplicate: boolean;
        message: string;
      }>;
    }>('/api/v1/knowledge/documents/upload', { method: 'POST', body: form });
  },
  updateDocument: (id: string, payload: { filename?: string; collection_id?: number | null }) =>
    request<DocumentRecord>(`/api/v1/knowledge/documents/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  reindexDocument: (id: string) =>
    request<{ success: boolean; job_id: string }>(`/api/v1/knowledge/documents/${id}/reindex`, { method: 'POST' }),
  deleteDocument: (id: string) => request(`/api/v1/knowledge/documents/${id}`, { method: 'DELETE' }),

  // Unified AI Assistant & Knowledge Chat
  conversations: (scope?: string) =>
    request<ConversationSummary[]>(`/api/v1/assistant/conversations${qs({ scope })}`),
  conversation: (id: string) =>
    request<{
      conversation_id: string;
      title: string;
      scope: ChatScope;
      collection_ids: number[];
      messages: ConversationMessage[];
      pending_confirmation: ConfirmationCard | null;
    }>(`/api/v1/assistant/conversations/${id}`),
  renameConversation: (id: string, title: string) =>
    request(`/api/v1/assistant/conversations/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) }),
  deleteConversation: (id: string) => request(`/api/v1/assistant/conversations/${id}`, { method: 'DELETE' }),
  assistantChatStream: async (
    payload: { conversation_id?: string; message: string; scope: ChatScope; collection_ids?: number[] },
    handlers: {
      onStatus?: (text: string) => void;
      onToolStart?: (tool: string) => void;
      onToolDone?: (tool: string) => void;
      onResult: (res: AssistantChatResponse) => void;
      onError: (msg: string) => void;
    },
  ) => {
    const res = await fetch('/api/v1/assistant/chat/stream', {
      method: 'POST',
      credentials: 'include',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    });
    if (!res.ok || !res.body) {
      let msg = `Assistant error (${res.status})`;
      try {
        const d = await res.json();
        msg = d.detail || d.error || msg;
      } catch {}
      handlers.onError(msg);
      return;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';
      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const ev = JSON.parse(line);
          if (ev.type === 'status') handlers.onStatus?.(ev.text);
          else if (ev.type === 'tool_start') handlers.onToolStart?.(ev.tool);
          else if (ev.type === 'tool_done') handlers.onToolDone?.(ev.tool);
          else if (ev.type === 'result') handlers.onResult(ev.payload);
          else if (ev.type === 'error') handlers.onError(ev.message);
        } catch {
          // skip malformed chunk
        }
      }
    }
  },
  resolveConfirmation: (confirmationId: number, decision: 'confirm' | 'cancel') =>
    request<{ success: boolean; message: string; status?: string }>(
      `/api/v1/assistant/confirmations/${confirmationId}/resolve`,
      { method: 'POST', body: JSON.stringify({ decision }) },
    ),
  messageFeedback: (messageId: number, feedback: 'up' | 'down') =>
    request(`/api/v1/assistant/messages/${messageId}/feedback`, {
      method: 'POST',
      body: JSON.stringify({ feedback }),
    }),

  // Admin
  members: () => request<MemberRecord[]>('/api/v1/admin/members'),
  addMember: (payload: { email: string; full_name: string; password?: string; role: UserRole }) =>
    request<MemberRecord>('/api/v1/admin/members', { method: 'POST', body: JSON.stringify(payload) }),
  updateMemberRole: (user_id: number, role: UserRole) =>
    request<MemberRecord>(`/api/v1/admin/members/${user_id}`, { method: 'PATCH', body: JSON.stringify({ role }) }),
  removeMember: (user_id: number) => request(`/api/v1/admin/members/${user_id}`, { method: 'DELETE' }),
  activityLogs: (params: Record<string, string | number | undefined>) =>
    request<{ items: Array<{ id: number; user_name: string | null; module: string; action: string; summary: string; created_at: string }>; total: number; page: number; page_size: number }>(
      `/api/v1/admin/activity${qs(params)}`,
    ),
  workspaceSettings: () => request<WorkspaceSettings>('/api/v1/admin/settings'),
  updateWorkspaceSettings: (payload: Partial<WorkspaceSettings>) =>
    request<WorkspaceSettings>('/api/v1/admin/settings', { method: 'PATCH', body: JSON.stringify(payload) }),
};
