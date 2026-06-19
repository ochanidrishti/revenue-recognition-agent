"""Extract text from contract PDFs using pdfplumber.

Deterministic step: bytes → text. The LLM stays in parser_pdf.py and only sees
this extracted text. Keeps the boundary clean — if the same PDF is uploaded
twice, this returns the same text.
"""
from __future__ import annotations

import io

import pdfplumber


def extract_text(pdf_bytes: bytes) -> str:
    """Read all pages and return concatenated text with page markers."""
    pages_text: list[str] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            pages_text.append(f"--- Page {i} ---\n{text.strip()}")
    return "\n\n".join(pages_text).strip()
