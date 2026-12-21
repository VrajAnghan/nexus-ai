"""Executive overview and invoice analytics schemas."""

from typing import Dict, List, Optional
from pydantic import BaseModel


class AuditActivityItem(BaseModel):
    id: int
    module: str
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    user_name: Optional[str] = None
    summary: str
    created_at: str


class MonthlyTrendPoint(BaseModel):
    month: str
    total_amount: float
    gst_amount: float
    subtotal: float
    invoice_count: int


class VendorSpendPoint(BaseModel):
    vendor_name: str
    total_amount: float
    gst_amount: float
    invoice_count: int


class CategorySpendPoint(BaseModel):
    category: str
    total_amount: float
    invoice_count: int


class StatusBreakdownPoint(BaseModel):
    status: str
    count: int
    total_amount: float


class OverviewResponse(BaseModel):
    # Invoice KPIs
    total_invoices: int
    total_invoice_value: float
    total_gst_value: float
    approved_invoices: int
    pending_reviews: int
    rejected_invoices: int
    unparsed_date_invoices: int
    recent_invoices: List[dict]
    monthly_spending: List[MonthlyTrendPoint]
    top_vendors: List[VendorSpendPoint]
    gst_summary: Dict[str, float]
    # Knowledge KPIs
    total_documents: int
    indexed_documents: int
    processing_documents: int
    failed_documents: int
    total_collections: int
    total_chunks: int
    recent_documents: List[dict]
    recent_conversations: List[dict]
    # Unified Activity
    recent_activity: List[AuditActivityItem]
    currency: str = "INR"


class InvoiceAnalyticsResponse(BaseModel):
    currency: str = "INR"
    total_spend: float
    total_subtotal: float
    total_gst: float
    total_cgst: float
    total_sgst: float
    total_igst: float
    total_discount: float
    invoice_count: int
    average_invoice_value: float
    unparsed_date_count: int
    mom_change_pct: Optional[float] = None
    current_month_spend: float = 0.0
    previous_month_spend: float = 0.0
    monthly_spending: List[MonthlyTrendPoint]
    annual_spending: List[dict]
    vendor_spending: List[VendorSpendPoint]
    category_spending: List[CategorySpendPoint]
    status_distribution: List[StatusBreakdownPoint]
    top_vendors: List[VendorSpendPoint]
