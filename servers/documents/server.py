"""Documents MCP server: upload text/PDF/DOCX files and ask questions about them."""

from __future__ import annotations

import asyncio
import html
import io
import os
import re
import zipfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile

from servers.documents.store import DocumentStore
from servers.internal.mcpcommon import (
    ToolError,
    create_mcp_app,
    string_arg,
    tool,
)

TOOLS = [
    tool(
        "upload_document",
        "Upload a document to the knowledge base",
        {
            "name": {"type": "string", "description": "Document name, e.g. report.pdf"},
            "content": {"type": "string", "description": "Document text"},
        },
        ["name", "content"],
    ),
    tool(
        "ask_document",
        "Ask a question about uploaded documents",
        {
            "question": {"type": "string", "description": "Your question"},
            "document_name": {
                "type": "string",
                "description": "Optional specific document name",
            },
        },
        ["question"],
    ),
    tool("list_documents", "List all uploaded documents"),
]

MAX_UPLOAD = 25 * 1024 * 1024


def _extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ToolError("PDF support requires pypdf (pip install pypdf)") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise ToolError(f"could not read PDF: {exc}") from exc
    text = "\n\n".join(page.strip() for page in pages if page.strip())
    if not text:
        raise ToolError("PDF has no extractable text (is it a scanned image?)")
    return text


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            xml = archive.read("word/document.xml").decode("utf-8", "replace")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ToolError(f"could not read DOCX: {exc}") from exc
    xml = xml.replace("</w:p>", "\n")
    text = re.sub(r"<[^>]+>", "", xml)
    return html.unescape(text)


def _extract_text(data: bytes, name: str, content_type: str) -> str:
    lowered = name.lower()
    if lowered.endswith(".pdf") or content_type == "application/pdf":
        return _extract_pdf(data)
    if lowered.endswith(".docx"):
        return _extract_docx(data)
    text = data.decode("utf-8", errors="replace")
    if "\x00" in text:
        raise ToolError("unsupported binary file; upload text, PDF or DOCX")
    return text


def create_app(data_dir: Path | None = None):
    if data_dir is not None:
        db_path = Path(data_dir) / "documents.db"
    else:
        db_path = Path(os.getenv("DOCUMENTS_DB", "documents.db"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    store = DocumentStore(db_path)

    async def upload_document(args: dict[str, Any], _user: str) -> str:
        name = string_arg(args, "name")
        content = args.get("content")
        if not name:
            raise ToolError("name required")
        if not isinstance(content, str) or not content.strip():
            raise ToolError("content required")
        _, chunks = await asyncio.to_thread(store.add_document, name, content)
        return f"Document {name!r} uploaded ({chunks} chunks indexed)."

    async def ask_document(args: dict[str, Any], _user: str) -> str:
        question = string_arg(args, "question")
        if not question:
            raise ToolError("question required")
        document_name = string_arg(args, "document_name") or None
        return await asyncio.to_thread(store.ask, question, document_name)

    async def list_documents(_args: dict[str, Any], _user: str) -> str:
        documents = await asyncio.to_thread(store.list_documents)
        if not documents:
            return "No documents uploaded yet."
        lines = [
            f"  - {item['name']} ({item['chunk_count']} chunks, {item['characters']} chars)"
            for item in documents
        ]
        return f"Uploaded documents ({len(documents)}):\n" + "\n".join(lines)

    app = create_mcp_app(
        server_name="documents-server",
        tools=TOOLS,
        handlers={
            "upload_document": upload_document,
            "ask_document": ask_document,
            "list_documents": list_documents,
        },
        health_extra=lambda: {"documents_count": store.document_count()},
    )
    app.state.document_store = store

    @app.post("/upload")
    async def upload(request: Request):
        name = request.query_params.get("name") or ""
        content_type = request.headers.get("content-type", "")

        if "application/json" in content_type:
            try:
                payload = await request.json()
            except Exception:
                raise HTTPException(400, "invalid JSON") from None
            if not isinstance(payload, dict):
                raise HTTPException(400, "invalid JSON")
            name = str(payload.get("name") or name).strip() or "upload.txt"
            raw_content = payload.get("content")
            if not isinstance(raw_content, str) or not raw_content.strip():
                raise HTTPException(400, "content required")
            try:
                await asyncio.to_thread(store.add_document, name, raw_content)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            return {"status": "ok", "document": name}

        if "multipart/form-data" in content_type:
            form = await request.form()
            form_name = form.get("name")
            if isinstance(form_name, str) and form_name.strip():
                name = form_name.strip()
            upload_file: UploadFile | None = None
            for value in form.values():
                if isinstance(value, UploadFile):
                    upload_file = value
                    break
            if upload_file is None:
                raise HTTPException(400, "file field required")
            data = await upload_file.read()
            if not name:
                name = upload_file.filename or "upload.txt"
        else:
            data = await request.body()
            if not name:
                name = request.headers.get("x-filename") or "upload.txt"

        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "file too large (max 25 MB)")
        if not data:
            raise HTTPException(400, "empty file")

        name = Path(name).name

        # Extraction is CPU-heavy for large/scanned PDFs; keep it off the event
        # loop so health checks and other requests stay responsive.
        try:
            text = await asyncio.to_thread(_extract_text, data, name, content_type)
        except ToolError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # malformed PDF/DOCX must not kill the connection
            raise HTTPException(400, f"could not read {name}: {exc}") from exc

        try:
            _, chunks = await asyncio.to_thread(store.add_document, name, text)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "status": "ok",
            "document": name,
            "chunks": chunks,
            "characters": len(text),
        }

    @app.get("/documents")
    async def documents():
        items = await asyncio.to_thread(store.list_documents)
        return {"documents": items, "count": len(items)}

    return app
