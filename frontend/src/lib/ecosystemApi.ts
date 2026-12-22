import { getStoredToken, ApiError } from './api';
import type {
  BudgetRecord,
  DocumentIntelligenceDetail,
  DuplicateVendorGroup,
  EmailAccountRecord,
  EmailRecord,
  FinanceSummary,
  IntegrationStatus,
  MeetingRecord,
  NotificationPreference,
  NotificationRecord,
  NotificationRule,
  RiskAlertRecord,
  SavedReport,
  TaskRecord,
  UniversalSearchResponse,
  VendorProfile,
  WorkflowRun,
  WorkflowTemplate,
} from '../types/ecosystem';

function headers(extra?: Record<string, string>): Record<string, string> {
  const h: Record<string, string> = { ...(extra || {}) };
  const t = getStoredToken();
  if (t) h['Authorization'] = `Bearer ${t}`;
  return h;
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    credentials: 'include',
    ...init,
    headers: headers({
      ...(init.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
      ...(init.headers as Record<string, string> | undefined),
    }),
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const d = await res.json();
      msg = d.detail || d.error || msg;
    } catch {}
    throw new ApiError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

function q(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== 'all') sp.set(k, String(v));
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
}

async function downloadBlob(path: string, fallbackName: string) {
  const res = await fetch(path, { credentials: 'include', headers: headers() });
  if (!res.ok) throw new ApiError('Report download failed', res.status);
  const blob = await res.blob();
  const disp = res.headers.get('Content-Disposition') || '';
  const match = disp.match(/filename="?([^"]+)"?/);
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = match ? match[1] : fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export const ecoApi = {
  // 1. Financial Intelligence
  financeSummary: (year?: number) => req<FinanceSummary>(`/api/v1/finance/summary${q({ year })}`),
  financeInsights: (year?: number, question?: string) =>
    req<{ summary: string; verification_note: string }>('/api/v1/finance/insights', {
      method: 'POST',
      body: JSON.stringify({ year, question }),
    }),
  autoCategorize: () => req<{ updated_count: number }>('/api/v1/finance/auto-categorize', { method: 'POST' }),
  budgets: () => req<BudgetRecord[]>('/api/v1/finance/budgets'),
  createBudget: (payload: { name: string; category?: string | null; period: string; year: number; month?: number | null; limit_amount: number; alert_threshold_pct?: number; notes?: string }) =>
    req<BudgetRecord>('/api/v1/finance/budgets', { method: 'POST', body: JSON.stringify(payload) }),
  deleteBudget: (id: number) => req(`/api/v1/finance/budgets/${id}`, { method: 'DELETE' }),

  // 2. Vendor Intelligence
  vendors: (params?: { search?: string; status?: string; category?: string }) =>
    req<VendorProfile[]>(`/api/v1/vendors${q(params || {})}`),
  vendorDetail: (id: number) =>
    req<{ vendor: VendorProfile; invoices: Array<Record<string, unknown>>; monthly_history: Array<{ month: string; total_amount: number; invoice_count: number }> }>(`/api/v1/vendors/${id}`),
  createVendor: (payload: Partial<VendorProfile>) =>
    req<VendorProfile>('/api/v1/vendors', { method: 'POST', body: JSON.stringify(payload) }),
  updateVendor: (id: number, payload: Partial<VendorProfile>) =>
    req<VendorProfile>(`/api/v1/vendors/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  syncVendors: () => req<{ synced: number }>('/api/v1/vendors/sync', { method: 'POST' }),
  duplicateVendors: () => req<DuplicateVendorGroup[]>('/api/v1/vendors/duplicates'),
  vendorAiSummary: (id: number) => req<{ summary: string }>(`/api/v1/vendors/${id}/ai-summary`, { method: 'POST' }),

  // 3. Reporting
  reports: () => req<SavedReport[]>('/api/v1/reports'),
  generateReport: (payload: { name: string; report_type: string; year?: number; status?: string; include_ai_summary?: boolean }) =>
    req<SavedReport>('/api/v1/reports/generate', { method: 'POST', body: JSON.stringify(payload) }),
  askReport: (id: number, question: string) =>
    req<{ answer: string }>(`/api/v1/reports/${id}/ask`, { method: 'POST', body: JSON.stringify({ question }) }),
  deleteReport: (id: number) => req(`/api/v1/reports/${id}`, { method: 'DELETE' }),
  downloadReportPdf: (id: number) => downloadBlob(`/api/v1/reports/${id}/export/pdf`, `nexus_report_${id}.pdf`),
  downloadReportExcel: (id: number) => downloadBlob(`/api/v1/reports/${id}/export/excel`, `nexus_report_${id}.xlsx`),

  // 4. Universal Search
  search: (query: string, types?: string[], semantic = true) =>
    req<UniversalSearchResponse>(`/api/v1/search${q({ q: query, types: types?.join(','), semantic })}`),
  searchHistory: () => req<Array<{ id: number; query: string; result_count: number; created_at: string }>>('/api/v1/search/history'),
  clearSearchHistory: () => req('/api/v1/search/history', { method: 'DELETE' }),

  // 5. Smart Document Intelligence
  docIntel: (docId: string) => req<DocumentIntelligenceDetail>(`/api/v1/documents-intel/${docId}`),
  analyzeDocument: (docId: string) => req<DocumentIntelligenceDetail>(`/api/v1/documents-intel/${docId}/analyze`, { method: 'POST' }),
  updateDocIntel: (docId: string, payload: { doc_type?: string; tags?: string[]; expires_at?: string | null; parent_document_id?: string | null }) =>
    req<DocumentIntelligenceDetail>(`/api/v1/documents-intel/${docId}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  addDocRelationship: (docId: string, payload: { target_doc_id: string; relation_type: string; note?: string }) =>
    req(`/api/v1/documents-intel/${docId}/relationships`, { method: 'POST', body: JSON.stringify(payload) }),
  compareDocuments: (source_doc_id: string, target_doc_id: string) =>
    req<{ diff_summary: string; added_lines: number; removed_lines: number; ai_analysis: string; preview_diff: string }>(
      '/api/v1/documents-intel/compare',
      { method: 'POST', body: JSON.stringify({ source_doc_id, target_doc_id }) },
    ),
  expiringDocuments: (days = 60) => req<{ items: Array<Record<string, unknown>>; days: number; count: number }>(`/api/v1/documents-intel/expiring?days=${days}`),

  // 6. Tasks & Workflows
  tasks: async (params?: { status?: string; priority?: string; assigned_to?: number }) => {
    const r = await req<TaskRecord[] | { items: TaskRecord[] }>(`/api/v1/workflows/tasks${q(params || {})}`);
    return Array.isArray(r) ? r : r.items || [];
  },
  createTask: (payload: Partial<TaskRecord>) =>
    req<TaskRecord>('/api/v1/workflows/tasks', { method: 'POST', body: JSON.stringify(payload) }),
  updateTask: (id: number, payload: Partial<TaskRecord>) =>
    req<TaskRecord>(`/api/v1/workflows/tasks/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteTask: (id: number) => req(`/api/v1/workflows/tasks/${id}`, { method: 'DELETE' }),
  tasksAiSummary: () => req<{ summary: string; overdue_count: number; suggestions: string[] }>('/api/v1/workflows/tasks/ai-summary', { method: 'POST' }),
  workflowTemplates: async () => {
    const r = await req<WorkflowTemplate[] | { items: WorkflowTemplate[] }>('/api/v1/workflows/templates');
    return Array.isArray(r) ? r : r.items || [];
  },
  createWorkflowTemplate: (payload: { name: string; description?: string; trigger_event: string; is_active?: boolean; config?: Record<string, unknown> }) =>
    req<WorkflowTemplate>('/api/v1/workflows/templates', { method: 'POST', body: JSON.stringify(payload) }),
  toggleWorkflowTemplate: (id: number, is_active: boolean) =>
    req<WorkflowTemplate>(`/api/v1/workflows/templates/${id}`, { method: 'PATCH', body: JSON.stringify({ is_active }) }),
  workflowRuns: async () => {
    const r = await req<WorkflowRun[] | { items: WorkflowRun[] }>('/api/v1/workflows/runs');
    return Array.isArray(r) ? r : r.items || [];
  },

  // 7. Notifications
  notifications: (params?: { category?: string; unread_only?: boolean }) =>
    req<{ items: NotificationRecord[]; unread_count: number }>(`/api/v1/notifications${q(params || {})}`),
  markNotificationRead: (id: number) => req(`/api/v1/notifications/${id}/read`, { method: 'POST' }),
  markAllNotificationsRead: () => req('/api/v1/notifications/read-all', { method: 'POST' }),
  notificationPreferences: async () => {
    const r = await req<NotificationPreference[] | { preferences: NotificationPreference[] }>('/api/v1/notifications/preferences');
    return Array.isArray(r) ? r : r.preferences || [];
  },
  updateNotificationPreference: async (payload: NotificationPreference) => {
    const r = await req<NotificationPreference | { preferences: NotificationPreference[] }>('/api/v1/notifications/preferences', { method: 'PUT', body: JSON.stringify({ preferences: [payload] }) });
    if (Array.isArray((r as { preferences?: NotificationPreference[] }).preferences)) {
      return (r as { preferences: NotificationPreference[] }).preferences.find((p) => p.category === payload.category) || payload;
    }
    return r as NotificationPreference;
  },
  notificationRules: async () => {
    const r = await req<NotificationRule[] | { items: NotificationRule[] }>('/api/v1/notifications/rules');
    return Array.isArray(r) ? r : r.items || [];
  },
  toggleNotificationRule: (id: number, is_active: boolean) =>
    req<NotificationRule>(`/api/v1/notifications/rules/${id}`, { method: 'PATCH', body: JSON.stringify({ is_active }) }),

  // 8. Risk & Anomaly Detection
  riskAlerts: (params?: { status?: string; severity?: string; category?: string }) =>
    req<{ items: RiskAlertRecord[]; counts: Record<string, number> }>(`/api/v1/risks${q(params || {})}`),
  scanRisks: async () => {
    const r = await req<{ newly_detected?: number; created?: number; total_evaluated_rules?: number; counts?: { open?: number }; total_open?: number }>('/api/v1/risks/scan', { method: 'POST' });
    return {
      scanned: r.total_evaluated_rules ?? 8,
      created: r.newly_detected ?? r.created ?? 0,
      total_open: r.counts?.open ?? r.total_open ?? 0,
    };
  },
  updateRiskStatus: (id: number, status: 'reviewed' | 'dismissed' | 'resolved' | 'open') =>
    req<RiskAlertRecord>(`/api/v1/risks/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) }),

  // 9. Email Intelligence
  emailAccounts: () => req<EmailAccountRecord[]>('/api/v1/emails/accounts'),
  connectEmailAccount: (payload: { provider: string; email_address: string; display_name?: string; host?: string; port?: number; username?: string; authorized: boolean }) =>
    req<EmailAccountRecord>('/api/v1/emails/accounts', { method: 'POST', body: JSON.stringify(payload) }),
  emails: (params?: { search?: string; category?: string; status?: string }) =>
    req<EmailRecord[]>(`/api/v1/emails${q(params || {})}`),
  importEmail: (payload: { sender_name?: string; sender_email?: string; recipients?: string[]; subject: string; body_text: string; received_at?: string; account_id?: number }) =>
    req<EmailRecord>('/api/v1/emails/import', { method: 'POST', body: JSON.stringify(payload) }),
  uploadEml: (file: File) => {
    const f = new FormData();
    f.append('file', file);
    return req<EmailRecord>('/api/v1/emails/import-eml', { method: 'POST', body: f });
  },
  analyzeEmail: (id: number) => req<EmailRecord>(`/api/v1/emails/${id}/analyze`, { method: 'POST' }),
  draftEmailReply: (id: number, instruction?: string) =>
    req<EmailRecord>(`/api/v1/emails/${id}/draft-reply`, { method: 'POST', body: JSON.stringify({ instruction }) }),
  requestSendEmail: (id: number) =>
    req<{ confirmation_id: number; requires_confirmation: boolean; message: string }>(`/api/v1/emails/${id}/request-send`, { method: 'POST' }),
  confirmSendEmail: (confirmationId: number, decision: 'confirm' | 'cancel') =>
    req<{ success: boolean; message: string }>(`/api/v1/emails/confirmations/${confirmationId}`, { method: 'POST', body: JSON.stringify({ decision }) }),

  // 10. Meeting Intelligence
  meetings: () => req<MeetingRecord[]>('/api/v1/meetings'),
  meeting: (id: number) => req<MeetingRecord>(`/api/v1/meetings/${id}`),
  createMeetingTranscript: (payload: { title: string; meeting_date?: string; participants?: string[]; transcript_text: string }) =>
    req<MeetingRecord>('/api/v1/meetings', { method: 'POST', body: JSON.stringify(payload) }),
  uploadMeetingRecording: (file: File, title: string, meeting_date?: string) => {
    const f = new FormData();
    f.append('file', file);
    f.append('title', title);
    if (meeting_date) f.append('meeting_date', meeting_date);
    return req<MeetingRecord>('/api/v1/meetings/upload', { method: 'POST', body: f });
  },
  analyzeMeeting: (id: number) => req<MeetingRecord>(`/api/v1/meetings/${id}/analyze`, { method: 'POST' }),
  meetingStatus: (id: number) =>
    req<{ id: number; status: MeetingRecord['status']; error_message: string | null; duration_seconds: number | null }>(
      `/api/v1/meetings/${id}/status`,
    ),
  retryMeeting: (id: number) =>
    req<{ id: number; status: MeetingRecord['status']; error_message: string | null }>(
      `/api/v1/meetings/${id}/retry`,
      { method: 'POST' },
    ),
  askMeetings: (question: string, top_k = 5) =>
    req<{
      answer: string;
      sources: Array<{ meeting_id: number; meeting_title?: string | null; timestamp: number; relevant_text: string }>;
    }>('/api/v1/meetings/ask', { method: 'POST', body: JSON.stringify({ question, top_k }) }),
  createTasksFromMeeting: (id: number) => req<{ created_tasks: TaskRecord[] }>(`/api/v1/meetings/${id}/create-tasks`, { method: 'POST' }),
  publishMeetingToKb: (id: number) => req<{ success: boolean; document_id: string }>(`/api/v1/meetings/${id}/publish-knowledge`, { method: 'POST' }),
  deleteMeeting: (id: number) => req(`/api/v1/meetings/${id}`, { method: 'DELETE' }),

  // 11. Integrations
  integrations: () => req<IntegrationStatus[]>('/api/v1/integrations'),
  updateIntegration: (provider: string, payload: { is_enabled: boolean; config?: Record<string, unknown> }) =>
    req<IntegrationStatus>(`/api/v1/integrations/${provider}`, { method: 'PATCH', body: JSON.stringify(payload) }),
};
