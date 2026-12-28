from typing import Any, Dict, List

SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " "]


class AcademicChunker:
    """Splits the text of each page into overlapping chunks, so every chunk belongs to exactly one page."""

    def __init__(self, chunk_size: int = 750, chunk_overlap: int = 150):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def _pieces(self, text: str, limit: int, level: int = 0) -> List[str]:
        """Cuts text into pieces of at most `limit` characters: at paragraphs first, then lines, sentences and words."""
        if len(text) <= limit:
            return [text]
        if level == len(SEPARATORS):
            return [text[i:i + limit] for i in range(0, len(text), limit)]
        separator = SEPARATORS[level]
        parts = text.split(separator)
        # Keep the separator, so that joining the pieces gives the original text back.
        parts = [part + separator for part in parts[:-1]] + parts[-1:]
        return [piece for part in parts if part for piece in self._pieces(part, limit, level + 1)]

    def _split_text(self, text: str) -> List[str]:
        if len(text) <= self.chunk_size:
            return [text.strip()] if text.strip() else []
        chunks: List[str] = []
        current: List[str] = []
        # Pieces no longer than the overlap, so that the end of a chunk can always be repeated in the next one.
        for piece in self._pieces(text, self.chunk_overlap):
            if current and sum(map(len, current)) + len(piece) > self.chunk_size:
                chunks.append("".join(current).strip())
                while sum(map(len, current)) > self.chunk_overlap:
                    current.pop(0)
            current.append(piece)
        chunks.append("".join(current).strip())
        return [chunk for chunk in chunks if chunk]

    def chunk_document(self, pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        texts = [(page["page_number"], text) for page in pages for text in self._split_text(page["text"])]
        return [{"chunk_index": index, "page_number": number, "text": text} for index, (number, text) in enumerate(texts)]
