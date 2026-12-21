export type UserRole = 'Admin' | 'Manager' | 'Member';
export type InvoiceStatus = 'Approved' | 'Needs Review' | 'Rejected' | 'Processing' | 'Failed';
export type DocStatus = 'processing' | 'indexed' | 'failed';
export type ChatScope = 'unified' | 'invoice' | 'knowledge';

export type NavRoute =
  | 'home'
  | 'overview'
  | 'assistant'
  | 'search'
  | 'invoice-dashboard'
  | 'invoices'
  | 'invoice-upload'
  | 'invoice-review'
  | 'invoice-analytics'
  | 'invoice-exports'
  | 'finance'
  | 'vendors'
  | 'risks'
  | 'knowledge-dashboard'
  | 'documents'
  | 'collections'
  | 'ask-knowledge'
  | 'chat-history'
  | 'meetings'
  | 'workflows'
  | 'emails'
  | 'notifications'
  | 'reports'
  | 'members'
  | 'integrations'
  | 'activity'
  | 'settings';

export interface WorkspaceSummary {
  id: number;
  name: string;
  slug: string;
  currency: string;
  role: UserRole;
}

export interface UserProfile {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  workspace_id: number;
  workspace_name: string;
  workspace_slug: string;
  currency: string;
  workspaces: WorkspaceSummary[];
}

export interface AuthStatus {
  needs_setup: boolean;
  allow_registration: boolean;
  authenticated: boolean;
}

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface InvoiceItem {
  id?: number;
  invoice_id?: number;
  item_name: string | null;
  quantity: number | null;
  unit_price: number | null;
  gst_rate?: number | null;
  tax_amount?: number | null;
  item_amount: number | null;
}

export interface InvoiceRecord {
  id: number;
  workspace_id: number;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  gstin: string | null;
  billing_address: string | null;
  shipping_address: string | null;
  category: string | null;
  currency: string;
  gst_rate: number | null;
  subtotal: number | null;
  gst_amount: number | null;
  cgst_amount: number | null;
  sgst_amount: number | null;
  igst_amount: number | null;
  discount_amount: number | null;
  additional_charges: number | null;
  round_off: number | null;
  total_amount: number | null;
  status: InvoiceStatus;
  rejection_reason: string | null;
  validation_errors: string[];
  has_file: boolean;
  created_at: string;
  updated_at: string | null;
  reviewed_by: number | null;
  reviewed_at: string | null;
  items: InvoiceItem[];
}

export interface BatchUploadResultItem {
  filename: string;
  success: boolean;
  error?: string | null;
  invoice_id?: number | null;
  saved: boolean;
  is_duplicate: boolean;
  status?: InvoiceStatus | null;
  validation_errors: string[];
  warnings: string[];
}

export interface BatchUploadResponse {
  success: boolean;
  total_files: number;
  succeeded: number;
  failed: number;
  approved: number;
  needs_review: number;
  results: BatchUploadResultItem[];
}

export interface CollectionRecord {
  id: number;
  workspace_id: number;
  name: string;
  description: string;
  color: string;
  document_count: number;
  indexed_count: number;
  created_at: string;
  updated_at: string;
}

export interface DocumentRecord {
  id: string;
  workspace_id: number;
  collection_id: number | null;
  collection_name: string | null;
  filename: string;
  original_filename: string;
  file_type: string;
  file_size: number;
  file_hash: string | null;
  has_file: boolean;
  status: DocStatus;
  error_message: string | null;
  chunks_count: number;
  page_count: number | null;
  version: number;
  uploaded_at: string;
  updated_at: string;
  indexed_at: string | null;
}

export interface DocumentChunkRecord {
  chunk_id: string;
  document_id: string;
  document_name: string;
  page_number: number | null;
  chunk_index: number;
  token_count: number;
  text: string;
}

