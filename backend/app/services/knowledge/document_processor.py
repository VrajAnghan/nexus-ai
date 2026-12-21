"""Multi-format document validation and text extraction (.pdf, .docx, .txt, .csv, .xlsx)."""

import csv
from dataclasses import dataclass
import hashlib
from io import BytesIO, StringIO
from pathlib import Path
import re
from typing import List, Optional, Tuple
import xml.etree.ElementTree as ET
import zipfile

import openpyxl
import pymupdf as fitz

MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024


class DocumentProcessingError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ExtractedPage:
    page_number: Optional[int]
    text: str


@dataclass
class ProcessedDocument:
    filename: str
    file_type: str
    file_size: int
    file_hash: str
    pages: List[ExtractedPage]


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def compute_file_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def validate_file_basics(
    filename: str,
    content: bytes,
    allowed_extensions: Tuple[str, ...],
    max_file_size_bytes: int,
) -> str:
    if not filename or not filename.strip():
        raise DocumentProcessingError("Filename is missing.")
    ext = Path(filename).suffix.lower()
    if ext not in allowed_extensions:
        raise DocumentProcessingError(
            f"Unsupported file format '{ext or 'unknown'}'. Allowed: {', '.join(allowed_extensions)}.",
            status_code=415,
        )
    if not content:
        raise DocumentProcessingError("Uploaded file is empty (0 bytes).")
    if len(content) > max_file_size_bytes:
        max_mb = max(1, max_file_size_bytes // (1024 * 1024))
        raise DocumentProcessingError(
            f"File exceeds the maximum allowed size of {max_mb} MB.", status_code=413
        )
    return ext


def _decode_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DocumentProcessingError("Unable to decode text file encoding.")


def extract_pdf_pages(content: bytes) -> List[ExtractedPage]:
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise DocumentProcessingError("Unable to open PDF. File may be corrupted or invalid.") from exc
    try:
        if doc.needs_pass:
            raise DocumentProcessingError("Password-protected PDFs are not supported.")
        if doc.page_count == 0:
            raise DocumentProcessingError("The PDF contains no pages.")
        pages: List[ExtractedPage] = []
        for idx in range(doc.page_count):
            cleaned = clean_text(doc.load_page(idx).get_text("text") or "")
            if cleaned:
                pages.append(ExtractedPage(page_number=idx + 1, text=cleaned))
        if not pages:
            raise DocumentProcessingError(
                "No extractable text found in PDF. It may be scanned or image-only."
            )
        return pages
    finally:
        doc.close()


def extract_txt_pages(content: bytes) -> List[ExtractedPage]:
    cleaned = clean_text(_decode_bytes(content))
    if not cleaned:
        raise DocumentProcessingError("The uploaded text file contains no readable text.")
    return [ExtractedPage(page_number=None, text=cleaned)]


def extract_docx_pages(content: bytes) -> List[ExtractedPage]:
    """Safely extract paragraphs and table text from DOCX using stdlib zipfile + XML parser."""
    try:
        zf = zipfile.ZipFile(BytesIO(content))
    except Exception as exc:
        raise DocumentProcessingError("Invalid or corrupted DOCX file.") from exc

    with zf:
        total_uncompressed = sum(info.file_size for info in zf.infolist())
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise DocumentProcessingError("DOCX uncompressed content exceeds safety limit.")
        if "word/document.xml" not in zf.namelist():
            raise DocumentProcessingError("Invalid DOCX structure (missing word/document.xml).")
        xml_bytes = zf.read("word/document.xml")

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise DocumentProcessingError("Corrupted XML inside DOCX file.") from exc

    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    blocks: List[str] = []
    for elem in root.iter():
        if elem.tag == f"{ns}p":
            texts = [t.text for t in elem.iter(f"{ns}t") if t.text]
            line = "".join(texts).strip()
            if line:
                blocks.append(line)

    cleaned = clean_text("\n\n".join(blocks))
    if not cleaned:
        raise DocumentProcessingError("No readable text found in DOCX file.")
    # Paginate into ~3500-char logical sections so citations have useful references
    pages: List[ExtractedPage] = []
    chunk_size = 3500
    if len(cleaned) <= chunk_size:
        return [ExtractedPage(page_number=1, text=cleaned)]
    buf: List[str] = []
    buf_len = 0
    page_no = 1
    for block in blocks:
        if buf and buf_len + len(block) > chunk_size:
            pages.append(ExtractedPage(page_number=page_no, text=clean_text("\n\n".join(buf))))
            buf = []
            buf_len = 0
            page_no += 1
        buf.append(block)
        buf_len += len(block)
    if buf:
        pages.append(ExtractedPage(page_number=page_no, text=clean_text("\n\n".join(buf))))
    return pages


def extract_csv_pages(content: bytes) -> List[ExtractedPage]:
    text = _decode_bytes(content)
    reader = csv.reader(StringIO(text))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        raise DocumentProcessingError("The uploaded CSV file contains no data rows.")
    header = rows[0]
    lines: List[str] = []
    for r_idx, row in enumerate(rows[1:], start=1):
        pairs = [
            f"{header[i].strip() if i < len(header) and header[i].strip() else f'Col {i+1}'}: {val.strip()}"
            for i, val in enumerate(row)
            if val.strip()
        ]
        if pairs:
            lines.append(f"Row {r_idx}: " + " | ".join(pairs))
    if not lines:
        lines.append("Headers: " + ", ".join(h.strip() for h in header if h.strip()))

    # Group rows into pages of 50 rows for clean citations
    pages: List[ExtractedPage] = []
    batch = 50
    for start in range(0, len(lines), batch):
        page_text = clean_text("\n".join(lines[start : start + batch]))
        if page_text:
            pages.append(ExtractedPage(page_number=(start // batch) + 1, text=page_text))
    if not pages:
        raise DocumentProcessingError("No readable text extracted from CSV file.")
    return pages


def extract_xlsx_pages(content: bytes) -> List[ExtractedPage]:
    try:
        wb = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentProcessingError("Invalid or corrupted XLSX workbook.") from exc

    pages: List[ExtractedPage] = []
    try:
        for sheet_idx, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            raw_rows = []
            for row in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip() for v in row]
                if any(vals):
                    raw_rows.append(vals)
            if not raw_rows:
                continue
            header = raw_rows[0]
            lines = [f"Sheet: {sheet_name}"]
            for r_idx, row_vals in enumerate(raw_rows[1:501], start=1):
                pairs = [
                    f"{header[i] if i < len(header) and header[i] else f'Col {i+1}'}: {val}"
                    for i, val in enumerate(row_vals)
                    if val
                ]
                if pairs:
                    lines.append(f"Row {r_idx}: " + " | ".join(pairs))
            if len(lines) == 1:
                lines.append("Headers: " + ", ".join(h for h in header if h))
            cleaned = clean_text("\n".join(lines))
            if cleaned:
                pages.append(ExtractedPage(page_number=sheet_idx, text=cleaned))
    finally:
        wb.close()

    if not pages:
        raise DocumentProcessingError("No readable data found in XLSX workbook.")
    return pages


def process_document(
    filename: str,
    content: bytes,
    allowed_extensions: Tuple[str, ...] = (".pdf", ".docx", ".txt", ".csv", ".xlsx"),
    max_file_size_bytes: int = 25 * 1024 * 1024,
) -> ProcessedDocument:
    ext = validate_file_basics(filename, content, allowed_extensions, max_file_size_bytes)
    file_hash = compute_file_hash(content)

    if ext == ".pdf":
        pages = extract_pdf_pages(content)
    elif ext == ".txt":
        pages = extract_txt_pages(content)
    elif ext == ".docx":
        pages = extract_docx_pages(content)
    elif ext == ".csv":
        pages = extract_csv_pages(content)
    elif ext == ".xlsx":
        pages = extract_xlsx_pages(content)
    else:
        raise DocumentProcessingError(f"Unsupported file format: {ext}", status_code=415)

    return ProcessedDocument(
        filename=Path(filename).name,
        file_type=ext.lstrip("."),
        file_size=len(content),
        file_hash=file_hash,
        pages=pages,
    )
