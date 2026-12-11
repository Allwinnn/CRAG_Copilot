import json
from collections.abc import Callable
from pathlib import Path

from langchain_community.document_loaders import CSVLoader, PyPDFLoader, WebBaseLoader
from langchain_core.documents import Document

from ingestion.security import SUPPORTED_EXTENSIONS, validate_external_url


def _load_text(file_path: str) -> list[Document]:
    text = Path(file_path).read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return []
    return [Document(page_content=text, metadata={"source": file_path})]


def _load_docx(file_path: str) -> list[Document]:
    from docx import Document as DocxDocument

    doc = DocxDocument(file_path)
    parts: list[str] = []
    for paragraph in doc.paragraphs:
        if paragraph.text.strip():
            parts.append(paragraph.text)
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_text:
                parts.append(row_text)
    content = "\n\n".join(parts)
    if not content.strip():
        return []
    return [Document(page_content=content, metadata={"source": file_path})]


def _load_pptx(file_path: str) -> list[Document]:
    from pptx import Presentation

    prs = Presentation(file_path)
    docs: list[Document] = []
    for slide_idx, slide in enumerate(prs.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = "\n".join(p.text for p in shape.text_frame.paragraphs if p.text.strip())
                if text:
                    parts.append(text)
            if shape.has_table:
                for row in shape.table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        parts.append(row_text)
        slide_text = "\n".join(parts).strip()
        if slide_text:
            docs.append(
                Document(
                    page_content=slide_text,
                    metadata={"source": file_path, "page": slide_idx},
                )
            )
    return docs


def _load_xlsx(file_path: str) -> list[Document]:
    from openpyxl import load_workbook

    wb = load_workbook(file_path, read_only=True, data_only=True)
    docs: list[Document] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_text: list[str] = []
            for row in ws.iter_rows(values_only=True):
                cells = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
                if cells:
                    rows_text.append(" | ".join(cells))
            if rows_text:
                docs.append(
                    Document(
                        page_content=f"Sheet: {sheet_name}\n" + "\n".join(rows_text),
                        metadata={"source": file_path, "sheet": sheet_name},
                    )
                )
    finally:
        wb.close()
    return docs


def _load_json(file_path: str) -> list[Document]:
    raw = Path(file_path).read_text(encoding="utf-8", errors="replace")
    data = json.loads(raw)
    if isinstance(data, list):
        docs: list[Document] = []
        for idx, item in enumerate(data):
            text = json.dumps(item, indent=2, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
            if text.strip():
                docs.append(Document(page_content=text, metadata={"source": file_path, "record": idx}))
        return docs
    text = json.dumps(data, indent=2, ensure_ascii=False) if isinstance(data, dict) else str(data)
    return [Document(page_content=text, metadata={"source": file_path})] if text.strip() else []


_CUSTOM_LOADERS: dict[str, Callable[[str], list[Document]]] = {
    ".docx": _load_docx,
    ".pptx": _load_pptx,
    ".xlsx": _load_xlsx,
    ".md": _load_text,
    ".txt": _load_text,
    ".json": _load_json,
}


def load_file(file_path: str) -> list[Document]:
    ext = Path(file_path).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type: {ext}")
    if ext == ".pdf":
        docs = PyPDFLoader(file_path).load()
    elif ext == ".csv":
        docs = CSVLoader(file_path).load()
    else:
        docs = _CUSTOM_LOADERS[ext](file_path)

    for doc in docs:
        doc.metadata["source_file"] = Path(file_path).name
    return docs


def load_url(url: str) -> list[Document]:
    safe_url = validate_external_url(url)
    loader = WebBaseLoader(safe_url, requests_kwargs={"timeout": 15})
    docs = loader.load()
    for doc in docs:
        doc.metadata["source_file"] = safe_url
    return docs


def load_url_recursive(url: str, max_depth: int = 2) -> list[Document]:
    from langchain_community.document_loaders.recursive_url_loader import (
        RecursiveUrlLoader,
    )

    safe_url = validate_external_url(url)
    loader = RecursiveUrlLoader(
        url=safe_url,
        max_depth=max_depth,
        prevent_outside=True,
        timeout=15,
    )
    docs = loader.load()
    for doc in docs:
        doc.metadata["source_file"] = doc.metadata.get("source", safe_url)
    return docs
