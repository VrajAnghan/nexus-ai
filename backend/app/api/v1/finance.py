"""Financial Intelligence v1 API endpoints."""

import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.security import AuthContext, get_current_auth, require_role
from app.database.connection import get_db
from app.database.repositories.audit import log_audit_event
from app.services.financial_intelligence import (
    auto_categorize_invoices,
    compute_finance_summary,
    create_budget,
    delete_budget,
    generate_finance_insights,
    list_budgets_with_spend,
)

router = APIRouter(prefix="/finance", tags=["Financial Intelligence"])


class FinanceInsightsRequest(BaseModel):
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    question: Optional[str] = Field(default=None, max_length=1000)


class BudgetCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    category: Optional[str] = Field(default=None, max_length=80)
    period: Literal["monthly", "quarterly", "yearly"] = "monthly"
    year: int = Field(..., ge=1900, le=2100)
    month: Optional[int] = Field(default=None, ge=1, le=12)
    limit_amount: float = Field(..., gt=0)
    alert_threshold_pct: float = Field(default=80.0, gt=0, le=200)
    notes: str = Field(default="", max_length=500)


@router.get("/summary")
def get_finance_summary(
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    return compute_finance_summary(
        conn,
        workspace_id=auth.workspace_id,
        currency=auth.currency,
        year=year,
    )


@router.post("/insights")
def post_finance_insights(
    payload: FinanceInsightsRequest,
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    return generate_finance_insights(
        conn,
        workspace_id=auth.workspace_id,
        currency=auth.currency,
        year=payload.year,
        question=payload.question,
    )


@router.post("/auto-categorize")
def post_auto_categorize(
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    updated = auto_categorize_invoices(conn, workspace_id=auth.workspace_id)
    if updated > 0:
        log_audit_event(
            conn,
            workspace_id=auth.workspace_id,
            user_id=auth.user_id,
            user_name=auth.full_name,
            module="finance",
            action="finance.auto_categorize",
            entity_type="invoice",
            summary=f"Auto-categorized {updated} previously uncategorized invoice(s).",
            details={"updated_count": updated},
        )
    return {"updated_count": updated}


@router.get("/budgets")
def get_budgets(
    year: Optional[int] = Query(default=None, ge=1900, le=2100),
    auth: AuthContext = Depends(get_current_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> list:
    return list_budgets_with_spend(conn, workspace_id=auth.workspace_id, year=year)


@router.post("/budgets", status_code=201)
def post_budget(
    payload: BudgetCreateRequest,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    if payload.period == "monthly" and payload.month is None:
        raise HTTPException(status_code=422, detail="Month (1-12) is required for monthly budgets.")
    if payload.period == "quarterly" and payload.month is not None and not (1 <= payload.month <= 4):
        raise HTTPException(status_code=422, detail="Quarter value for quarterly budgets must be between 1 and 4.")
    budget = create_budget(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        name=payload.name,
        category=payload.category,
        period=payload.period,
        year=payload.year,
        month=payload.month,
        limit_amount=payload.limit_amount,
        alert_threshold_pct=payload.alert_threshold_pct,
        notes=payload.notes,
    )
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="finance",
        action="budget.created",
        entity_type="budget",
        entity_id=budget["id"],
        summary=f"Created budget '{budget['name']}' ({budget['period']}, {auth.currency} {budget['limit_amount']:,.2f}).",
    )
    return budget


@router.delete("/budgets/{budget_id}")
def remove_budget(
    budget_id: int,
    auth: AuthContext = Depends(require_role("Manager")),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    deleted = delete_budget(conn, workspace_id=auth.workspace_id, budget_id=budget_id)
    if deleted is None:
        raise HTTPException(status_code=404, detail=f"Budget #{budget_id} not found.")
    log_audit_event(
        conn,
        workspace_id=auth.workspace_id,
        user_id=auth.user_id,
        user_name=auth.full_name,
        module="finance",
        action="budget.deleted",
        entity_type="budget",
        entity_id=budget_id,
        summary=f"Deleted budget '{deleted['name']}'.",
    )
    return {"success": True, "deleted_id": budget_id}
