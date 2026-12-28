import logging
import os
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import RedirectResponse

from app.config import settings
from app.models.schemas import SESSION_PATTERN, DocumentDeleteResponse, DocumentListResponse, DocumentUploadResponse
from app.services import gemini
from app.services.chunker import AcademicChunker
from app.services.document_parser import DocumentParser, DocumentParsingError
from app.services.vector_store import StoreError, SupabaseVectorStore

router = APIRouter(tags=["Documents"])
logger = logging.getLogger("academic_rag.documents")

chunker = AcademicChunker(settings.CHUNK_SIZE, settings.CHUNK_OVERLAP)
Session = Query(..., pattern=SESSION_PATTERN)


# Plain `def` functions run in a thread, so a long upload does not block other users.
@router.post("/documents/upload", response_model=DocumentUploadResponse, status_code=201)
def upload_document(
    file: UploadFile = File(...),
    session_id: str = Form(..., pattern=SESSION_PATTERN),
    api_key_override: str | None = Form(None),
):
    """Reads a PDF or DOCX file, splits it into chunks, embeds them and stores everything."""
    filename = Path(file.filename or "document").name
    extension = Path(filename).suffix.lower()
    if extension not in settings.ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Unsupported format '{extension}'. Allowed formats: {', '.join(settings.ALLOWED_EXTENSIONS)}")
    limit = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB}MB.")

    try:
        # Everything that can fail because of the file comes first, so a bad file leaves nothing behind.
        parsed = _parse(data, extension)
        chunks = chunker.chunk_document(parsed["pages"])
        embeddings = gemini.embed_passages([c["text"] for c in chunks], filename, api_key_override)
        document = SupabaseVectorStore.get_instance().add_document(
            session_id=session_id, filename=filename, data=data, total_pages=parsed["total_pages"],
            chunks=chunks, embeddings=embeddings,
        )
    except DocumentParsingError as error:
        raise HTTPException(422, str(error)) from error
    except (gemini.GeminiError, StoreError) as error:
        raise HTTPException(503, str(error)) from error
    return DocumentUploadResponse(success=True, message=f"'{filename}' is ready: {len(chunks)} chunks indexed.", document=document)


def _parse(data: bytes, extension: str) -> dict:
    with tempfile.NamedTemporaryFile(suffix=extension, delete=False) as temporary:
        temporary.write(data)
    try:
        return DocumentParser.parse_document(temporary.name)
    finally:
        os.remove(temporary.name)


@router.get("/documents", response_model=DocumentListResponse)
def list_documents(session_id: str = Session):
    try:
        documents = SupabaseVectorStore.get_instance().list_documents(session_id)
    except StoreError as error:
        raise HTTPException(503, str(error)) from error
    return DocumentListResponse(documents=documents, total_count=len(documents), session_id=session_id)


@router.get("/documents/{document_id}/file")
def open_document(document_id: UUID, session_id: str = Session):
    """Sends the browser to a private link that works for ten minutes."""
    try:
        url = SupabaseVectorStore.get_instance().file_url(str(document_id), session_id)
    except StoreError as error:
        raise HTTPException(503, str(error)) from error
    if not url:
        raise HTTPException(404, "Document not found.")
    return RedirectResponse(url, headers={"Cache-Control": "no-store"})


@router.delete("/documents/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(document_id: UUID, session_id: str = Session):
    try:
        deleted = SupabaseVectorStore.get_instance().delete_document(str(document_id), session_id)
    except StoreError as error:
        raise HTTPException(503, str(error)) from error
    if not deleted:
        raise HTTPException(404, "Document not found.")
    return DocumentDeleteResponse(success=True, document_id=str(document_id), message="Document deleted.")
