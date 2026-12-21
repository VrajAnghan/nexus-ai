"""Invoice extraction, normalization, validation, listing, and update schemas."""

from decimal import Decimal
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

InvoiceStatus = Literal["Approved", "Needs Review", "Rejected", "Processing", "Failed"]


class ExtractedItem(BaseModel):
    """Single line item extracted by Gemini."""

    item_name: Optional[str] = Field(default=None, description="Item name or description.")
    quantity: Optional[float] = Field(default=None, description="Quantity purchased.")
    unit_price: Optional[float] = Field(default=None, description="Price per unit.")
    gst_rate: Optional[float] = Field(default=None, description="Line item GST rate % if present.")
    tax_amount: Optional[float] = Field(default=None, description="Line item tax amount if present.")
    item_amount: Optional[float] = Field(default=None, description="Taxable amount for this line item.")


class ExtractedInvoice(BaseModel):
    """Structured JSON schema returned by Gemini for an uploaded invoice."""

    vendor_name: Optional[str] = Field(default=None, description="Name of the vendor or seller.")
    invoice_number: Optional[str] = Field(default=None, description="Unique invoice number.")
    invoice_date: Optional[str] = Field(default=None, description="Invoice date as written.")
    due_date: Optional[str] = Field(default=None, description="Due date if present.")
    gstin: Optional[str] = Field(default=None, description="15-character Indian GSTIN if present.")
    billing_address: Optional[str] = Field(default=None, description="Billing address if shown.")
    shipping_address: Optional[str] = Field(default=None, description="Shipping address if shown.")
    category: Optional[str] = Field(default=None, description="Expense category (e.g., Stationery, IT, Travel, Electrical, Hardware, Services, Utilities).")
    currency: Optional[str] = Field(default="INR", description="Currency code such as INR, USD, EUR.")
    gst_rate: Optional[float] = Field(default=None, description="Primary GST rate percentage if stated.")
    subtotal: Optional[float] = Field(default=None, description="Subtotal / taxable amount before taxes.")
    gst_amount: Optional[float] = Field(default=None, description="Total GST / tax amount.")
    cgst_amount: Optional[float] = Field(default=None, description="CGST amount if broken out.")
    sgst_amount: Optional[float] = Field(default=None, description="SGST amount if broken out.")
    igst_amount: Optional[float] = Field(default=None, description="IGST amount if broken out.")
    discount_amount: Optional[float] = Field(default=None, description="Discount amount if present.")
    additional_charges: Optional[float] = Field(default=None, description="Shipping or extra charges.")
    round_off: Optional[float] = Field(default=None, description="Rounding adjustment if present.")
    total_amount: Optional[float] = Field(default=None, description="Final payable grand total.")
    items: List[ExtractedItem] = Field(default_factory=list, description="Extracted line items.")


class NormalizedItem(BaseModel):
    item_name: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    gst_rate: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    item_amount: Optional[Decimal] = None


class NormalizedInvoice(BaseModel):
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    raw_invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    raw_due_date: Optional[str] = None
    gstin: Optional[str] = None
    billing_address: Optional[str] = None
    shipping_address: Optional[str] = None
    category: Optional[str] = None
    currency: str = "INR"
    gst_rate: Optional[Decimal] = None
    subtotal: Optional[Decimal] = None
    gst_amount: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    additional_charges: Optional[Decimal] = None
    round_off: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    items: List[NormalizedItem] = Field(default_factory=list)


class ValidationResult(BaseModel):
    status: Literal["Approved", "Needs Review", "Rejected"]
    rejection_reason: Optional[str] = None
    validation_errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    is_duplicate: bool = False
    gstin_structurally_valid: Optional[bool] = None
    date_valid: bool = False
    total_valid: bool = False


class UploadProcessResponse(BaseModel):
    success: bool = True
    invoice_id: Optional[int] = None
    saved: bool = False
    is_duplicate: bool = False
    filename: str
    mime_type: str
    status: Literal["Approved", "Needs Review", "Rejected"]
    rejection_reason: Optional[str] = None
    validation_errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    invoice: NormalizedInvoice


class BatchFileResult(BaseModel):
    filename: str
    success: bool
    error: Optional[str] = None
    invoice_id: Optional[int] = None
    saved: bool = False
    is_duplicate: bool = False
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    validation_errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    invoice: Optional[NormalizedInvoice] = None


class BatchUploadResponse(BaseModel):
    success: bool
    total_files: int
    succeeded: int
    failed: int
    approved: int
    needs_review: int
    results: List[BatchFileResult] = Field(default_factory=list)


class InvoiceItemRecord(BaseModel):
    id: int
    invoice_id: int
    item_name: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    gst_rate: Optional[float] = None
    tax_amount: Optional[float] = None
    item_amount: Optional[float] = None


class InvoiceRecord(BaseModel):
    id: int
    workspace_id: int = 1
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    gstin: Optional[str] = None
    billing_address: Optional[str] = None
    shipping_address: Optional[str] = None
    category: Optional[str] = None
    currency: str = "INR"
    gst_rate: Optional[float] = None
    subtotal: Optional[float] = None
    gst_amount: Optional[float] = None
    cgst_amount: Optional[float] = None
    sgst_amount: Optional[float] = None
    igst_amount: Optional[float] = None
    discount_amount: Optional[float] = None
    additional_charges: Optional[float] = None
    round_off: Optional[float] = None
    total_amount: Optional[float] = None
    status: InvoiceStatus
    rejection_reason: Optional[str] = None
    validation_errors: List[str] = Field(default_factory=list)
    file_path: Optional[str] = None
    has_file: bool = False
    created_at: str
    updated_at: Optional[str] = None
    reviewed_by: Optional[int] = None
    reviewed_at: Optional[str] = None
    items: List[InvoiceItemRecord] = Field(default_factory=list)


class InvoiceItemUpdate(BaseModel):
    item_name: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    gst_rate: Optional[float] = None
    tax_amount: Optional[float] = None
    item_amount: Optional[float] = None


class InvoiceUpdateRequest(BaseModel):
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    gstin: Optional[str] = None
    billing_address: Optional[str] = None
    shipping_address: Optional[str] = None
    category: Optional[str] = None
    currency: Optional[str] = None
    gst_rate: Optional[float] = None
    subtotal: Optional[float] = None
    gst_amount: Optional[float] = None
    cgst_amount: Optional[float] = None
    sgst_amount: Optional[float] = None
    igst_amount: Optional[float] = None
    discount_amount: Optional[float] = None
    additional_charges: Optional[float] = None
    round_off: Optional[float] = None
    total_amount: Optional[float] = None
    items: Optional[List[InvoiceItemUpdate]] = None


class InvoiceDecisionRequest(BaseModel):
    action: Literal["approve", "reject"]
    reason: Optional[str] = Field(default=None, max_length=500)
    force_approve: bool = Field(
        default=False,
        description="Admin-only override is NOT permitted when validation errors remain unless fixed.",
    )


class BulkActionRequest(BaseModel):
    invoice_ids: List[int] = Field(..., min_length=1, max_length=200)
    action: Literal["approve", "reject", "delete"]
    reason: Optional[str] = Field(default=None, max_length=500)
