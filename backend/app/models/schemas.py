from typing import List, Literal, Optional
from uuid import UUID
from pydantic import BaseModel, Field

# The session id is what keeps one user's documents apart from another's, so it has no default value.
SESSION_PATTERN = r"^[A-Za-z0-9_-]{8,80}$"

class DocumentMetadata(BaseModel):
    document_id: str
    filename: str
    file_type: str
    file_size_bytes: int
    total_pages: int
    total_chunks: int
    upload_time: str
    status: str = "ready"  # "processing", "ready", "failed"
    session_id: str

class DocumentUploadResponse(BaseModel):
    success: bool
    message: str
    document: DocumentMetadata

class DocumentListResponse(BaseModel):
    documents: List[DocumentMetadata]
    total_count: int
    session_id: str

class DocumentDeleteResponse(BaseModel):
    success: bool
    document_id: str
    message: str

class Citation(BaseModel):
    marker: int  # the n in [n]
    document_id: str
    document_name: str
    page_number: Optional[int] = None
    chunk_id: str
    snippet: str
    relevance_score: Optional[float] = None

class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=20_000)

class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000, description="Question asked by the user")
    session_id: str = Field(..., pattern=SESSION_PATTERN, description="User session identifier for document isolation")
    document_ids: Optional[List[UUID]] = Field(default=None, description="Optional filter to specific document IDs")
    api_key_override: Optional[str] = Field(default=None, description="Optional per-request Gemini API key override")
    history: List[ChatTurn] = Field(default=[], max_length=20, description="Earlier messages, oldest first")

class ChatResponse(BaseModel):
    answer: str
    citations: List[Citation] = []
    session_id: str
    query: str
    documents_queried: List[str] = []
    is_grounded: bool = True
    model_used: str
    searched_for: Optional[str] = None  # set when a follow-up question was completed before searching

class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    project_title: str
    gemini_configured: bool
    vector_db_status: str
    supabase_configured: bool = True
    storage_bucket: str = "academic-documents"
