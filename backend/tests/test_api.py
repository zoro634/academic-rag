from pathlib import Path

import docx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.chunker import AcademicChunker
from app.services.document_parser import DocumentParser
from app.services.rag_engine import NOT_FOUND_ANSWER, check_citations

client = TestClient(app)
SAMPLES = Path(__file__).parent.parent / "sample_docs"
MINE, OTHER = "session_mine_1234", "session_other_1234"


def upload(session=MINE, name="sample_academic_paper.pdf"):
    return client.post("/documents/upload", files={"file": (name, (SAMPLES / name).read_bytes())}, data={"session_id": session})


def ask(query, session=MINE, **extra):
    return client.post("/chat/ask", json={"query": query, "session_id": session, **extra})


def test_health():
    assert client.get("/health").json()["status"] == "ok"


@pytest.mark.parametrize("name, pages", [("sample_academic_paper.pdf", 3), ("sample_research_proposal.docx", 2)])
def test_upload(store, model, name, pages):
    response = upload(name=name)
    assert response.status_code == 201
    assert response.json()["document"]["total_pages"] == pages
    assert client.get("/documents", params={"session_id": MINE}).json()["total_count"] == 1


@pytest.mark.parametrize("name, data, status", [("bad.exe", b"x", 400), ("broken.pdf", b"not a pdf", 422), ("broken.docx", b"x", 422), ("empty.pdf", b"", 422)])
def test_bad_files_are_refused_and_leave_nothing(store, model, name, data, status):
    response = client.post("/documents/upload", files={"file": (name, data)}, data={"session_id": MINE})
    assert response.status_code == status
    assert store.documents == {}


def test_answer_returns_only_the_sources_it_cites(store, model):
    upload()
    model.replies = ["RAG helps [2]. It is fast [2, 99]."]
    body = ask("What helps?").json()
    assert body["answer"] == "RAG helps [2]. It is fast [2]."
    assert [c["marker"] for c in body["citations"]] == [2]
    assert body["is_grounded"] is True


def test_not_found_and_uncited_answers_are_not_called_grounded(store, model):
    upload()
    model.replies = ["NOT_FOUND", "Paris is the capital of France."]
    assert ask("Who won the match?").json()["answer"] == NOT_FOUND_ANSWER
    assert ask("What is the capital of France?").json()["is_grounded"] is False


def test_follow_up_question_is_completed_before_the_search(store, model):
    upload()
    model.replies = ["What are the limitations of RAG?", "Cost [1]."]
    history = [{"role": "user", "content": "What is RAG?"}, {"role": "assistant", "content": "A method [1]."}]
    body = ask("What are its limitations?", history=history).json()
    assert store.questions == ["What are the limitations of RAG?"]
    assert body["searched_for"] == "What are the limitations of RAG?"
    assert "What is RAG?" in model.prompts[0]


def test_sessions_cannot_reach_each_other(store, model):
    document_id = upload().json()["document"]["document_id"]
    other = {"session_id": OTHER}
    assert client.get("/documents", params=other).json()["documents"] == []
    assert client.get(f"/documents/{document_id}/file", params=other, follow_redirects=False).status_code == 404
    assert client.delete(f"/documents/{document_id}", params=other).status_code == 404
    assert "No academic documents" in ask("What is RAG?", OTHER, document_ids=[document_id]).json()["answer"]
    mine = {"session_id": MINE}
    assert client.get(f"/documents/{document_id}/file", params=mine, follow_redirects=False).status_code == 307
    assert client.delete(f"/documents/{document_id}", params=mine).status_code == 200


def test_session_id_is_required():
    assert client.get("/documents").status_code == 422
    assert client.get("/documents", params={"session_id": "../../etc"}).status_code == 422


def test_chunks_stay_within_the_limit_and_lose_nothing():
    words = [f"word{i}" for i in range(600)]
    text = "Title\n\n" + " ".join(words) + "\n\n" + "x" * 2000
    chunks = [c["text"] for c in AcademicChunker(750, 150).chunk_document([{"page_number": 1, "text": text}])]
    assert max(map(len, chunks)) <= 750
    assert set(words) <= set(" ".join(chunks).split())


def test_docx_table_stays_next_to_its_text(tmp_path):
    document = docx.Document()
    document.add_paragraph("Before")
    document.add_table(rows=1, cols=2).rows[0].cells[0].text = "Cell"
    document.add_paragraph("After")
    document.save(tmp_path / "t.docx")
    text = DocumentParser.parse_docx(str(tmp_path / "t.docx"))["pages"][0]["text"]
    assert text.index("Before") < text.index("Cell") < text.index("After")


def test_brackets_that_are_not_citations_stay():
    assert check_citations("Use a[5] and [link](x) and [3](y).", 2) == ("Use a[5] and [link](x) and [3](y).", [])
