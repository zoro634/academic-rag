import os
import re
from typing import List, Dict, Any
from pathlib import Path
import pymupdf as fitz  # PyMuPDF
import docx  # python-docx
import docx.table

DOCX_PART_CHARS = 1800  # about one page

class DocumentParsingError(Exception):
    pass

class DocumentParser:
    @staticmethod
    def clean_text(text: str) -> str:
        """Clean extracted text while preserving semantic structure."""
        if not text:
            return ""
        # Normalize carriage returns and weird unicode whitespace
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # Replace non-breaking spaces
        text = text.replace("\u00a0", " ")
        # Reduce more than two consecutive newlines to two
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @classmethod
    def parse_pdf(cls, file_path: str) -> Dict[str, Any]:
        """
        Extract text from PDF using PyMuPDF (fitz), preserving page numbers.
        """
        try:
            doc = fitz.open(file_path)
            if doc.needs_pass:
                raise DocumentParsingError("This PDF is protected with a password. Upload an unprotected copy.")
            total_pages = len(doc)
            pages: List[Dict[str, Any]] = []

            for page_index in range(total_pages):
                page = doc[page_index]
                page_number = page_index + 1
                text = page.get_text("text")
                cleaned = cls.clean_text(text)
                
                # Only include pages that have extracted text
                if cleaned:
                    pages.append({
                        "page_number": page_number,
                        "text": cleaned,
                        "char_count": len(cleaned)
                    })

            doc.close()

            if not pages:
                raise DocumentParsingError(
                    "The PDF document does not contain extractable text. It may be scanned or image-only."
                )

            return {
                "file_type": "pdf",
                "total_pages": total_pages,
                "pages": pages
            }

        except fitz.FileDataError as e:
            raise DocumentParsingError(f"Corrupt or invalid PDF file: {str(e)}")
        except Exception as e:
            if isinstance(e, DocumentParsingError):
                raise
            raise DocumentParsingError(f"Failed to parse PDF document: {str(e)}")

    @classmethod
    def parse_docx(cls, file_path: str) -> Dict[str, Any]:
        """
        Extract text from Word document using python-docx.
        Segments paragraphs and tables into parts of about one page.
        """
        try:
            doc = docx.Document(file_path)
            pages: List[Dict[str, Any]] = []
            current: List[str] = []

            def finish_page() -> None:
                text = cls.clean_text("\n\n".join(current))
                if text:
                    pages.append({"page_number": len(pages) + 1, "text": text, "char_count": len(text)})
                current.clear()

            # Paragraphs and tables in the order they appear, so a table stays with the text that explains it.
            for block in doc.iter_inner_content():
                if isinstance(block, docx.table.Table):
                    rows = [" | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells) for row in block.rows]
                    text, page_break = "\n".join(rows), False
                else:
                    text = block.text.strip()
                    page_break = any(run._r.xpath(".//w:br[@w:type='page']") for run in block.runs)
                if text:
                    current.append(text)
                # A DOCX file does not store page numbers, so these are parts of about one page each.
                if page_break or sum(map(len, current)) >= DOCX_PART_CHARS:
                    finish_page()
            finish_page()

            if not pages:
                raise DocumentParsingError(
                    "The DOCX document does not contain any extractable text content."
                )

            return {
                "file_type": "docx",
                "total_pages": len(pages),
                "pages": pages
            }

        except Exception as e:
            if isinstance(e, DocumentParsingError):
                raise
            raise DocumentParsingError(f"Failed to parse DOCX document: {str(e)}")

    @classmethod
    def parse_document(cls, file_path: str) -> Dict[str, Any]:
        """
        Auto-detects document format by extension and parses text with page metadata.
        """
        ext = Path(file_path).suffix.lower()
        if ext == ".pdf":
            return cls.parse_pdf(file_path)
        elif ext == ".docx":
            return cls.parse_docx(file_path)
        else:
            raise DocumentParsingError(
                f"Unsupported file format '{ext}'. Supported formats: PDF, DOCX."
            )
