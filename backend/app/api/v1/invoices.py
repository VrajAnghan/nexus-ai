"""Invoice Intelligence v1 API endpoints."""

import asyncio
import hashlib
import logging
from pathlib import Path
import sqlite3
from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings
from app.core.events import emit_event
from app.core.security import AuthContext, get_current_auth, require_role
from app.core.supabase_storage import ensure_local_file, upload_object
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.database.repositories.invoices import (
    check_duplicate_invoice,
    delete_invoice,
    get_invoice_by_id,
    query_invoices,
    save_invoice,
    update_invoice,
    update_invoice_status,
)
from app.schemas.common import PaginatedResponse
from app.schemas.invoice import (
    BatchFileResult,
    BatchUploadResponse,
    BulkActionRequest,
    ExtractedInvoice,
    InvoiceDecisionRequest,
    InvoiceRecord,
    InvoiceUpdateRequest,
    NormalizedInvoice,
    NormalizedItem,
    UploadProcessResponse,
)
from app.services.invoice.gemini_extractor import (
    FileValidationError,
    GeminiServiceError,
    InvoiceGeminiExtractor,
    MIME_MAP,
    validate_invoice_file,
)
from app.services.invoice.normalizer import (
    InvoiceExtractionError,
    clean_optional_str,
    infer_category,
    normalize_date,
    normalize_gstin,
    parse_and_normalize_invoice,
    parse_decimal,
)
from app.services.invoice.validator import validate_invoice

router = APIRouter(prefix="/invoices", tags=["Invoice Intelligence"])
logger = logging.getLogger("nexus.invoice.api")


def _store_file(settings: Settings, filename: str, content: bytes) -> str:
    settings.invoice_upload_dir_path.mkdir(parents=True, exist_ok=True)
    ext = Path(filename).suffix.lower()
    stored_name = f"{uuid.uuid4().hex}{ext}"
    dest = settings.invoice_upload_dir_path / stored_name
    dest.write_bytes(content)
    upload_object(
        settings.SUPABASE_FILES_BUCKET,
        f"invoices/{stored_name}",
        content,
        content_type=MIME_MAP.get(ext, "application/octet-stream"),
        settings=settings,
    )
    return str(dest)


async def process_single_invoice_upload(
    file: UploadFile,
    *,
    settings: Settings,
    conn: sqlite3.Connection,
    extractor: InvoiceGeminiExtractor,
    auth: AuthContext,
) -> UploadProcessResponse:
    filename = file.filename or "unnamed"
    try:
        content = await file.read()
        mime_type = validate_invoice_file(
            filename=filename,
            content=content,
            allowed_extensions=settings.INVOICE_ALLOWED_EXTENSIONS,
            max_file_size_bytes=settings.max_invoice_size_bytes,
        )
        file_hash = hashlib.sha256(content).hexdigest()
        raw_json = extractor.extract_raw_json(content, mime_type, ExtractedInvoice)
        normalized = parse_and_normalize_invoice(raw_json)
        validation = validate_invoice(
            normalized,
            is_duplicate_fn=lambda g, inv_no, v: check_duplicate_invoice(conn, auth.workspace_id, g, inv_no, v),
        )

        invoice_id = None
        saved = False
        if not validation.is_duplicate:
            stored_path = _store_file(settings, filename, content)
            try:
                rec = save_invoice(
                    conn,
                    workspace_id=auth.workspace_id,
                    invoice=normalized,
                    validation=validation,
                    file_path=stored_path,
                    file_hash=file_hash,
                    created_by=auth.user_id,
                )
                invoice_id = rec.id
                saved = True
                log_audit_event(
                    conn,
                    workspace_id=auth.workspace_id,
                    user_id=auth.user_id,
                    user_name=auth.full_name,
                    module="invoice",
                    action="invoice.uploaded",
                    entity_type="invoice",
                    entity_id=rec.id,
                    summary=f"Uploaded '{filename}' → Invoice #{rec.id} ({rec.status}).",
                    details={"vendor": rec.vendor_name, "total_amount": rec.total_amount},
                )
                label = f"Invoice #{rec.id} ({rec.invoice_number or filename})"
                emit_event(
                    conn,
                    workspace_id=auth.workspace_id,
                    event_type="invoice.uploaded",
                    entity_type="invoice",
                    entity_id=str(rec.id),
                    payload={"label": label, "vendor_name": rec.vendor_name, "status": rec.status},
                )
                if rec.validation_errors:
                    emit_event(
                        conn,
                        workspace_id=auth.workspace_id,
                        event_type="invoice.validation_failed",
                        entity_type="invoice",
                        entity_id=str(rec.id),
                        payload={"label": label, "errors": rec.validation_errors},
                    )
            except sqlite3.IntegrityError:
                Path(stored_path).unlink(missing_ok=True)
                validation.is_duplicate = True
                validation.status = "Needs Review"
                validation.validation_errors.append(
                    f"Duplicate invoice detected for invoice number '{normalized.invoice_number}'."
                )

        return UploadProcessResponse(
            success=True,
            invoice_id=invoice_id,
            saved=saved,
            is_duplicate=validation.is_duplicate,
            filename=filename,
            mime_type=mime_type,
            status=validation.status,
            validation_errors=validation.validation_errors,
            warnings=validation.warnings,
            invoice=normalized,
        )
    finally:
        await file.close()


