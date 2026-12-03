import asyncio
import json
from pathlib import Path
import time
import traceback
from uuid import UUID
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.services.file_reader import inspect_uploaded_file
from app.services.task_executor import OUTPUTS_DIR, execute_user_task, execute_user_task_stream

router = APIRouter(prefix="/tasks", tags=["Tasks & Skills"])
WORKSPACE_DIR = Path("storage/workspace")
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)


def _to_uuid_list(ids: list[str] | None) -> list[UUID]:
    if not ids:
        return []
    out: list[UUID] = []
    for item in ids:
        try:
            out.append(UUID(str(item)))
        except ValueError:
            continue
    return out


def _resolve_workspace_file(rel_path_str: str) -> tuple[str, bytes]:
    base = WORKSPACE_DIR.resolve()
    target = (WORKSPACE_DIR / rel_path_str).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Workspace file not found: {rel_path_str}")
    return target.name, target.read_bytes()


async def _collect_input_files(
    files: list[UploadFile] | None,
    workspace_file: str | None,
) -> list[tuple[str, bytes]]:
    collected: list[tuple[str, bytes]] = []
    if files:
        for f in files:
            if f is not None and f.filename:
                raw = await f.read()
                if raw:
                    collected.append((f.filename, raw))
    if workspace_file and workspace_file.strip():
        collected.append(_resolve_workspace_file(workspace_file))
    return collected


@router.get("/workspace/files")
async def list_workspace_files() -> dict:
    files = sorted(
        str(p.relative_to(WORKSPACE_DIR)).replace("\\", "/")
        for p in WORKSPACE_DIR.rglob("*")
        if p.is_file() and not p.name.startswith("~$")
    )
    return {"workspace_dir": str(WORKSPACE_DIR), "count": len(files), "files": files}


