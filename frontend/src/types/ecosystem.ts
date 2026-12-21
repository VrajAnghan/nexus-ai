export interface BudgetRecord {
  id: number;
  workspace_id: number;
  name: string;
  category: string | null;
  period: 'monthly' | 'quarterly' | 'yearly';
  year: number;
  month: number | null;
  limit_amount: number;
  alert_threshold_pct: number;
  notes: string;
  actual_spend: number;
  utilization_pct: number;
  status: 'ok' | 'warning' | 'exceeded';
  created_at: string;
}

export interface FinanceSummary {
  currency: string;
  total_spend: number;
  total_subtotal: number;
  total_gst: number;
  approved_spend: number;
  pending_spend: number;
  rejected_spend: number;
  unparsed_date_count: number;
  mom_change_pct: number | null;
  yoy_change_pct: number | null;
  monthly_trend: Array<{ month: string; total_amount: number; subtotal: number; gst_amount: number; invoice_count: number }>;
  category_breakdown: Array<{ category: string; total_amount: number; invoice_count: number; share_pct: number }>;
  cash_flow: Array<{ month: string; outflow_approved: number; outflow_pending: number; tax_outflow: number }>;
  tax_summary: { total_gst: number; cgst: number; sgst: number; igst: number; taxable_subtotal: number; effective_gst_rate: number };
  anomalies: Array<{ invoice_id: number; invoice_number: string | null; vendor_name: string | null; amount: number; expected_range: string; z_score: number; reason: string }>;
  forecast: Array<{ month: string; projected_spend: number; method: string }>;
  budgets: BudgetRecord[];
}

export interface VendorProfile {
  id: number;
  workspace_id: number;
  name: string;
  gstin: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  website: string | null;
  category: string | null;
  payment_terms_days: number;
  status: 'active' | 'inactive' | 'flagged';
  notes: string;
  performance_score: number | null;
  invoice_count: number;
  approved_count: number;
  needs_review_count: number;
  rejected_count: number;
  total_spend: number;
  total_gst: number;
  average_invoice_value: number;
  last_invoice_date: string | null;
  validation_pass_rate: number;
  created_at: string;
  updated_at: string;
}

export interface DuplicateVendorGroup {
  reason: string;
  vendors: Array<{ id: number; name: string; gstin: string | null; total_spend: number; invoice_count: number }>;
}

export interface SavedReport {
  id: number;
  name: string;
  report_type: string;
  config: Record<string, unknown>;
  ai_summary: string | null;
  metrics: Record<string, unknown>;
  created_at: string;
}

export interface SearchResultItem {
  id: string;
  type: 'invoice' | 'vendor' | 'document' | 'collection' | 'conversation' | 'task' | 'report' | 'meeting' | 'email';
  title: string;
  subtitle: string;
  snippet: string;
  score: number;
  meta: Record<string, unknown>;
}

export interface UniversalSearchResponse {
  query: string;
  total: number;
  groups: Record<string, SearchResultItem[]>;
  results: SearchResultItem[];
  suggestions: string[];
}

export interface TaskRecord {
  id: number;
  title: string;
  description: string;
  status: 'todo' | 'in_progress' | 'review' | 'done' | 'cancelled';
  priority: 'low' | 'medium' | 'high' | 'critical';
  assigned_to: number | null;
  assigned_name: string | null;
  due_date: string | null;
  entity_type: string | null;
  entity_id: string | null;
  tags: string[];
  ai_suggested: boolean;
  is_overdue: boolean;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface WorkflowTemplate {
  id: number;
  name: string;
  description: string;
  trigger_event: string;
  is_active: boolean;
  config: Record<string, unknown>;
  created_at: string;
}

export interface WorkflowRun {
  id: number;
  template_id: number | null;
  trigger_event: string;
  entity_type: string | null;
  entity_id: string | null;
  status: string;
  summary: string;
  created_at: string;
}

export interface NotificationRecord {
  id: number;
  category: 'invoice' | 'document' | 'workflow' | 'risk' | 'email' | 'meeting' | 'system';
  severity: 'info' | 'warning' | 'critical';
  title: string;
  message: string;
  entity_type: string | null;
  entity_id: string | null;
  is_read: boolean;
  created_at: string;
}

export interface NotificationPreference {
  category: string;
  in_app_enabled: boolean;
  email_enabled: boolean;
  min_severity: string;
}

export interface NotificationRule {
  id: number;
  name: string;
  event_type: string;
  category: string;
  severity: string;
  target_role: string;
  is_active: boolean;
}

export interface RiskAlertRecord {
  id: number;
  category: string;
  severity: 'low' | 'medium' | 'high' | 'critical';
  status: 'open' | 'reviewed' | 'dismissed' | 'resolved';
  title: string;
  reason: string;
  recommendation: string;
  entity_type: string | null;
  entity_id: string | null;
  evidence: Record<string, unknown>;
  detected_at: string;
  resolved_at: string | null;
}

export interface EmailAccountRecord {
  id: number;
  provider: 'imap' | 'gmail' | 'outlook';
  email_address: string;
  display_name: string;
  host: string | null;
  port: number | null;
  status: string;
  last_synced_at: string | null;
}

export interface EmailRecord {
  id: number;
  account_id: number | null;
  thread_id: string;
  direction: 'inbound' | 'outbound' | 'draft';
  sender_name: string | null;
  sender_email: string | null;
  recipients: string[];
  subject: string;
  body_text: string;
  received_at: string;
  category: string;
  status: 'unread' | 'read' | 'needs_reply' | 'replied' | 'archived';
  due_date: string | null;
  extracted: Record<string, unknown>;
  ai_summary: string | null;
  draft_reply: string | null;
  linked_vendor_id: number | null;
  linked_invoice_id: number | null;
  is_sent: boolean;
}

export interface MeetingActionItem {
  title: string;
  owner?: string | null;
  due_date?: string | null;
  priority?: string;
  converted_task_id?: number | null;
}

export interface MeetingRecord {
  id: number;
  title: string;
  meeting_date: string | null;
  duration_seconds: number | null;
  participants: string[];
  has_recording: boolean;
  transcript_text: string;
  summary: string | null;
  decisions: string[];
  action_items: MeetingActionItem[];
  status: 'uploaded' | 'transcribing' | 'processed' | 'failed';
  error_message: string | null;
  published_doc_id: string | null;
  created_at: string;
}

export interface IntegrationStatus {
  provider: string;
  label: string;
  description: string;
  is_enabled: boolean;
  status: string;
  configured: boolean;
  details: Record<string, unknown>;
}

export interface DocumentIntelligenceDetail {
  id: string;
  filename: string;
  doc_type: string | null;
  tags: string[];
  summary: string | null;
  important_dates: Array<{ label: string; date: string }>;
  obligations: string[];
  missing_info: string[];
  expires_at: string | null;
  parent_document_id: string | null;
  version: number;
  extracted_metadata: Record<string, unknown>;
  relationships: Array<{ id: number; source_doc_id: string; target_doc_id: string; target_name?: string; relation_type: string; note: string }>;
}