@router.get("", response_model=PaginatedResponse[InvoiceRecord])
def list_invoices_paginated(
    search: Optional[str] = Query(default=None),
    vendor: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    min_amount: Optional[float] = Query(default=None, ge=0),
    max_amount: Optional[float] = Query(default=None, ge=0),
    sort_by: str = Query(default="id"),
    sort_order: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> PaginatedResponse[InvoiceRecord]:
    items, total = query_invoices(
        conn,
        workspace_id=auth.workspace_id,
        search=search,
        vendor=vendor,
        status=status,
        category=category,
        start_date=start_date,
        end_date=end_date,
        min_amount=min_amount,
        max_amount=max_amount,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedResponse[InvoiceRecord](
        items=items, total=total, page=page, page_size=page_size, total_pages=total_pages
    )


@router.get("/facets")
def invoice_facets(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    vendors = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT vendor_name FROM invoices WHERE workspace_id = ? AND vendor_name IS NOT NULL ORDER BY LOWER(vendor_name)",
            (auth.workspace_id,),
        ).fetchall()
    ]
    categories = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT category FROM invoices WHERE workspace_id = ? AND category IS NOT NULL ORDER BY LOWER(category)",
            (auth.workspace_id,),
        ).fetchall()
    ]
    return {"vendors": vendors, "categories": categories}


