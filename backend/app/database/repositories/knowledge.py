"""Workspace-scoped repository for knowledge collections, documents, and ingestion jobs."""

import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.core.security import utc_now_iso
from app.schemas.knowledge import CollectionRecord, DocumentJobRecord, DocumentRecord


def list_collections(conn: sqlite3.Connection, workspace_id: int) -> List[CollectionRecord]:
    rows = conn.execute(
        """
        SELECT c.*,
               COUNT(d.id) AS document_count,
               SUM(CASE WHEN d.status = 'indexed' THEN 1 ELSE 0 END) AS indexed_count
        FROM collections c
        LEFT JOIN documents d ON d.collection_id = c.id AND d.workspace_id = c.workspace_id
        WHERE c.workspace_id = ?
        GROUP BY c.id
        ORDER BY c.name ASC
        """,
        (workspace_id,),
    ).fetchall()
    return [
        CollectionRecord(
            id=int(r["id"]),
            workspace_id=int(r["workspace_id"]),
            name=r["name"],
            description=r["description"] or "",
            color=r["color"] or "#38BDF8",
            document_count=int(r["document_count"] or 0),
            indexed_count=int(r["indexed_count"] or 0),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


def get_collection_by_id(
    conn: sqlite3.Connection, collection_id: int, *, workspace_id: int
) -> Optional[CollectionRecord]:
    cols = list_collections(conn, workspace_id)
    for col in cols:
        if col.id == collection_id:
            return col
    return None


def get_or_create_default_collection(
    conn: sqlite3.Connection, workspace_id: int
) -> int:
    row = conn.execute(
        "SELECT id FROM collections WHERE workspace_id = ? ORDER BY CASE WHEN name='General' THEN 0 ELSE 1 END, id ASC LIMIT 1",
        (workspace_id,),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO collections (workspace_id, name, description, color, created_at, updated_at)
        VALUES (?, 'General', 'General organizational knowledge documents.', '#38BDF8', ?, ?)
        """,
        (workspace_id, now, now),
    )
    conn.commit()
    return int(cur.lastrowid)


def create_collection(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    name: str,
    description: str = "",
    color: str = "#38BDF8",
    created_by: Optional[int] = None,
) -> CollectionRecord:
    now = utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO collections (workspace_id, name, description, color, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (workspace_id, name.strip(), description.strip(), color, created_by, now, now),
    )
    conn.commit()
    rec = get_collection_by_id(conn, int(cur.lastrowid), workspace_id=workspace_id)
    assert rec is not None
    return rec


def update_collection(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    collection_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
    color: Optional[str] = None,
) -> Optional[CollectionRecord]:
    existing = get_collection_by_id(conn, collection_id, workspace_id=workspace_id)
    if existing is None:
        return None
    conn.execute(
        """
        UPDATE collections
        SET name = ?, description = ?, color = ?, updated_at = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (
            name.strip() if name is not None else existing.name,
            description.strip() if description is not None else existing.description,
            color if color is not None else existing.color,
            utc_now_iso(),
            collection_id,
            workspace_id,
        ),
    )
    conn.commit()
    return get_collection_by_id(conn, collection_id, workspace_id=workspace_id)


def delete_collection(
    conn: sqlite3.Connection, collection_id: int, *, workspace_id: int
) -> bool:
    cur = conn.execute(
        "DELETE FROM collections WHERE id = ? AND workspace_id = ?",
        (collection_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0


def _row_to_document(row: sqlite3.Row) -> DocumentRecord:
    storage_path = row["storage_path"]
    return DocumentRecord(
        id=row["id"],
        workspace_id=int(row["workspace_id"]),
        collection_id=row["collection_id"],
        collection_name=row["collection_name"] if "collection_name" in row.keys() else None,
        filename=row["filename"],
        original_filename=row["original_filename"],
        file_type=row["file_type"],
        file_size=int(row["file_size"] or 0),
        file_hash=row["file_hash"],
        has_file=bool(storage_path and Path(storage_path).exists()),
        status=row["status"],
        error_message=row["error_message"],
        chunks_count=int(row["chunks_count"] or 0),
        page_count=row["page_count"],
        version=int(row["version"] or 1),
        uploaded_at=row["uploaded_at"],
        updated_at=row["updated_at"],
        indexed_at=row["indexed_at"],
    )


def create_document(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    workspace_id: int,
    collection_id: Optional[int],
    filename: str,
    file_type: str,
    file_size: int,
    file_hash: Optional[str],
    storage_path: Optional[str],
    status: str = "processing",
    chunks_count: int = 0,
    page_count: Optional[int] = None,
    created_by: Optional[int] = None,
    indexed_at: Optional[str] = None,
    uploaded_at: Optional[str] = None,
) -> DocumentRecord:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO documents (
            id, workspace_id, collection_id, filename, original_filename,
            file_type, file_size, file_hash, storage_path, status,
            chunks_count, page_count, version, created_by,
            uploaded_at, updated_at, indexed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
        """,
        (
            doc_id,
            workspace_id,
            collection_id,
            filename,
            filename,
            file_type,
            file_size,
            file_hash,
            storage_path,
            status,
            chunks_count,
            page_count,
            created_by,
            uploaded_at or now,
            now,
            indexed_at,
        ),
    )
    conn.commit()
    rec = get_document_by_id(conn, doc_id, workspace_id=workspace_id)
    assert rec is not None
    return rec


def get_document_by_id(
    conn: sqlite3.Connection, doc_id: str, *, workspace_id: int
) -> Optional[DocumentRecord]:
    row = conn.execute(
        """
        SELECT d.*, c.name AS collection_name
        FROM documents d
        LEFT JOIN collections c ON c.id = d.collection_id
        WHERE d.id = ? AND d.workspace_id = ?
        """,
        (doc_id, workspace_id),
    ).fetchone()
    return _row_to_document(row) if row else None


def get_document_storage_path(
    conn: sqlite3.Connection, doc_id: str, *, workspace_id: int
) -> Optional[str]:
    row = conn.execute(
        "SELECT storage_path FROM documents WHERE id = ? AND workspace_id = ?",
        (doc_id, workspace_id),
    ).fetchone()
    return row["storage_path"] if row else None


def find_document_by_hash(
    conn: sqlite3.Connection, workspace_id: int, file_hash: str
) -> Optional[DocumentRecord]:
    if not file_hash:
        return None
    row = conn.execute(
        """
        SELECT d.*, c.name AS collection_name
        FROM documents d
        LEFT JOIN collections c ON c.id = d.collection_id
        WHERE d.workspace_id = ? AND d.file_hash = ? AND d.status IN ('indexed', 'processing')
        ORDER BY d.uploaded_at DESC
        LIMIT 1
        """,
        (workspace_id, file_hash),
    ).fetchone()
    return _row_to_document(row) if row else None


def list_documents(
    conn: sqlite3.Connection,
    *,
    workspace_id: int,
    search: Optional[str] = None,
    collection_id: Optional[int] = None,
    status: Optional[str] = None,
    file_type: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> Tuple[List[DocumentRecord], int]:
    clauses = ["d.workspace_id = ?"]
    params: List[Any] = [workspace_id]
    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(d.filename LIKE ? OR d.original_filename LIKE ?)")
        params.extend([like, like])
    if collection_id is not None:
        clauses.append("d.collection_id = ?")
        params.append(collection_id)
    if status and status != "all":
        clauses.append("d.status = ?")
        params.append(status)
    if file_type and file_type != "all":
        clauses.append("LOWER(d.file_type) = LOWER(?)")
        params.append(file_type.lstrip("."))

    where_sql = f"WHERE {' AND '.join(clauses)}"
    total = int(
        conn.execute(f"SELECT COUNT(*) AS cnt FROM documents d {where_sql}", params).fetchone()["cnt"]
    )
    offset = max(0, (page - 1) * page_size)
    rows = conn.execute(
        f"""
        SELECT d.*, c.name AS collection_name
        FROM documents d
        LEFT JOIN collections c ON c.id = d.collection_id
        {where_sql}
        ORDER BY d.uploaded_at DESC
        LIMIT ? OFFSET ?
        """,
        (*params, page_size, offset),
    ).fetchall()
    return [_row_to_document(r) for r in rows], total


def update_document_status(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    workspace_id: int,
    status: str,
    chunks_count: Optional[int] = None,
    page_count: Optional[int] = None,
    error_message: Optional[str] = None,
    increment_version: bool = False,
) -> None:
    now = utc_now_iso()
    sets = ["status = ?", "error_message = ?", "updated_at = ?"]
    params: List[Any] = [status, error_message, now]
    if chunks_count is not None:
        sets.append("chunks_count = ?")
        params.append(chunks_count)
    if page_count is not None:
        sets.append("page_count = ?")
        params.append(page_count)
    if status == "indexed":
        sets.append("indexed_at = ?")
        params.append(now)
    if increment_version:
        sets.append("version = version + 1")
    params.extend([doc_id, workspace_id])
    conn.execute(
        f"UPDATE documents SET {', '.join(sets)} WHERE id = ? AND workspace_id = ?",
        params,
    )
    conn.commit()


def update_document_metadata(
    conn: sqlite3.Connection,
    *,
    doc_id: str,
    workspace_id: int,
    filename: Optional[str] = None,
    collection_id: Optional[int] = None,
    update_collection: bool = False,
) -> Optional[DocumentRecord]:
    existing = get_document_by_id(conn, doc_id, workspace_id=workspace_id)
    if existing is None:
        return None
    new_name = filename.strip() if filename else existing.filename
    new_col = collection_id if update_collection else existing.collection_id
    conn.execute(
        """
        UPDATE documents SET filename = ?, collection_id = ?, updated_at = ?
        WHERE id = ? AND workspace_id = ?
        """,
        (new_name, new_col, utc_now_iso(), doc_id, workspace_id),
    )
    conn.commit()
    return get_document_by_id(conn, doc_id, workspace_id=workspace_id)


def delete_document_record(
    conn: sqlite3.Connection, doc_id: str, *, workspace_id: int
) -> bool:
    cur = conn.execute(
        "DELETE FROM documents WHERE id = ? AND workspace_id = ?",
        (doc_id, workspace_id),
    )
    conn.commit()
    return cur.rowcount > 0


def document_snapshot_hash(doc: DocumentRecord) -> str:
    payload = json.dumps(
        {
            "id": doc.id,
            "filename": doc.filename,
            "status": doc.status,
            "version": doc.version,
            "chunks_count": doc.chunks_count,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# Background processing job helpers
def create_job(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    workspace_id: int,
    document_id: str,
    job_type: str = "ingest",
) -> DocumentJobRecord:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO document_jobs (
            id, workspace_id, document_id, job_type, status, stage, progress, attempts, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'queued', 'queued', 0, 0, ?, ?)
        """,
        (job_id, workspace_id, document_id, job_type, now, now),
    )
    conn.commit()
    return DocumentJobRecord(
        id=job_id,
        document_id=document_id,
        job_type=job_type,
        status="queued",
        stage="queued",
        progress=0,
        attempts=0,
        error_message=None,
        created_at=now,
        updated_at=now,
        completed_at=None,
    )


def update_job(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    status: str,
    stage: str,
    progress: int,
    error_message: Optional[str] = None,
    increment_attempt: bool = False,
) -> None:
    now = utc_now_iso()
    completed = now if status in ("completed", "failed") else None
    att_sql = "attempts = attempts + 1," if increment_attempt else ""
    conn.execute(
        f"""
        UPDATE document_jobs
        SET {att_sql} status = ?, stage = ?, progress = ?, error_message = ?,
            updated_at = ?, completed_at = COALESCE(?, completed_at)
        WHERE id = ?
        """,
        (status, stage, progress, error_message, now, completed, job_id),
    )
    conn.commit()


def list_document_jobs(
    conn: sqlite3.Connection, workspace_id: int, document_id: Optional[str] = None, limit: int = 30
) -> List[DocumentJobRecord]:
    if document_id:
        rows = conn.execute(
            "SELECT * FROM document_jobs WHERE workspace_id = ? AND document_id = ? ORDER BY created_at DESC LIMIT ?",
            (workspace_id, document_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM document_jobs WHERE workspace_id = ? ORDER BY created_at DESC LIMIT ?",
            (workspace_id, limit),
        ).fetchall()
    return [
        DocumentJobRecord(
            id=r["id"],
            document_id=r["document_id"],
            job_type=r["job_type"],
            status=r["status"],
            stage=r["stage"],
            progress=int(r["progress"] or 0),
            attempts=int(r["attempts"] or 0),
            error_message=r["error_message"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
            completed_at=r["completed_at"],
        )
        for r in rows
    ]
