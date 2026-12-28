"""The only file that talks to the Gemini API."""
import logging
from typing import List, Optional

from google import genai
from google.genai import types

from app.config import settings

logger = logging.getLogger("academic_rag.gemini")

EMBED_BATCH = 20


class GeminiError(Exception):
    """Carries a message that is safe to show to the user."""


def _client(api_key: Optional[str]) -> genai.Client:
    key = (api_key or "").strip() or settings.GEMINI_API_KEY.strip()
    if not key:
        raise GeminiError("No Gemini API key is set. Add GEMINI_API_KEY on the server, or your own key in Settings.")
    # One client per request. A shared one would let one user's key answer another user's question.
    return genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta", timeout=60_000))


def _explain(error: Exception) -> GeminiError:
    code = getattr(error, "code", None)
    if code == 429:
        return GeminiError("The free Gemini limit is used up for now. Wait a minute and try again.")
    if code in (400, 401, 403) and "key" in str(error).lower():
        return GeminiError("Gemini did not accept the API key. Check it in Settings or on the server.")
    return GeminiError("Gemini is not available right now. Try again in a minute.")


def _embed(texts: List[str], api_key: Optional[str]) -> List[List[float]]:
    client = _client(api_key)
    vectors: List[List[float]] = []
    try:
        for i in range(0, len(texts), EMBED_BATCH):
            batch = texts[i:i + EMBED_BATCH]
            # Each text needs its own Content. A plain list of strings gives ONE combined vector with this model.
            result = client.models.embed_content(
                model=settings.EMBEDDING_MODEL,
                contents=[types.Content(parts=[types.Part.from_text(text=text)]) for text in batch],
                config=types.EmbedContentConfig(output_dimensionality=settings.EMBEDDING_DIMENSIONS),
            )
            vectors.extend(list(item.values or []) for item in result.embeddings or [])
    except Exception as error:
        logger.error("Embedding failed: %s", error)
        raise _explain(error) from error
    if len(vectors) != len(texts):
        logger.error("Expected %d vectors, got %d", len(texts), len(vectors))
        raise GeminiError("Gemini returned an unexpected answer while indexing. Try again.")
    return vectors


def embed_passages(texts: List[str], title: str, api_key: Optional[str] = None) -> List[List[float]]:
    # gemini-embedding-2 has no task_type setting. The task is written in front of the text instead.
    return _embed([f"title: {title} | text: {text}" for text in texts], api_key)


def embed_question(question: str, api_key: Optional[str] = None) -> List[float]:
    return _embed([f"task: question answering | query: {question}"], api_key)[0]


def generate(prompt: str, system_instruction: str, api_key: Optional[str] = None, max_tokens: int = 4096) -> tuple[str, str]:
    """Returns the text and the name of the model that wrote it. Tries the next model if one fails."""
    client = _client(api_key)
    models = [settings.GEMINI_MODEL] + [m for m in settings.FALLBACK_MODELS if m != settings.GEMINI_MODEL]
    last_error: Exception = RuntimeError("Every model returned an empty answer")
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction, temperature=0.2, max_output_tokens=max_tokens,
                ),
            )
            if response.text and response.text.strip():
                return response.text.strip(), model
        except Exception as error:
            logger.warning("Gemini model %s failed: %s", model, error)
            last_error = error
    raise _explain(last_error) from last_error
