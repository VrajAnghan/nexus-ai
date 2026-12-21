"""Workspace- and collection-scoped ChromaDB vector store with legacy doc sync."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.core.config import Settings, get_settings
from app.services.knowledge.chunking import DocumentChunk

logger = logging.getLogger("nexus.knowledge.vector_store")


class VectorStoreError(Exception):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_name: str
    workspace_id: int
    collection_id: Optional[int]
    page_number: Optional[int]
    chunk_index: int
    text: str
    similarity_score: float


class VectorStore:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.settings.ensure_directories()
        try:
            self._client = chromadb.PersistentClient(
                path=str(self.settings.chroma_db_dir_path),
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            self._collection = self._client.get_or_create_collection(
                name=self.settings.CHROMA_COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            raise VectorStoreError(f"Failed to initialize ChromaDB: {exc}") from exc

    def count_chunks(self) -> int:
        try:
            return self._collection.count()
        except Exception as exc:
            raise VectorStoreError(f"Failed to count chunks: {exc}") from exc

    def sync_legacy_documents_to_db(
        self,
        conn: sqlite3.Connection,
        *,
        default_workspace_id: int,
        default_collection_id: int,
    ) -> int:
        """Import pre-existing ChromaDB documents into SQLite metadata without re-embedding."""
        try:
            total = self._collection.count()
            if total == 0:
                return 0
            data = self._collection.get(include=["metadatas"])
        except Exception as exc:
            logger.warning("Skipping ChromaDB legacy sync: %s", exc)
            return 0

        ids = data.get("ids") or []
        metadatas = data.get("metadatas") or []

        docs_map: Dict[str, Dict[str, Any]] = {}
        ids_to_patch: List[str] = []
        metas_to_patch: List[Dict[str, Any]] = []

        for cid, meta in zip(ids, metadatas):
            if not meta:
                continue
            doc_id = str(meta.get("document_id", ""))
            if not doc_id:
                continue

            patched = False
            new_meta = dict(meta)
            if "workspace_id" not in new_meta:
                new_meta["workspace_id"] = int(default_workspace_id)
                patched = True
            if "collection_id" not in new_meta:
                new_meta["collection_id"] = int(default_collection_id)
                patched = True
            if patched:
                ids_to_patch.append(cid)
                metas_to_patch.append(new_meta)

            page_no = meta.get("page_number", -1)
            page_int = int(page_no) if page_no is not None and int(page_no) > 0 else None
            entry = docs_map.setdefault(
                doc_id,
                {
                    "document_id": doc_id,
                    "workspace_id": int(new_meta["workspace_id"]),
                    "collection_id": int(new_meta["collection_id"]),
                    "filename": str(meta.get("document_name", "unknown")),
                    "file_type": str(meta.get("file_type", "pdf")),
                    "file_size": int(meta.get("file_size", 0)),
                    "file_hash": meta.get("file_hash"),
                    "uploaded_at": str(meta.get("uploaded_at", datetime.now(timezone.utc).isoformat())),
                    "chunks_count": 0,
                    "max_page": 0,
                },
            )
            entry["chunks_count"] += 1
            if page_int and page_int > entry["max_page"]:
                entry["max_page"] = page_int

        if ids_to_patch:
            try:
                self._collection.update(ids=ids_to_patch, metadatas=metas_to_patch)
            except Exception as exc:
                logger.warning("Failed to tag legacy ChromaDB chunk metadata: %s", exc)

        imported = 0
        upload_dir = self.settings.knowledge_upload_dir_path
        for doc_id, info in docs_map.items():
            exists = conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if exists is not None:
                continue
            # Match original file on disk if preserved in knowledge-assistant uploads
            matches = list(upload_dir.glob(f"{doc_id}_*"))
            storage_path = str(matches[0]) if matches else None
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO documents (
                    id, workspace_id, collection_id, filename, original_filename,
                    file_type, file_size, file_hash, storage_path, status,
                    chunks_count, page_count, version, uploaded_at, updated_at, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'indexed', ?, ?, 1, ?, ?, ?)
                """,
                (
                    doc_id,
                    info["workspace_id"],
                    info["collection_id"],
                    info["filename"],
                    info["filename"],
                    info["file_type"],
                    info["file_size"],
                    info["file_hash"],
                    storage_path,
                    info["chunks_count"],
                    info["max_page"] or None,
                    info["uploaded_at"],
                    now,
                    info["uploaded_at"],
                ),
            )
            imported += 1
        if imported > 0:
            conn.commit()
            logger.info("Imported %d legacy ChromaDB document(s) into SQLite metadata.", imported)
        return imported

    def add_chunks(
        self,
        *,
        chunks: List[DocumentChunk],
        embeddings: List[List[float]],
        workspace_id: int,
        collection_id: Optional[int],
        file_size: int,
        file_type: str,
        file_hash: str,
    ) -> int:
        if not chunks:
            return 0
        if len(chunks) != len(embeddings):
            raise VectorStoreError("Chunk count does not match embedding count.")
        uploaded_at = datetime.now(timezone.utc).isoformat()
        ids = [c.chunk_id for c in chunks]
        documents = [c.text for c in chunks]
        metadatas: List[Dict[str, Any]] = [
            {
                "document_id": c.document_id,
                "document_name": c.document_name,
                "workspace_id": int(workspace_id),
                "collection_id": int(collection_id) if collection_id is not None else -1,
                "chunk_id": c.chunk_id,
                "chunk_index": c.chunk_index,
                "page_number": c.page_number if c.page_number is not None else -1,
                "token_count": c.token_count,
                "file_size": file_size,
                "file_type": file_type,
                "file_hash": file_hash,
                "uploaded_at": uploaded_at,
            }
            for c in chunks
        ]
        try:
            self._collection.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)
            return len(chunks)
        except Exception as exc:
            raise VectorStoreError(f"Failed to store embeddings in ChromaDB: {exc}") from exc

    def update_document_metadata(
        self,
        *,
        document_id: str,
        workspace_id: int,
        document_name: Optional[str] = None,
        collection_id: Optional[int] = None,
    ) -> None:
        try:
            res = self._collection.get(
                where={"$and": [{"document_id": document_id}, {"workspace_id": int(workspace_id)}]},
                include=["metadatas"],
            )
            ids = res.get("ids") or []
            metas = res.get("metadatas") or []
            if not ids:
                return
            updated = []
            for m in metas:
                nm = dict(m or {})
                if document_name is not None:
                    nm["document_name"] = document_name
                if collection_id is not None:
                    nm["collection_id"] = int(collection_id)
                updated.append(nm)
            self._collection.update(ids=ids, metadatas=updated)
        except Exception as exc:
            logger.warning("Failed updating Chroma metadata for %s: %s", document_id, exc)

    def get_document_chunks(
        self, document_id: str, *, workspace_id: int
    ) -> List[Dict[str, Any]]:
        try:
            res = self._collection.get(
                where={"$and": [{"document_id": document_id}, {"workspace_id": int(workspace_id)}]},
                include=["documents", "metadatas"],
            )
        except Exception as exc:
            raise VectorStoreError(f"Failed to load chunks: {exc}") from exc

        rows: List[Dict[str, Any]] = []
        for cid, text, meta in zip(res.get("ids") or [], res.get("documents") or [], res.get("metadatas") or []):
            meta = meta or {}
            rp = meta.get("page_number", -1)
            rows.append(
                {
                    "chunk_id": str(cid),
                    "document_id": str(meta.get("document_id", document_id)),
                    "document_name": str(meta.get("document_name", "unknown")),
                    "page_number": int(rp) if rp is not None and int(rp) > 0 else None,
                    "chunk_index": int(meta.get("chunk_index", 0)),
                    "token_count": int(meta.get("token_count", 0)),
                    "text": str(text or ""),
                }
            )
        rows.sort(key=lambda r: r["chunk_index"])
        return rows

    def delete_document(self, document_id: str, *, workspace_id: Optional[int] = None) -> bool:
        try:
            where: Dict[str, Any] = (
                {"$and": [{"document_id": document_id}, {"workspace_id": int(workspace_id)}]}
                if workspace_id is not None
                else {"document_id": document_id}
            )
            existing = self._collection.get(where=where, include=[])
            ids = existing.get("ids") or []
            if not ids:
                return False
            self._collection.delete(ids=ids)
            return True
        except Exception as exc:
            raise VectorStoreError(f"Failed to delete document '{document_id}': {exc}") from exc

    def similarity_search(
        self,
        *,
        query_embedding: List[float],
        workspace_id: int,
        collection_ids: Optional[List[int]] = None,
        document_ids: Optional[List[str]] = None,
        top_k: int = 5,
        similarity_threshold: float = 0.35,
    ) -> List[RetrievedChunk]:
        try:
            total = self._collection.count()
            if total == 0:
                return []

            conditions: List[Dict[str, Any]] = [{"workspace_id": int(workspace_id)}]
            if collection_ids:
                int_ids = [int(c) for c in collection_ids]
                if len(int_ids) == 1:
                    conditions.append({"collection_id": int_ids[0]})
                else:
                    conditions.append({"collection_id": {"$in": int_ids}})
            if document_ids:
                if len(document_ids) == 1:
                    conditions.append({"document_id": document_ids[0]})
                else:
                    conditions.append({"document_id": {"$in": document_ids}})

            where_filter = conditions[0] if len(conditions) == 1 else {"$and": conditions}
            n_results = min(max(top_k * 2, top_k), total)
            results = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            # Handle empty filtered subset gracefully (Chroma may raise when n_results > filtered count)
            if "not enough" in str(exc).lower() or "no elements" in str(exc).lower():
                return []
            raise VectorStoreError(f"Vector similarity search failed: {exc}") from exc

        ids_list = (results.get("ids") or [[]])[0]
        docs_list = (results.get("documents") or [[]])[0]
        metas_list = (results.get("metadatas") or [[]])[0]
        dists_list = (results.get("distances") or [[]])[0]

        retrieved: List[RetrievedChunk] = []
        for cid, text, meta, distance in zip(ids_list, docs_list, metas_list, dists_list):
            similarity = max(0.0, min(1.0, 1.0 - float(distance)))
            if similarity < similarity_threshold:
                continue
            meta = meta or {}
            rp = meta.get("page_number", -1)
            rc = meta.get("collection_id", -1)
            retrieved.append(
                RetrievedChunk(
                    chunk_id=str(cid),
                    document_id=str(meta.get("document_id", "")),
                    document_name=str(meta.get("document_name", "unknown")),
                    workspace_id=int(meta.get("workspace_id", workspace_id)),
                    collection_id=int(rc) if rc is not None and int(rc) > 0 else None,
                    page_number=int(rp) if rp is not None and int(rp) > 0 else None,
                    chunk_index=int(meta.get("chunk_index", 0)),
                    text=str(text or ""),
                    similarity_score=round(similarity, 4),
                )
            )
        retrieved.sort(key=lambda c: c.similarity_score, reverse=True)
        return retrieved[:top_k]
