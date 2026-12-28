import logging

from fastapi import APIRouter, HTTPException

from app.models.schemas import ChatRequest, ChatResponse
from app.services.gemini import GeminiError
from app.services.rag_engine import RAGEngine
from app.services.vector_store import StoreError

router = APIRouter(tags=["Chat"])
logger = logging.getLogger("academic_rag.chat")


# A plain `def`, so FastAPI runs it in a thread. With `async def` one slow answer would block every other user.
@router.post("/chat/ask", response_model=ChatResponse)
def ask_question(request: ChatRequest):
    """Searches the documents of this session and answers with citations."""
    query = request.query.strip()
    if not query:
        raise HTTPException(400, "The question cannot be empty.")
    try:
        return RAGEngine().generate_grounded_answer(
            query=query,
            session_id=request.session_id,
            document_ids=[str(i) for i in request.document_ids] if request.document_ids else None,
            api_key_override=request.api_key_override,
            history=request.history,
        )
    except (GeminiError, StoreError) as error:
        raise HTTPException(503, str(error)) from error
    except Exception as error:
        logger.exception("Answering failed")
        raise HTTPException(500, "Something went wrong while answering. Try again.") from error


@router.get("/chat/sample-questions")
def get_sample_questions():
    return {
        "questions": [
            "What is the central research question or hypothesis investigated in the paper?",
            "What methodology, dataset, or experimental design did the authors employ?",
            "What were the key quantitative and qualitative findings?",
            "What limitations or future directions did the authors identify?",
        ]
    }
