import hashlib
from io import StringIO
from pathlib import Path
import pandas as pd
from docx import Document as DocxDocument
from fastapi import APIRouter, Depends
from pptx import Presentation
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.ollama_client import get_embedding

router = APIRouter(prefix="/knowledge", tags=["Knowledge Base"])
KB_DIR = Path("storage/knowledge_base")

SUPPORTED_KB_EXTENSIONS = {
    ".md", ".txt", ".docx", ".pdf", ".pptx",
    ".xlsx", ".xlsm", ".xls", ".csv", ".tsv",
    ".json", ".xml", ".yaml", ".yml", ".html", ".htm",
    ".py", ".sql", ".js", ".ts", ".ini", ".cfg", ".log",
}

DEPT_MAP = {
    "organizational_knowledge": "organizational",
    "data_processing": "dp",
    "research_department": "research",
    "field_operations": "field",
    "quality_control": "qc",
    "information_technology": "it",
    "administration": "admin",
}

PROJECT_FOLDERS = {"velvet_clt_r7", "raven_clt_r2", "nero_r3_r5"}


def _read_docx_full(path: Path) -> str:
    doc = DocxDocument(path)
    parts: list[str] = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())
    for t_idx, table in enumerate(doc.tables, start=1):
        rows_text: list[str] = [f"\n[Table {t_idx}]"]
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                rows_text.append(" | ".join(cells))
        if len(rows_text) > 1:
            parts.append("\n".join(rows_text))
    return "\n\n".join(parts).strip()


def _read_pdf_full(path: Path) -> str:
    reader = PdfReader(str(path))
    pages: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages.append(f"[Page {idx}]\n{txt}")
    return "\n\n".join(pages).strip()


def _read_pptx_full(path: Path) -> str:
    prs = Presentation(str(path))
    slides: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        items: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    items.append(t)
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(cells):
                        items.append(" | ".join(cells))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                items.append(f"Notes: {notes}")
        if items:
            slides.append(f"[Slide {idx}]\n" + "\n".join(items))
    return "\n\n".join(slides).strip()


def _df_to_readable_text(df: pd.DataFrame, label: str) -> str:
    clean = df.dropna(how="all").fillna("")
    if clean.empty:
        return ""
    headers = [str(c).strip() for c in clean.columns]
    lines = [f"[Sheet: {label} | Rows: {len(clean)}]", " | ".join(headers)]
    for _, row in clean.iterrows():
        vals = [str(row[c]).strip().replace("\n", " ") for c in clean.columns]
        if any(vals):
            lines.append(" | ".join(vals))
    return "\n".join(lines)


def _read_spreadsheet_full(path: Path, ext: str) -> str:
    from app.services.file_reader import _extract_clean_excel_sheet
    if ext in {".csv", ".tsv"}:
        sep = "\t" if ext == ".tsv" else ","
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin1"):
            try:
                df = pd.read_csv(StringIO(raw.decode(enc)), sep=sep)
                return _df_to_readable_text(df, path.name)
            except Exception:
                continue
        return ""

    raw = path.read_bytes()
    _, sheet_names = _extract_clean_excel_sheet(raw)
    sheets_out: list[str] = []
    for s_name in sheet_names:
        df, _ = _extract_clean_excel_sheet(raw, sheet_name=s_name)
        block = _df_to_readable_text(df, str(s_name))
        if block:
            sheets_out.append(block)
    return "\n\n".join(sheets_out).strip()


