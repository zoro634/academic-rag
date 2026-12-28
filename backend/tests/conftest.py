import pytest

from app.models.schemas import DocumentMetadata
from app.services import gemini
from app.services.vector_store import SupabaseVectorStore


class FakeStore:
    """Keeps documents in memory. The SQL search itself is not tested here."""

    def __init__(self):
        self.documents, self.chunks, self.questions = {}, {}, []

    def add_document(self, session_id, filename, data, total_pages, chunks, embeddings):
        assert len(chunks) == len(embeddings)
        document_id = f"00000000-0000-4000-8000-{len(self.documents):012d}"
        self.documents[document_id] = DocumentMetadata(
            document_id=document_id, filename=filename, file_type="pdf", file_size_bytes=len(data), total_pages=total_pages,
            total_chunks=len(chunks), upload_time="2026-01-01", session_id=session_id)
        self.chunks[document_id] = chunks
        return self.documents[document_id]

    def list_documents(self, session_id):
        return [d for d in self.documents.values() if d.session_id == session_id]

    def hybrid_search(self, question, query_embedding, session_id, document_ids, top_k, threshold):
        self.questions.append(question)
        return [
            {"id": f"{d.document_id}-{c['chunk_index']}", "document_id": d.document_id, "document_name": d.filename,
             "page_number": c["page_number"], "content": c["text"], "similarity": 0.5}
            for d in self.list_documents(session_id) if not document_ids or d.document_id in document_ids
            for c in self.chunks[d.document_id]
        ][:top_k]

    def file_url(self, document_id, session_id):
        found = self.documents.get(document_id)
        return "https://files.test/x" if found and found.session_id == session_id else None

    def delete_document(self, document_id, session_id):
        return self.file_url(document_id, session_id) is not None and bool(self.documents.pop(document_id))


@pytest.fixture
def store(monkeypatch):
    fake = FakeStore()
    monkeypatch.setattr(SupabaseVectorStore, "_instance", fake)
    return fake


@pytest.fixture
def model(monkeypatch):
    """Stands in for Gemini. `replies` are used up one per call, and `prompts` records what was sent."""
    class Model:
        replies, prompts = [], []

    fake = Model()
    fake.replies, fake.prompts = [], []

    def generate(prompt, rules, api_key=None, max_tokens=0):
        fake.prompts.append(prompt)
        return fake.replies.pop(0), "fake-model"

    monkeypatch.setattr(gemini, "generate", generate)
    monkeypatch.setattr(gemini, "_embed", lambda texts, key: [[0.0] * 768 for _ in texts])
    return fake