@router.post("/upload", response_model=UploadProcessResponse)
async def upload_invoice(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> UploadProcessResponse:
    extractor = InvoiceGeminiExtractor(settings=settings)
    try:
        return await process_single_invoice_upload(
            file, settings=settings, conn=conn, extractor=extractor, auth=auth
        )
    except (FileValidationError, GeminiServiceError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except InvoiceExtractionError as exc:
        raise HTTPException(status_code=502, detail=exc.message)


@router.post("/upload/batch", response_model=BatchUploadResponse)
async def upload_batch(
    files: List[UploadFile] = File(...),
    settings: Settings = Depends(get_settings),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> BatchUploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")
    extractor = InvoiceGeminiExtractor(settings=settings)
    results: List[BatchFileResult] = []
    for idx, f in enumerate(files):
        fname = f.filename or "unnamed"
        try:
            out = await process_single_invoice_upload(
                f, settings=settings, conn=conn, extractor=extractor, auth=auth
            )
            results.append(
                BatchFileResult(
                    filename=out.filename,
                    success=True,
                    invoice_id=out.invoice_id,
                    saved=out.saved,
                    is_duplicate=out.is_duplicate,
                    status=out.status,
                    validation_errors=out.validation_errors,
                    warnings=out.warnings,
                    invoice=out.invoice,
                )
            )
        except (FileValidationError, GeminiServiceError, InvoiceExtractionError) as exc:
            results.append(BatchFileResult(filename=fname, success=False, error=exc.message))
        except Exception as exc:
            logger.exception("Unexpected error processing invoice '%s'", fname)
            results.append(BatchFileResult(filename=fname, success=False, error=f"Processing error ({type(exc).__name__}): {exc}"))
        if len(files) > 5 and idx < len(files) - 1:
            await asyncio.sleep(0.5)

    succeeded = sum(1 for r in results if r.success)
    return BatchUploadResponse(
        success=succeeded > 0,
        total_files=len(results),
        succeeded=succeeded,
        failed=len(results) - succeeded,
        approved=sum(1 for r in results if r.success and r.status == "Approved"),
        needs_review=sum(1 for r in results if r.success and r.status == "Needs Review"),
        results=results,
    )


@router.post("/bulk-action")
def bulk_action(
    payload: BulkActionRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    if payload.action == "delete" and auth.role != "Admin":
        raise HTTPException(status_code=403, detail="Admin role is required to delete invoices.")
    succeeded = []
    failed = []
    for inv_id in payload.invoice_ids:
        rec = get_invoice_by_id(conn, inv_id, workspace_id=auth.workspace_id)
        if not rec:
            failed.append({"invoice_id": inv_id, "error": "Not found."})
            continue
        if payload.action == "approve":
            if rec.validation_errors:
                failed.append({"invoice_id": inv_id, "error": "Unresolved validation errors."})
                continue
            update_invoice_status(conn, workspace_id=auth.workspace_id, invoice_id=inv_id, status="Approved", rejection_reason=None, reviewed_by=auth.user_id)
            succeeded.append(inv_id)
        elif payload.action == "reject":
            update_invoice_status(conn, workspace_id=auth.workspace_id, invoice_id=inv_id, status="Rejected", rejection_reason=payload.reason, reviewed_by=auth.user_id)
            succeeded.append(inv_id)
        elif payload.action == "delete":
            delete_invoice(conn, inv_id, workspace_id=auth.workspace_id)
            if rec.file_path:
                try:
                    Path(rec.file_path).unlink(missing_ok=True)
                except OSError:
                    pass
            succeeded.append(inv_id)
    if succeeded:
        log_audit_event(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            user_name=auth.full_name,
            module="invoice",
            action=f"invoice.bulk_{payload.action}",
            entity_type="invoice",
            summary=f"Bulk {payload.action} applied to {len(succeeded)} invoice(s).",
            details={"invoice_ids": succeeded},
        )
    return {"succeeded": succeeded, "failed": failed}


@router.get("/{invoice_id}", response_model=InvoiceRecord)
def get_invoice(
    invoice_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> InvoiceRecord:
    rec = get_invoice_by_id(conn, invoice_id, workspace_id=auth.workspace_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Invoice #{invoice_id} not found.")
    return rec


@router.get("/{invoice_id}/file")
def preview_invoice_file(
    invoice_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
):
    rec = get_invoice_by_id(conn, invoice_id, workspace_id=auth.workspace_id)
    if not rec or not rec.file_path:
        raise HTTPException(status_code=404, detail="Invoice file not available.")
    target = Path(rec.file_path).resolve()
    if not ensure_local_file(target, f"invoices/{target.name}"):
        raise HTTPException(status_code=404, detail="Stored file not found.")
    return FileResponse(str(target), media_type=MIME_MAP.get(target.suffix.lower(), "application/octet-stream"))


@router.get("/{invoice_id}/activity")
def invoice_activity(
    invoice_id: int,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    rows = conn.execute(
        """
        SELECT id, user_name, action, summary, created_at
        FROM audit_logs
        WHERE workspace_id = ? AND entity_type = 'invoice' AND entity_id = ?
        ORDER BY id DESC LIMIT 50
        """,
        (auth.workspace_id, str(invoice_id)),
    ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.patch("/{invoice_id}", response_model=InvoiceRecord)
def patch_invoice(
    invoice_id: int,
    payload: InvoiceUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> InvoiceRecord:
    existing = get_invoice_by_id(conn, invoice_id, workspace_id=auth.workspace_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Invoice #{invoice_id} not found.")

    raw_date = clean_optional_str(payload.invoice_date if payload.invoice_date is not None else existing.invoice_date)
    raw_due = clean_optional_str(payload.due_date if payload.due_date is not None else existing.due_date)
    items_src = payload.items if payload.items is not None else existing.items
    norm_items = [
        NormalizedItem(
            item_name=clean_optional_str(it.item_name),
            quantity=parse_decimal(it.quantity),
            unit_price=parse_decimal(it.unit_price),
            gst_rate=parse_decimal(getattr(it, "gst_rate", None)),
            tax_amount=parse_decimal(getattr(it, "tax_amount", None)),
            item_amount=parse_decimal(it.item_amount),
        )
        for it in items_src
    ]
    vendor_name = clean_optional_str(payload.vendor_name if payload.vendor_name is not None else existing.vendor_name)
    category_in = clean_optional_str(payload.category if payload.category is not None else existing.category)
    normalized = NormalizedInvoice(
        vendor_name=vendor_name,
        invoice_number=clean_optional_str(payload.invoice_number if payload.invoice_number is not None else existing.invoice_number),
        invoice_date=normalize_date(raw_date),
        raw_invoice_date=raw_date,
        due_date=normalize_date(raw_due),
        raw_due_date=raw_due,
        gstin=normalize_gstin(payload.gstin if payload.gstin is not None else existing.gstin),
        billing_address=clean_optional_str(payload.billing_address if payload.billing_address is not None else existing.billing_address),
        shipping_address=clean_optional_str(payload.shipping_address if payload.shipping_address is not None else existing.shipping_address),
        category=infer_category(category_in, norm_items, vendor_name),
        currency=(payload.currency or existing.currency or "INR").upper(),
        gst_rate=parse_decimal(payload.gst_rate if payload.gst_rate is not None else existing.gst_rate),
        subtotal=parse_decimal(payload.subtotal if payload.subtotal is not None else existing.subtotal),
        gst_amount=parse_decimal(payload.gst_amount if payload.gst_amount is not None else existing.gst_amount),
        cgst_amount=parse_decimal(payload.cgst_amount if payload.cgst_amount is not None else existing.cgst_amount),
        sgst_amount=parse_decimal(payload.sgst_amount if payload.sgst_amount is not None else existing.sgst_amount),
        igst_amount=parse_decimal(payload.igst_amount if payload.igst_amount is not None else existing.igst_amount),
        discount_amount=parse_decimal(payload.discount_amount if payload.discount_amount is not None else existing.discount_amount),
        additional_charges=parse_decimal(payload.additional_charges if payload.additional_charges is not None else existing.additional_charges),
        round_off=parse_decimal(payload.round_off if payload.round_off is not None else existing.round_off, allow_negative=True),
        total_amount=parse_decimal(payload.total_amount if payload.total_amount is not None else existing.total_amount),
        items=norm_items,
    )
    validation = validate_invoice(
        normalized,
        is_duplicate_fn=lambda g, inv_no, v: check_duplicate_invoice(
            conn, auth.workspace_id, g, inv_no, v, exclude_invoice_id=invoice_id
        ),
    )
    try:
        updated = update_invoice(
            conn,
            workspace_id=auth.workspace_id,
            invoice_id=invoice_id,
            invoice=normalized,
            validation=validation,
            reviewed_by=auth.user_id,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Another invoice already uses this GSTIN and invoice number.")
    assert updated is not None
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="invoice",
        action="invoice.updated",
        entity_type="invoice",
        entity_id=invoice_id,
        summary=f"Updated & re-validated Invoice #{invoice_id} → {updated.status}.",
    )
    return updated


@router.post("/{invoice_id}/decision", response_model=InvoiceRecord)
def decide_invoice(
    invoice_id: int,
    payload: InvoiceDecisionRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> InvoiceRecord:
    existing = get_invoice_by_id(conn, invoice_id, workspace_id=auth.workspace_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Invoice #{invoice_id} not found.")
    if payload.action == "approve":
        if existing.validation_errors:
            raise HTTPException(
                status_code=422,
                detail="Cannot approve an invoice with unresolved validation errors: "
                + "; ".join(existing.validation_errors),
            )
        updated = update_invoice_status(
            conn, workspace_id=auth.workspace_id, invoice_id=invoice_id, status="Approved", rejection_reason=None, reviewed_by=auth.user_id
        )
        action_name = "invoice.approved"
        summary = f"Approved Invoice #{invoice_id} ({existing.invoice_number or 'N/A'})."
    else:
        updated = update_invoice_status(
            conn, workspace_id=auth.workspace_id, invoice_id=invoice_id, status="Rejected", rejection_reason=payload.reason, reviewed_by=auth.user_id
        )
        action_name = "invoice.rejected"
        summary = f"Rejected Invoice #{invoice_id} ({existing.invoice_number or 'N/A'})."
    assert updated is not None
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="invoice",
        action=action_name,
        entity_type="invoice",
        entity_id=invoice_id,
        summary=summary,
        details={"reason": payload.reason} if payload.reason else {},
    )
    if payload.action == "approve":
        emit_event(
            conn,
            workspace_id=auth.workspace_id,
            event_type="invoice.approved",
            entity_type="invoice",
            entity_id=str(invoice_id),
            payload={"label": f"Invoice #{invoice_id} ({existing.invoice_number or 'N/A'})"},
        )
    return updated


@router.delete("/{invoice_id}")
def remove_invoice(
    invoice_id: int,
    auth: AuthContext = Depends(require_role("Admin")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    existing = get_invoice_by_id(conn, invoice_id, workspace_id=auth.workspace_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Invoice #{invoice_id} not found.")
    delete_invoice(conn, invoice_id, workspace_id=auth.workspace_id)
    if existing.file_path:
        try:
            Path(existing.file_path).unlink(missing_ok=True)
        except OSError:
            pass
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="invoice",
        action="invoice.deleted",
        entity_type="invoice",
        entity_id=invoice_id,
        summary=f"Deleted Invoice #{invoice_id} ({existing.invoice_number or 'N/A'}).",
    )
    return {"success": True, "deleted_invoice_id": invoice_id}
