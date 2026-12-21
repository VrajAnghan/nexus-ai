"""Token-aware overlapping chunker preserving paragraph and sentence boundaries."""

from dataclasses import dataclass
import re
from typing import List, Optional

import tiktoken

from app.services.knowledge.document_processor import ExtractedPage


@dataclass
class DocumentChunk:
    chunk_id: str
    document_id: str
    document_name: str
    page_number: Optional[int]
    chunk_index: int
    text: str
    token_count: int


class TokenCounter:
    def __init__(self, encoding_name: str = "cl100k_base"):
        self._encoding = None
        try:
            self._encoding = tiktoken.get_encoding(encoding_name)
        except Exception:
            self._encoding = None

    def count(self, text: str) -> int:
        if not text:
            return 0
        if self._encoding is not None:
            return len(self._encoding.encode(text))
        return max(1, (len(text) + 3) // 4)

    def split_by_tokens(self, text: str, max_tokens: int, overlap_tokens: int) -> List[str]:
        if self._encoding is not None:
            tokens = self._encoding.encode(text)
            if len(tokens) <= max_tokens:
                return [text]
            step = max(1, max_tokens - overlap_tokens)
            parts: List[str] = []
            for start in range(0, len(tokens), step):
                decoded = self._encoding.decode(tokens[start : start + max_tokens]).strip()
                if decoded:
                    parts.append(decoded)
                if start + max_tokens >= len(tokens):
                    break
            return parts
        char_limit = max_tokens * 4
        char_overlap = overlap_tokens * 4
        step = max(1, char_limit - char_overlap)
        return [
            text[i : i + char_limit].strip()
            for i in range(0, len(text), step)
            if text[i : i + char_limit].strip()
        ]


def _split_into_units(text: str) -> List[str]:
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    units: List[str] = []
    sentence_pattern = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
    for para in paragraphs:
        normalized_para = re.sub(r"\s*\n\s*", " ", para).strip()
        for sent in sentence_pattern.split(normalized_para):
            s = sent.strip()
            if s:
                units.append(s)
    return units


def chunk_pages(
    pages: List[ExtractedPage],
    document_id: str,
    document_name: str,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> List[DocumentChunk]:
    if chunk_overlap >= chunk_size:
        chunk_overlap = max(0, chunk_size // 4)
    counter = TokenCounter()
    chunks: List[DocumentChunk] = []
    global_idx = 0

    for page in pages:
        raw_units = _split_into_units(page.text)
        units: List[str] = []
        for unit in raw_units:
            if counter.count(unit) > chunk_size:
                units.extend(counter.split_by_tokens(unit, chunk_size, chunk_overlap))
            else:
                units.append(unit)
        if not units:
            continue

        current_units: List[str] = []
        current_tokens = 0
        for unit in units:
            unit_tokens = counter.count(unit)
            if current_units and (current_tokens + unit_tokens > chunk_size):
                chunk_text = " ".join(current_units).strip()
                if chunk_text:
                    chunks.append(
                        DocumentChunk(
                            chunk_id=f"{document_id}_chunk_{global_idx}",
                            document_id=document_id,
                            document_name=document_name,
                            page_number=page.page_number,
                            chunk_index=global_idx,
                            text=chunk_text,
                            token_count=counter.count(chunk_text),
                        )
                    )
                    global_idx += 1
                overlap_units: List[str] = []
                overlap_tokens = 0
                for prev in reversed(current_units):
                    pt = counter.count(prev)
                    if overlap_tokens + pt <= chunk_overlap:
                        overlap_units.insert(0, prev)
                        overlap_tokens += pt
                    else:
                        break
                current_units = overlap_units
                current_tokens = overlap_tokens
            current_units.append(unit)
            current_tokens += unit_tokens

        if current_units:
            chunk_text = " ".join(current_units).strip()
            if chunk_text:
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{document_id}_chunk_{global_idx}",
                        document_id=document_id,
                        document_name=document_name,
                        page_number=page.page_number,
                        chunk_index=global_idx,
                        text=chunk_text,
                        token_count=counter.count(chunk_text),
                    )
                )
                global_idx += 1
    return chunks
