import logging
import mimetypes
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.config import settings
from app.models.schemas import DocumentMetadata
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger("academic_rag.vector_store")

INSERT_BATCH = 50
LINK_SECONDS = 600


class StoreError(Exception):
    """Carries a message that is safe to show to the user. The details go to the server log."""


class SupabaseVectorStore:
    """Documents, chunks and vectors in Supabase PostgreSQL (pgvector), files in Supabase Storage."""

    _instance: Optional["SupabaseVectorStore"] = None

    @classmethod
    def get_instance(cls) -> "SupabaseVectorStore":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _run(self, message: str, work: Callable[[Any], Any]) -> Any:
        client = get_supabase_client()
        if not client:
            raise StoreError("The database is not set up. Add SUPABASE_URL and SUPABASE_KEY on the server.")
        try:
            return work(client)
        except Exception as error:
            logger.error("%s: %s", message, error)
            raise StoreError(message) from error

    def add_document(
        self, session_id: str, filename: str, data: bytes, total_pages: int,
        chunks: List[Dict[str, Any]], embeddings: List[List[float]],
    ) -> DocumentMetadata:
        document_id = str(uuid.uuid4())
        extension = Path(filename).suffix.lower()
        # The real name stays in the table. Supabase refuses many characters in a storage path.
        storage_path = f"{session_id}/{document_id}{extension}"
        mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        bucket = settings.SUPABASE_STORAGE_BUCKET

        self._run(
            f"Could not store the file. Check that the bucket '{bucket}' exists in Supabase Storage.",
            lambda db: db.storage.from_(bucket).upload(path=storage_path, file=data, file_options={"content-type": mime_type}),
        )

        def insert(db: Any) -> Dict[str, Any]:
            row = db.table("documents").insert({
                "id": document_id, "session_id": session_id, "filename": filename, "file_size": len(data),
                "mime_type": mime_type, "storage_path": storage_path, "total_pages": total_pages, "total_chunks": len(chunks),
            }).execute().data[0]
            rows = [{
                "document_id": document_id, "session_id": session_id, "document_name": filename,
                "page_number": chunk["page_number"], "chunk_index": chunk["chunk_index"],
                "content": chunk["text"], "embedding": embedding,
            } for chunk, embedding in zip(chunks, embeddings, strict=True)]
            for i in range(0, len(rows), INSERT_BATCH):
                db.table("document_chunks").insert(rows[i:i + INSERT_BATCH]).execute()
            return row

        try:
            return _metadata(self._run("Could not save the document in the database. Try again.", insert))
        except StoreError:
            # Never leave a half-indexed document: it would look ready but answer only some questions.
            try:
                self.delete_document(document_id, session_id)
                self._remove_file(storage_path)
            except StoreError:
                logger.error("Clean-up of document %s failed", document_id)
            raise

    def hybrid_search(
        self, question: str, query_embedding: List[float], session_id: str,
        document_ids: Optional[List[str]], top_k: int, threshold: float,
    ) -> List[Dict[str, Any]]:
        """Finds chunks by meaning and by words, and merges both rankings (see hybrid_search_chunks in the SQL file)."""
        return self._run(
            "The search failed. If this is the first start after an update, run supabase_schema.sql again.",
            lambda db: db.rpc("hybrid_search_chunks", {
                "query_text": question, "query_embedding": query_embedding, "match_threshold": threshold,
                "match_count": top_k, "filter_session_id": session_id, "filter_document_ids": document_ids or None,
            }).execute().data or [],
        )

    def list_documents(self, session_id: str) -> List[DocumentMetadata]:
        rows = self._run(
            "Could not load the documents.",
            lambda db: db.table("documents").select("*").eq("session_id", session_id).order("created_at", desc=True).execute().data,
        )
        return [_metadata(row) for row in rows or []]

    def file_url(self, document_id: str, session_id: str) -> Optional[str]:
        def link(db: Any) -> Optional[str]:
            rows = db.table("documents").select("storage_path").eq("id", document_id).eq("session_id", session_id).execute().data
            if not rows:
                return None
            return db.storage.from_(settings.SUPABASE_STORAGE_BUCKET).create_signed_url(rows[0]["storage_path"], LINK_SECONDS)["signedURL"]

        return self._run("Could not open the file.", link)

    def delete_document(self, document_id: str, session_id: str) -> bool:
        """Deletes the row, which also deletes its chunks, and then the file. False if there is no such document."""
        rows = self._run(
            "Could not delete the document.",
            lambda db: db.table("documents").delete().eq("id", document_id).eq("session_id", session_id).execute().data,
        )
        if not rows:
            return False
        try:
            self._remove_file(rows[0]["storage_path"])
        except StoreError:
            pass  # the document is gone for the user; a leftover file is already in the log
        return True

    def _remove_file(self, storage_path: str) -> None:
        self._run("Could not remove the stored file.", lambda db: db.storage.from_(settings.SUPABASE_STORAGE_BUCKET).remove([storage_path]))


def _metadata(row: Dict[str, Any]) -> DocumentMetadata:
    return DocumentMetadata(
        document_id=str(row["id"]), filename=row["filename"], file_type=Path(row["filename"]).suffix.lstrip(".").lower(),
        file_size_bytes=row["file_size"], total_pages=row["total_pages"], total_chunks=row["total_chunks"],
        upload_time=str(row["created_at"]), status="ready", session_id=row["session_id"],
    )