@router.post("/workspace/inspect")
async def inspect_workspace_file_endpoint(
    workspace_file: str = Form(...),
    sheet_name: str | None = Form(default=None),
) -> dict:
    file_name, raw_bytes = _resolve_workspace_file(workspace_file)
    try:
        return inspect_uploaded_file(file_name=file_name, raw_bytes=raw_bytes, sheet_name=sheet_name or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/execute")
async def execute_task_endpoint(
    request: str = Form(...),
    files: list[UploadFile] | None = File(default=None),
    workspace_file: str | None = Form(default=None),
    sheet_name: str | None = Form(default=None),
    use_knowledge_base: bool = Form(default=False),
    department_code: str | None = Form(default=None),
    employee_username: str = Form(default="brillio_user"),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    start = time.perf_counter()
    input_files = await _collect_input_files(files, workspace_file)

    try:
        result = await execute_user_task(
            db=db,
            user_request=request,
            input_files=input_files,
            sheet_name=sheet_name or None,
            use_knowledge_base=use_knowledge_base,
            department_code=department_code or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc

    latency_ms = int((time.perf_counter() - start) * 1000)
    names_label = ", ".join(fn for fn, _ in input_files)
    await db.execute(
        text(
            """
            INSERT INTO audit_logs
                (employee_username, assistant_module, action_type, input_summary, referenced_doc_ids, output_summary, status, latency_ms)
            VALUES
                (:user, 'tasks', :skill, :inp, :docs, :out, 'success', :lat)
            """
        ),
        {
            "user": employee_username,
            "skill": result["skill_used"],
            "inp": (f"[{names_label}] {request}" if names_label else request)[:500],
            "docs": _to_uuid_list(result.get("referenced_doc_ids")),
            "out": result["answer"][:1000],
            "lat": latency_ms,
        },
    )
    await db.commit()
    return JSONResponse(content={**result, "latency_ms": latency_ms})


@router.post("/execute/stream")
async def execute_task_stream_endpoint(
    request: str = Form(...),
    files: list[UploadFile] | None = File(default=None),
    workspace_file: str | None = Form(default=None),
    sheet_name: str | None = Form(default=None),
    use_knowledge_base: bool = Form(default=False),
    department_code: str | None = Form(default=None),
    employee_username: str = Form(default="brillio_user"),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    input_files = await _collect_input_files(files, workspace_file)
    names_label = ", ".join(fn for fn, _ in input_files)

    async def event_generator():
        start = time.perf_counter()
        try:
            async for item in execute_user_task_stream(
                db=db,
                user_request=request,
                input_files=input_files,
                sheet_name=sheet_name or None,
                use_knowledge_base=use_knowledge_base,
                department_code=department_code or None,
            ):
                if item["event"] == "done":
                    result = item["data"]
                    latency_ms = int((time.perf_counter() - start) * 1000)
                    await db.execute(
                        text(
                            """
                            INSERT INTO audit_logs
                                (employee_username, assistant_module, action_type, input_summary, referenced_doc_ids, output_summary, status, latency_ms)
                            VALUES
                                (:user, 'tasks', :skill, :inp, :docs, :out, 'success', :lat)
                            """
                        ),
                        {
                            "user": employee_username,
                            "skill": result["skill_used"],
                            "inp": (f"[{names_label}] {request}" if names_label else request)[:500],
                            "docs": _to_uuid_list(result.get("referenced_doc_ids")),
                            "out": result["answer"][:1000],
                            "lat": latency_ms,
                        },
                    )
                    await db.commit()
                    payload = json.dumps({**result, "latency_ms": latency_ms})
                    yield f"event: done\ndata: {payload}\n\n"
                else:
                    payload = json.dumps({"text": item["data"]})
                    yield f"event: {item['event']}\ndata: {payload}\n\n"
        except Exception as exc:
            traceback.print_exc()
            err_payload = json.dumps({"detail": f"{type(exc).__name__}: {exc}"})
            yield f"event: error\ndata: {err_payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/download/{artifact_name}")
async def download_artifact(artifact_name: str) -> FileResponse:
    safe_name = Path(artifact_name).name
    target = OUTPUTS_DIR / safe_name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Generated file not found.")
    return FileResponse(path=target, filename=safe_name, media_type="application/octet-stream")


def _build_artifact_preview(target: Path, max_chars: int = 40000) -> dict:
    ext = target.suffix.lower()
    blocks = []
    if ext == ".docx":
        from docx import Document
        from docx.oxml.text.paragraph import CT_P
        from docx.oxml.table import CT_Tbl
        from docx.text.paragraph import Paragraph
        from docx.table import Table

        doc = Document(str(target))
        lines = []
        for child in doc.element.body.iterchildren():
            if isinstance(child, CT_P):
                p = Paragraph(child, doc)
                txt = (p.text or "").strip()
                if not txt:
                    continue
                style_name = (p.style.name if p.style else "").lower()
                if "heading 1" in style_name or style_name == "title":
                    blocks.append({"type": "h1", "text": txt})
                    lines.append(f"# {txt}")
                elif "heading 2" in style_name or "subtitle" in style_name:
                    blocks.append({"type": "h2", "text": txt})
                    lines.append(f"## {txt}")
                elif "heading" in style_name:
                    blocks.append({"type": "h3", "text": txt})
                    lines.append(f"### {txt}")
                elif "list bullet" in style_name:
                    blocks.append({"type": "ul_item", "text": txt})
                    lines.append(f"- {txt}")
                elif "list number" in style_name:
                    blocks.append({"type": "ol_item", "text": txt})
                    lines.append(f"1. {txt}")
                else:
                    blocks.append({"type": "p", "text": txt})
                    lines.append(txt)
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, doc)
                rows_data = []
                for row in tbl.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    rows_data.append(cells)
                    lines.append(" | ".join(cells))
                if rows_data:
                    blocks.append({"type": "table", "rows": rows_data})
        text = "\n".join(lines).strip() or "(Empty .docx document)"
        kind = "docx"
    elif ext in {".xlsx", ".xlsm", ".csv"}:
        import csv
        import openpyxl
        if ext == ".csv":
            raw_csv = target.read_text(encoding="utf-8", errors="replace")
            rows_data = list(csv.reader(raw_csv.splitlines()))[:120]
            if rows_data:
                blocks.append({"type": "h2", "text": target.name})
                blocks.append({"type": "table", "rows": rows_data})
            text = raw_csv
            kind = "csv"
        else:
            wb = openpyxl.load_workbook(str(target), data_only=True)
            parts = []
            for sheet in wb.sheetnames:
                ws = wb[sheet]
                parts.append(f"=== Sheet: {sheet} ===")
                sheet_rows = []
                for row in ws.iter_rows(values_only=True):
                    if any(v is not None and str(v).strip() != "" for v in row):
                        vals = ["" if v is None else str(v) for v in row]
                        sheet_rows.append(vals)
                        parts.append(" | ".join(vals))
                        if len(sheet_rows) >= 120:
                            parts.append("... (truncated at 120 non-empty rows)")
                            break
                blocks.append({"type": "h2", "text": sheet})
                if sheet_rows:
                    blocks.append({"type": "table", "rows": sheet_rows})
                else:
                    blocks.append({"type": "p", "text": "(Empty sheet)"})
            text = "\n".join(parts).strip() or "(Empty workbook)"
            kind = "xlsx"
    else:
        text = target.read_text(encoding="utf-8", errors="replace")
        kind = ext.lstrip(".") or "text"

    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars] + "\n... (preview truncated)"
    return {
        "filename": target.name,
        "kind": kind,
        "truncated": truncated,
        "blocks": blocks,
        "preview": text,
    }


@router.get("/preview/{artifact_name}")
async def preview_artifact(artifact_name: str) -> dict:
    safe_name = Path(artifact_name).name
    out_root = Path(OUTPUTS_DIR).resolve()
    target = (out_root / safe_name).resolve()
    if target.parent != out_root or not target.is_file():
        raise HTTPException(status_code=404, detail="Generated file not found.")
    try:
        return _build_artifact_preview(target)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read preview: {exc}") from exc

class TaskReviewRequest(BaseModel):
    verdict: str = Field(..., pattern="^(approved|flagged)$")
    comment: str = Field(default="", max_length=4000)
    audit_log_id: int | None = None
    output_excerpt: str = Field(default="", max_length=4000)


@router.post("/review")
async def review_task_output(
    payload: TaskReviewRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    async def _do_save() -> dict:
        await db.execute(text("SET LOCAL lock_timeout = '3s'"))
        await db.execute(text("SET LOCAL statement_timeout = '5s'"))
        log_id = payload.audit_log_id
        if log_id is None:
            latest = await db.execute(
                text("SELECT id FROM audit_logs ORDER BY id DESC LIMIT 1")
            )
            row = latest.first()
            if row:
                log_id = int(row[0])

        result = await db.execute(
            text(
                """
                INSERT INTO audit_reviews (audit_log_id, verdict, comment, output_excerpt)
                VALUES (:log_id, :verdict, :comment, :excerpt)
                RETURNING id, audit_log_id, verdict, comment, created_at
                """
            ),
            {
                "log_id": log_id,
                "verdict": payload.verdict,
                "comment": payload.comment.strip(),
                "excerpt": payload.output_excerpt.strip()[:2000],
            },
        )
        saved = result.mappings().first()
        await db.commit()
        return {
            "status": "ok",
            "review": {
                "id": saved["id"],
                "audit_log_id": saved["audit_log_id"],
                "verdict": saved["verdict"],
                "comment": saved["comment"],
                "created_at": saved["created_at"].isoformat() if saved["created_at"] else None,
            },
        }

    try:
        return await asyncio.wait_for(_do_save(), timeout=8.0)
    except asyncio.TimeoutError:
        await db.rollback()
        raise HTTPException(
            status_code=504,
            detail="Timed out saving review to PostgreSQL (possible lock or heavy task contention). Try again once active runs settle.",
        )
    except Exception as exc:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to save review: {exc}")
    return {
        "status": "ok",
        "review": {
            "id": saved["id"],
            "audit_log_id": saved["audit_log_id"],
            "verdict": saved["verdict"],
            "comment": saved["comment"],
            "created_at": saved["created_at"].isoformat() if saved["created_at"] else None,
        },
    }