def _read_kb_file(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".docx":
        return _read_docx_full(path)
    if ext == ".pdf":
        return _read_pdf_full(path)
    if ext == ".pptx":
        return _read_pptx_full(path)
    if ext in {".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}:
        return _read_spreadsheet_full(path, ext)
    return path.read_text(encoding="utf-8", errors="replace").strip()


def _extract_path_metadata(rel_path: Path) -> dict[str, str | None]:
    parts = [p.lower() for p in rel_path.parts[:-1]]
    top_folder = parts[0] if parts else "general"
    dept_code = DEPT_MAP.get(top_folder, top_folder)
    category = parts[1] if len(parts) > 1 else "general"
    sub = parts[2] if len(parts) > 2 else None
    project_code = sub.upper() if sub in PROJECT_FOLDERS else None

    return {
        "department_code": dept_code,
        "category": category,
        "subcategory": sub,
        "project_code": project_code,
    }


def _chunk_text(content: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(content):
        end = start + max_chars
        chunks.append(content[start:end].strip())
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


async def sync_knowledge_base_dir(db: AsyncSession) -> dict:
    KB_DIR.mkdir(parents=True, exist_ok=True)
    synced_files: list[dict] = []
    skipped_files: list[str] = []
    failed_files: list[dict] = []
    active_rel_names: set[str] = set()

    for path in sorted(KB_DIR.rglob("*")):
        if not path.is_file() or path.name.startswith("~$"):
            continue
        ext = path.suffix.lower()
        if ext not in SUPPORTED_KB_EXTENSIONS:
            continue

        rel_path = path.relative_to(KB_DIR)
        rel_name = str(rel_path).replace("\\", "/")
        active_rel_names.add(rel_name)

        try:
            raw_text = _read_kb_file(path)
        except Exception as exc:
            failed_files.append({"file": rel_name, "error": f"{type(exc).__name__}: {exc}"})
            continue

        if not raw_text:
            continue

        file_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        meta = _extract_path_metadata(rel_path)

        existing = (
            await db.execute(
                text("SELECT id, file_hash FROM documents WHERE file_name = :fn"),
                {"fn": rel_name},
            )
        ).mappings().first()

        if existing and existing["file_hash"] == file_hash:
            skipped_files.append(rel_name)
            continue

        if existing:
            await db.execute(text("DELETE FROM documents WHERE id = :id"), {"id": existing["id"]})

        doc_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO documents
                        (title, file_name, file_hash, department_code, category, subcategory, project_code, is_approved)
                    VALUES
                        (:title, :fn, :fh, :dept, :cat, :sub, :proj, TRUE)
                    RETURNING id
                    """
                ),
                {
                    "title": path.stem.replace("_", " ").title(),
                    "fn": rel_name,
                    "fh": file_hash,
                    "dept": meta["department_code"],
                    "cat": meta["category"],
                    "sub": meta["subcategory"],
                    "proj": meta["project_code"],
                },
            )
        ).mappings().first()

        doc_id = doc_row["id"]
        chunks = _chunk_text(raw_text)
        for idx, chunk in enumerate(chunks):
            emb = await get_embedding(chunk)
            vec_literal = "[" + ",".join(f"{x:.8f}" for x in emb) + "]"
            await db.execute(
                text(
                    """
                    INSERT INTO document_chunks (document_id, chunk_index, content, embedding)
                    VALUES (:doc_id, :idx, :content, CAST(:vec AS vector))
                    """
                ),
                {"doc_id": doc_id, "idx": idx, "content": chunk, "vec": vec_literal},
            )

        synced_files.append({"file": rel_name, "chunks": len(chunks), **meta})

    # Clean up DB entries for files deleted from storage/knowledge_base
    existing_rows = (await db.execute(text("SELECT id, file_name FROM documents"))).mappings().all()
    removed_files: list[str] = []
    for row in existing_rows:
        if row["file_name"] not in active_rel_names:
            await db.execute(text("DELETE FROM documents WHERE id = :id"), {"id": row["id"]})
            removed_files.append(row["file_name"])

    await db.commit()
    return {
        "status": "ok",
        "synced_count": len(synced_files),
        "synced_files": synced_files,
        "skipped_unchanged": len(skipped_files),
        "removed_deleted": removed_files,
        "failed_files": failed_files,
    }


@router.post("/sync")
async def sync_knowledge_base(db: AsyncSession = Depends(get_db)) -> dict:
    return await sync_knowledge_base_dir(db)


@router.get("/documents")
async def list_knowledge_documents(db: AsyncSession = Depends(get_db)) -> dict:
    rows = (
        await db.execute(
            text(
                """
                SELECT d.id, d.title, d.file_name, d.department_code, d.category, d.subcategory, d.project_code,
                       COUNT(c.id) AS chunk_count, d.updated_at
                FROM documents d
                LEFT JOIN document_chunks c ON c.document_id = d.id
                GROUP BY d.id
                ORDER BY d.department_code, d.file_name
                """
            )
        )
    ).mappings().all()
    return {"total_documents": len(rows), "documents": [dict(r) for r in rows]}