export interface DocumentJobRecord {
  id: string;
  document_id: string;
  job_type: 'ingest' | 'reindex';
  status: 'queued' | 'running' | 'completed' | 'failed';
  stage: string;
  progress: number;
  attempts: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface SourceCitation {
  document_id: string;
  document_name: string;
  collection_id?: number | null;
  page?: number | null;
  chunk_index?: number | null;
  chunk_id?: string | null;
  excerpt: string;
  similarity_score?: number | null;
}

export interface InvoiceRefSummary {
  id: number;
  invoice_number: string | null;
  vendor_name: string | null;
  invoice_date: string | null;
  total_amount: number | null;
  status: string;
}

export interface ConfirmationCard {
  confirmation_id: number;
  action: 'approve_invoice' | 'reject_invoice' | 'delete_invoice' | 'delete_document';
  target_type: 'invoice' | 'document';
  target_id: string;
  target_label: string;
  reason?: string | null;
  expires_at: string;
  status: string;
}

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  scope: string;
  message_count: number;
  last_message_preview: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationMessage {
  id: number;
  conversation_id: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  tool_calls?: Array<{ name: string; args?: Record<string, unknown>; confirmed?: boolean }> | null;
  sources: SourceCitation[];
  invoice_refs: InvoiceRefSummary[];
  feedback?: 'up' | 'down' | null;
  created_at: string;
  verification_mode?: 'database' | 'documents' | 'hybrid' | 'clarification' | 'action';
}

export interface AssistantChatResponse {
  conversation_id: string;
  title: string;
  response: string;
  requires_confirmation: boolean;
  pending_confirmation?: ConfirmationCard | null;
  sources: SourceCitation[];
  invoice_refs: InvoiceRefSummary[];
  referenced_invoice_ids: number[];
  tools_used: string[];
  suggested_followups: string[];
  verification_mode: 'database' | 'documents' | 'hybrid' | 'clarification' | 'action';
}

export interface MonthlyTrendPoint {
  month: string;
  total_amount: number;
  gst_amount: number;
  subtotal: number;
  invoice_count: number;
}

export interface VendorSpendPoint {
  vendor_name: string;
  total_amount: number;
  gst_amount: number;
  invoice_count: number;
}

export interface CategorySpendPoint {
  category: string;
  total_amount: number;
  invoice_count: number;
}

export interface StatusBreakdownPoint {
  status: string;
  count: number;
  total_amount: number;
}

export interface OverviewData {
  total_invoices: number;
  total_invoice_value: number;
  total_gst_value: number;
  approved_invoices: number;
  pending_reviews: number;
  rejected_invoices: number;
  unparsed_date_invoices: number;
  recent_invoices: InvoiceRecord[];
  monthly_spending: MonthlyTrendPoint[];
  top_vendors: VendorSpendPoint[];
  gst_summary: Record<string, number>;
  total_documents: number;
  indexed_documents: number;
  processing_documents: number;
  failed_documents: number;
  total_collections: number;
  total_chunks: number;
  recent_documents: DocumentRecord[];
  recent_conversations: ConversationSummary[];
  recent_activity: AuditActivityItem[];
  currency: string;
}

export interface InvoiceAnalyticsData {
  currency: string;
  total_spend: number;
  total_subtotal: number;
  total_gst: number;
  total_cgst: number;
  total_sgst: number;
  total_igst: number;
  total_discount: number;
  invoice_count: number;
  average_invoice_value: number;
  unparsed_date_count: number;
  mom_change_pct: number | null;
  current_month_spend: number;
  previous_month_spend: number;
  monthly_spending: MonthlyTrendPoint[];
  annual_spending: Array<{ year: string; total_amount: number; gst_amount: number; invoice_count: number }>;
  vendor_spending: VendorSpendPoint[];
  category_spending: CategorySpendPoint[];
  status_distribution: StatusBreakdownPoint[];
  top_vendors: VendorSpendPoint[];
}

export interface AuditActivityItem {
  id: number;
  module: string;
  action: string;
  entity_type?: string | null;
  entity_id?: string | null;
  user_name?: string | null;
  summary: string;
  created_at: string;
}

export interface MemberRecord {
  user_id: number;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  joined_at: string;
}

export interface WorkspaceSettings {
  workspace_id: number;
  company_name: string;
  default_currency: string;
  gst_enabled: boolean;
  chunk_size: number;
  chunk_overlap: number;
  top_k: number;
  similarity_threshold: number;
  confirmation_ttl_seconds: number;
  updated_at: string;
}

export interface HealthInfo {
  status: string;
  service: string;
  version: string;
  database_ready: boolean;
  vector_store_ready: boolean;
  gemini_configured: boolean;
  model: string;
  embedding_model: string;
  invoices_count: number;
  documents_count: number;
  indexed_chunks: number;
}
