"""Vendor profiles, Decimal live aggregations, duplicate detection, and AI relationship summaries."""

from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.gemini_helper import generate_text
from app.core.security import utc_now_iso

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100")

_LEGAL_SUFFIX_RE = re.compile(
    r"\b(pvt|private|ltd|limited|llp|inc|incorporated|corp|corporation|co|company|enterprises|enterprise|traders|trader|services|service|solutions|solution|group)\b",
    re.IGNORECASE,
)


def _d(val: Any) -> Decimal:
    return Decimal(str(val)) if val is not None and val != "" else _ZERO


def _r(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def normalize_vendor_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _core_vendor_name(name: str) -> str:
    base = normalize_vendor_name(name)
    stripped = _LEGAL_SUFFIX_RE.sub("", base)
    return re.sub(r"\s+", " ", stripped).strip() or base


def _has_validation_errors(raw: Any) -> bool:
    if not raw:
        return False
    if isinstance(raw, list):
        return len(raw) > 0
    try:
        parsed = json.loads(str(raw))
        return isinstance(parsed, list) and len(parsed) > 0
    except (json.JSONDecodeError, TypeError):
        return False


def _aggregate_invoices_for_vendors(
    conn: sqlite3.Connection,
    workspace_id: int,
    vendor_rows: List[sqlite3.Row],
) -> Dict[int, Dict[str, Any]]:
    norm_to_vid: Dict[str, int] = {
        str(v["normalized_name"]): int(v["id"]) for v in vendor_rows
    }
    valid_vids: Set[int] = {int(v["id"]) for v in vendor_rows}

    agg: Dict[int, Dict[str, Any]] = {
        int(v["id"]): {
            "invoice_count": 0,
            "approved_count": 0,
            "needs_review_count": 0,
            "rejected_count": 0,
            "passed_validation": 0,
            "total_spend": _ZERO,
            "total_gst": _ZERO,
            "last_iso_date": None,
            "last_any_date": None,
        }
        for v in vendor_rows
    }

    inv_rows = conn.execute(
        """
        SELECT id, vendor_id, vendor_name, invoice_date, total_amount, gst_amount, status, validation_errors
        FROM invoices
        WHERE workspace_id = ?
        """,
        (workspace_id,),
    ).fetchall()

    for r in inv_rows:
        vid = int(r["vendor_id"]) if r["vendor_id"] is not None else None
        if vid is None or vid not in valid_vids:
            norm = normalize_vendor_name(str(r["vendor_name"] or ""))
            vid = norm_to_vid.get(norm)
        if vid is None or vid not in agg:
            continue

        entry = agg[vid]
        entry["invoice_count"] += 1
        st = str(r["status"] or "")
        if st == "Approved":
            entry["approved_count"] += 1
        elif st == "Needs Review":
            entry["needs_review_count"] += 1
        elif st == "Rejected":
            entry["rejected_count"] += 1

        if not _has_validation_errors(r["validation_errors"]):
            entry["passed_validation"] += 1

        entry["total_spend"] += _d(r["total_amount"])
        entry["total_gst"] += _d(r["gst_amount"])

        inv_date = str(r["invoice_date"] or "").strip()
        if inv_date:
            if ISO_DATE_RE.match(inv_date):
                if entry["last_iso_date"] is None or inv_date > entry["last_iso_date"]:
                    entry["last_iso_date"] = inv_date
            else:
                if entry["last_any_date"] is None or inv_date > entry["last_any_date"]:
                    entry["last_any_date"] = inv_date

    return agg


def _build_vendor_profile(row: sqlite3.Row, stats: Dict[str, Any]) -> Dict[str, Any]:
    count = int(stats["invoice_count"])
    total_spend = stats["total_spend"]
    total_gst = stats["total_gst"]
    avg = (total_spend / Decimal(count)) if count > 0 else _ZERO
    pass_rate = (
        (Decimal(stats["passed_validation"]) / Decimal(count)) * _HUNDRED
        if count > 0
        else Decimal("0.00")
    )
    stored_score = row["performance_score"]
    if stored_score is not None:
        perf_score: Optional[float] = round(float(stored_score), 1)
    elif count > 0:
        approved_rate = (Decimal(stats["approved_count"]) / Decimal(count)) * _HUNDRED
        computed = (pass_rate * Decimal("0.60")) + (approved_rate * Decimal("0.40"))
        perf_score = float(computed.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    else:
        perf_score = None

    return {
        "id": int(row["id"]),
        "workspace_id": int(row["workspace_id"]),
        "name": str(row["name"]),
        "gstin": row["gstin"],
        "email": row["email"],
        "phone": row["phone"],
        "address": row["address"],
        "website": row["website"],
        "category": row["category"],
        "payment_terms_days": int(row["payment_terms_days"]) if row["payment_terms_days"] is not None else 30,
        "status": str(row["status"] or "active"),
        "notes": str(row["notes"] or ""),
        "performance_score": perf_score,
        "invoice_count": count,
        "approved_count": int(stats["approved_count"]),
        "needs_review_count": int(stats["needs_review_count"]),
        "rejected_count": int(stats["rejected_count"]),
        "total_spend": _r(total_spend),
        "total_gst": _r(total_gst),
        "average_invoice_value": _r(avg),
        "last_invoice_date": stats["last_iso_date"] or stats["last_any_date"],
        "validation_pass_rate": _r(pass_rate),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def list_vendors(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    search: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    clauses = ["workspace_id = ?"]
    params: List[Any] = [workspace_id]

    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if category and category != "all":
        clauses.append("LOWER(COALESCE(category, '')) = LOWER(?)")
        params.append(category.strip())
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "(name LIKE ? OR COALESCE(gstin, '') LIKE ? OR COALESCE(email, '') LIKE ? OR COALESCE(category, '') LIKE ?)"
        )
        params.extend([like, like, like, like])

    rows = conn.execute(
        f"SELECT * FROM vendors WHERE {' AND '.join(clauses)} ORDER BY LOWER(name) ASC",
        params,
    ).fetchall()
    if not rows:
        return []

    agg = _aggregate_invoices_for_vendors(conn, workspace_id, rows)
    profiles = [_build_vendor_profile(r, agg[int(r["id"])]) for r in rows]
    profiles.sort(key=lambda p: (p["total_spend"], p["invoice_count"]), reverse=True)
    return profiles


def find_duplicate_vendors(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
) -> List[Dict[str, Any]]:
    profiles = list_vendors(conn, workspace_id=workspace_id)
    if len(profiles) < 2:
        return []

    by_id = {p["id"]: p for p in profiles}
    groups: List[Dict[str, Any]] = []
    seen_pairs: Set[Tuple[int, int]] = set()

    def _pair_key(a: int, b: int) -> Tuple[int, int]:
        return (a, b) if a < b else (b, a)

    def _mini(p: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": p["id"],
            "name": p["name"],
            "gstin": p["gstin"],
            "total_spend": p["total_spend"],
            "invoice_count": p["invoice_count"],
        }

    # 1. Shared GSTIN with different vendor names
    gstin_buckets: Dict[str, List[Dict[str, Any]]] = {}
    for p in profiles:
        g = (p["gstin"] or "").strip().upper()
        if g:
            gstin_buckets.setdefault(g, []).append(p)
    for g, bucket in gstin_buckets.items():
        distinct_names = {normalize_vendor_name(x["name"]) for x in bucket}
        if len(bucket) >= 2 and len(distinct_names) >= 2:
            groups.append(
                {
                    "reason": f"Shared GSTIN ({g}) across different vendor names",
                    "vendors": [_mini(x) for x in bucket],
                }
            )
            for i in range(len(bucket)):
                for j in range(i + 1, len(bucket)):
                    seen_pairs.add(_pair_key(bucket[i]["id"], bucket[j]["id"]))

    # 2. Matching core normalized names (ignoring punctuation/legal suffixes)
    norm_buckets: Dict[str, List[Dict[str, Any]]] = {}
    for p in profiles:
        core = _core_vendor_name(p["name"])
        if core:
            norm_buckets.setdefault(core, []).append(p)
    for core, bucket in norm_buckets.items():
        if len(bucket) >= 2:
            # Skip if every pair already covered by GSTIN group
            all_seen = all(
                _pair_key(bucket[i]["id"], bucket[j]["id"]) in seen_pairs
                for i in range(len(bucket))
                for j in range(i + 1, len(bucket))
            )
            if not all_seen:
                groups.append(
                    {
                        "reason": f"Matching normalized name ('{core}')",
                        "vendors": [_mini(x) for x in bucket],
                    }
                )
                for i in range(len(bucket)):
                    for j in range(i + 1, len(bucket)):
                        seen_pairs.add(_pair_key(bucket[i]["id"], bucket[j]["id"]))

    # 3. Fuzzy name similarity >= 0.85 via union-find
    parent: Dict[int, int] = {p["id"]: p["id"] for p in profiles}
    pair_scores: Dict[Tuple[int, int], float] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    fuzzy_hits = False
    for i in range(len(profiles)):
        a = profiles[i]
        na = normalize_vendor_name(a["name"])
        ca = _core_vendor_name(a["name"])
        for j in range(i + 1, len(profiles)):
            b = profiles[j]
            pk = _pair_key(a["id"], b["id"])
            if pk in seen_pairs:
                continue
            nb = normalize_vendor_name(b["name"])
            cb = _core_vendor_name(b["name"])
            ratio = max(
                SequenceMatcher(None, na, nb).ratio() if na and nb else 0.0,
                SequenceMatcher(None, ca, cb).ratio() if ca and cb else 0.0,
            )
            if ratio >= 0.85:
                union(a["id"], b["id"])
                pair_scores[pk] = ratio
                fuzzy_hits = True

    if fuzzy_hits:
        clusters: Dict[int, List[int]] = {}
        for p in profiles:
            clusters.setdefault(find(p["id"]), []).append(p["id"])
        for members in clusters.values():
            if len(members) < 2:
                continue
            max_ratio = max(
                pair_scores.get(_pair_key(members[i], members[j]), 0.0)
                for i in range(len(members))
                for j in range(i + 1, len(members))
            )
            if max_ratio >= 0.85:
                groups.append(
                    {
                        "reason": f"Fuzzy name match ({max_ratio * 100:.0f}% similarity)",
                        "vendors": [_mini(by_id[mid]) for mid in members],
                    }
                )

    return groups


def sync_vendors_from_invoices(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
) -> Dict[str, int]:
    now = utc_now_iso()
    rows = conn.execute(
        """
        SELECT id, vendor_id, vendor_name, gstin, category, billing_address
        FROM invoices
        WHERE workspace_id = ? AND vendor_name IS NOT NULL AND TRIM(vendor_name) != ''
        """,
        (workspace_id,),
    ).fetchall()

    synced = 0
    created = 0
    for r in rows:
        vname = str(r["vendor_name"]).strip()
        norm = normalize_vendor_name(vname)
        if not norm:
            continue
        existing = conn.execute(
            "SELECT id, gstin, category, address FROM vendors WHERE workspace_id = ? AND normalized_name = ?",
            (workspace_id, norm),
        ).fetchone()
        if existing is None:
            cur = conn.execute(
                """
                INSERT INTO vendors (
                    workspace_id, name, normalized_name, gstin, category, address, status, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'active', '', ?, ?)
                """,
                (workspace_id, vname, norm, r["gstin"], r["category"], r["billing_address"], now, now),
            )
            vid = int(cur.lastrowid)
            created += 1
        else:
            vid = int(existing["id"])
            updates = []
            params: List[Any] = []
            if not existing["gstin"] and r["gstin"]:
                updates.append("gstin = ?")
                params.append(r["gstin"])
            if not existing["category"] and r["category"]:
                updates.append("category = ?")
                params.append(r["category"])
            if not existing["address"] and r["billing_address"]:
                updates.append("address = ?")
                params.append(r["billing_address"])
            if updates:
                updates.append("updated_at = ?")
                params.append(now)
                params.append(vid)
                conn.execute(f"UPDATE vendors SET {', '.join(updates)} WHERE id = ?", params)

        if r["vendor_id"] is None or int(r["vendor_id"]) != vid:
            conn.execute(
                "UPDATE invoices SET vendor_id = ? WHERE id = ? AND workspace_id = ?",
                (vid, int(r["id"]), workspace_id),
            )
            synced += 1
        elif existing is None:
            synced += 1

    conn.commit()
    return {"synced": synced, "created_vendors": created}


def get_vendor_detail(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    vendor_id: int,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM vendors WHERE id = ? AND workspace_id = ?",
        (vendor_id, workspace_id),
    ).fetchone()
    if row is None:
        return None

    agg = _aggregate_invoices_for_vendors(conn, workspace_id, [row])
    profile = _build_vendor_profile(row, agg[vendor_id])

    inv_rows = conn.execute(
        """
        SELECT * FROM invoices
        WHERE workspace_id = ?
          AND (vendor_id = ? OR (vendor_id IS NULL AND LOWER(TRIM(COALESCE(vendor_name, ''))) = LOWER(TRIM(?))))
        ORDER BY COALESCE(invoice_date, created_at) DESC, id DESC
        """,
        (workspace_id, vendor_id, row["name"]),
    ).fetchall()

    # Fallback filter matching normalized_name exactly if vendor_id is null
    matched_rows = [
        ir
        for ir in inv_rows
        if (ir["vendor_id"] is not None and int(ir["vendor_id"]) == vendor_id)
        or (ir["vendor_id"] is None and normalize_vendor_name(str(ir["vendor_name"] or "")) == str(row["normalized_name"]))
    ]

    monthly: Dict[str, Dict[str, Any]] = {}
    invoices_out: List[Dict[str, Any]] = []
    for ir in matched_rows:
        try:
            val_errs = json.loads(ir["validation_errors"] or "[]")
            if not isinstance(val_errs, list):
                val_errs = []
        except (json.JSONDecodeError, TypeError):
            val_errs = []

        inv_date = str(ir["invoice_date"] or "")
        tot = _d(ir["total_amount"])
        sub = _d(ir["subtotal"])
        gst = _d(ir["gst_amount"])

        if ISO_DATE_RE.match(inv_date):
            m_key = inv_date[:7]
            me = monthly.setdefault(m_key, {"total": _ZERO, "subtotal": _ZERO, "gst": _ZERO, "count": 0})
            me["total"] += tot
            me["subtotal"] += sub
            me["gst"] += gst
            me["count"] += 1

        invoices_out.append(
            {
                "id": int(ir["id"]),
                "invoice_number": ir["invoice_number"],
                "invoice_date": ir["invoice_date"],
                "due_date": ir["due_date"],
                "gstin": ir["gstin"],
                "category": ir["category"],
                "subtotal": _r(sub) if ir["subtotal"] is not None else None,
                "gst_amount": _r(gst) if ir["gst_amount"] is not None else None,
                "total_amount": _r(tot) if ir["total_amount"] is not None else None,
                "status": str(ir["status"]),
                "validation_errors": val_errs,
                "created_at": str(ir["created_at"]),
            }
        )

    monthly_history = [
        {
            "month": m_key,
            "total_amount": _r(vals["total"]),
            "subtotal": _r(vals["subtotal"]),
            "gst_amount": _r(vals["gst"]),
            "invoice_count": int(vals["count"]),
        }
        for m_key, vals in sorted(monthly.items())
    ]

    return {
        "vendor": profile,
        "invoices": invoices_out,
        "monthly_history": monthly_history,
    }


def create_vendor(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    data: Dict[str, Any],
) -> Dict[str, Any]:
    name = str(data["name"]).strip()
    norm = normalize_vendor_name(name)
    if not norm:
        raise ValueError("Vendor name must contain alphanumeric characters.")
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO vendors (
            workspace_id, name, normalized_name, gstin, email, phone, address, website,
            category, payment_terms_days, status, notes, performance_score, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            workspace_id,
            name,
            norm,
            (data.get("gstin") or "").strip().upper() or None,
            (data.get("email") or "").strip() or None,
            (data.get("phone") or "").strip() or None,
            (data.get("address") or "").strip() or None,
            (data.get("website") or "").strip() or None,
            (data.get("category") or "").strip() or None,
            int(data.get("payment_terms_days") if data.get("payment_terms_days") is not None else 30),
            data.get("status") or "active",
            (data.get("notes") or "").strip(),
            data.get("performance_score"),
            now,
            now,
        ),
    )
    conn.commit()
    new_id = int(cur.lastrowid)
    detail = get_vendor_detail(conn, workspace_id=workspace_id, vendor_id=new_id)
    assert detail is not None
    return detail["vendor"]


def update_vendor(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    vendor_id: int,
    data: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    existing = conn.execute(
        "SELECT * FROM vendors WHERE id = ? AND workspace_id = ?",
        (vendor_id, workspace_id),
    ).fetchone()
    if existing is None:
        return None

    allowed = {
        "name",
        "gstin",
        "email",
        "phone",
        "address",
        "website",
        "category",
        "payment_terms_days",
        "status",
        "notes",
        "performance_score",
    }
    sets: List[str] = []
    params: List[Any] = []
    for k, v in data.items():
        if k not in allowed:
            continue
        if k == "name":
            clean_name = str(v).strip()
            norm = normalize_vendor_name(clean_name)
            if not norm:
                raise ValueError("Vendor name must contain alphanumeric characters.")
            sets.extend(["name = ?", "normalized_name = ?"])
            params.extend([clean_name, norm])
        elif k == "gstin":
            sets.append("gstin = ?")
            params.append(str(v).strip().upper() if v else None)
        elif k in ("email", "phone", "address", "website", "category"):
            sets.append(f"{k} = ?")
            params.append(str(v).strip() if v else None)
        elif k == "notes":
            sets.append("notes = ?")
            params.append(str(v).strip() if v is not None else "")
        else:
            sets.append(f"{k} = ?")
            params.append(v)

    if sets:
        sets.append("updated_at = ?")
        params.append(utc_now_iso())
        params.extend([vendor_id, workspace_id])
        conn.execute(
            f"UPDATE vendors SET {', '.join(sets)} WHERE id = ? AND workspace_id = ?",
            params,
        )
        conn.commit()

    detail = get_vendor_detail(conn, workspace_id=workspace_id, vendor_id=vendor_id)
    assert detail is not None
    return detail["vendor"]


def _compute_pricing_comparison(
    conn: sqlite3.Connection,
    workspace_id: int,
    vendor_id: int,
    vendor_profile: Dict[str, Any],
) -> Dict[str, Any]:
    all_profiles = list_vendors(conn, workspace_id=workspace_id)
    ws_total_spend = sum((_d(p["total_spend"]) for p in all_profiles), _ZERO)
    ws_total_inv = sum(p["invoice_count"] for p in all_profiles)
    ws_avg_inv = _r(ws_total_spend / Decimal(ws_total_inv)) if ws_total_inv > 0 else 0.0
    spend_share = (
        _r((_d(vendor_profile["total_spend"]) / ws_total_spend) * _HUNDRED)
        if ws_total_spend > _ZERO
        else 0.0
    )

    cat = vendor_profile["category"]
    peer_avg_inv = None
    peer_count = 0
    if cat:
        peers = [
            p
            for p in all_profiles
            if p["id"] != vendor_id and p["category"] and p["category"].lower() == cat.lower() and p["invoice_count"] > 0
        ]
        if peers:
            peer_count = len(peers)
            p_spend = sum((_d(p["total_spend"]) for p in peers), _ZERO)
            p_count = sum(p["invoice_count"] for p in peers)
            peer_avg_inv = _r(p_spend / Decimal(p_count)) if p_count > 0 else None

    # Compare unit prices of items supplied by this vendor vs other vendors
    item_rows = conn.execute(
        """
        SELECT i.vendor_id, i.vendor_name, LOWER(TRIM(it.item_name)) AS item_key,
               it.item_name, it.unit_price
        FROM invoice_items it
        JOIN invoices i ON i.id = it.invoice_id
        WHERE i.workspace_id = ?
          AND it.item_name IS NOT NULL AND TRIM(it.item_name) != ''
          AND it.unit_price IS NOT NULL AND it.unit_price > 0
        """,
        (workspace_id,),
    ).fetchall()

    this_items: Dict[str, List[Decimal]] = {}
    other_items: Dict[str, List[Decimal]] = {}
    display_names: Dict[str, str] = {}
    for ir in item_rows:
        key = str(ir["item_key"])
        display_names.setdefault(key, str(ir["item_name"]))
        price = _d(ir["unit_price"])
        if ir["vendor_id"] is not None and int(ir["vendor_id"]) == vendor_id:
            this_items.setdefault(key, []).append(price)
        else:
            other_items.setdefault(key, []).append(price)

    shared_item_comparisons: List[Dict[str, Any]] = []
    for key, prices in this_items.items():
        if key not in other_items:
            continue
        v_avg = sum(prices, _ZERO) / Decimal(len(prices))
        o_prices = other_items[key]
        o_avg = sum(o_prices, _ZERO) / Decimal(len(o_prices))
        diff_pct = _r(((v_avg - o_avg) / o_avg) * _HUNDRED) if o_avg > _ZERO else 0.0
        shared_item_comparisons.append(
            {
                "item": display_names[key],
                "vendor_avg_unit_price": _r(v_avg),
                "other_vendors_avg_unit_price": _r(o_avg),
                "variance_pct": diff_pct,
            }
        )

    return {
        "workspace_spend_share_pct": spend_share,
        "workspace_avg_invoice_value": ws_avg_inv,
        "category_peer_count": peer_count,
        "category_peer_avg_invoice_value": peer_avg_inv,
        "shared_item_pricing": shared_item_comparisons[:10],
    }


def generate_vendor_ai_summary(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    vendor_id: int,
    currency: str = "INR",
) -> Optional[Dict[str, str]]:
    detail = get_vendor_detail(conn, workspace_id=workspace_id, vendor_id=vendor_id)
    if detail is None:
        return None

    v = detail["vendor"]
    pricing = _compute_pricing_comparison(conn, workspace_id, vendor_id, v)

    fallback_lines = [
        f"{v['name']} ({v['category'] or 'Uncategorized'}, status: {v['status']}) accounts for "
        f"{v['invoice_count']} invoice(s) totaling {currency} {v['total_spend']:,.2f} "
        f"({pricing['workspace_spend_share_pct']:.1f}% of workspace spend), including {currency} {v['total_gst']:,.2f} GST.",
        f"Average invoice value is {currency} {v['average_invoice_value']:,.2f} vs workspace average "
        f"{currency} {pricing['workspace_avg_invoice_value']:,.2f}. Validation pass rate: {v['validation_pass_rate']:.1f}% "
        f"({v['approved_count']} approved, {v['needs_review_count']} needs review, {v['rejected_count']} rejected).",
    ]
    if pricing["category_peer_avg_invoice_value"] is not None:
        fallback_lines.append(
            f"Against {pricing['category_peer_count']} peer vendor(s) in {v['category']}, "
            f"peer average invoice value is {currency} {pricing['category_peer_avg_invoice_value']:,.2f}."
        )
    if pricing["shared_item_pricing"]:
        comps = ", ".join(
            f"{c['item']} ({currency} {c['vendor_avg_unit_price']:,.2f} vs {currency} {c['other_vendors_avg_unit_price']:,.2f}, {c['variance_pct']:+.1f}%)"
            for c in pricing["shared_item_pricing"][:3]
        )
        fallback_lines.append(f"Overlapping line-item pricing comparison: {comps}.")
    if v["last_invoice_date"]:
        fallback_lines.append(f"Most recent invoice date: {v['last_invoice_date']}.")
    fallback = "\n\n".join(fallback_lines)

    prompt = (
        f"Write a concise vendor relationship & pricing comparison summary ({currency}) for the vendor below. "
        "Highlight reliability, spend trend, pricing vs peers/shared items, and recommended next action. "
        "Use ONLY facts inside this JSON.\n\n"
        f"{json.dumps({'vendor': v, 'monthly_history': detail['monthly_history'], 'pricing_comparison': pricing}, ensure_ascii=False)}"
    )
    text = generate_text(
        prompt,
        system_instruction=(
            "You are NEXUS AI Procurement Analyst. Be crisp, objective, and grounded strictly in the provided data. "
            "Never fabricate contract terms or pricing."
        ),
        temperature=0.15,
        fallback=fallback,
    )
    return {"summary": text}
