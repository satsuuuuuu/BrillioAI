from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from app.services.file_reader import inspect_uploaded_file

router = APIRouter(prefix="/files", tags=["File Reader"])


@router.post("/inspect")
async def inspect_file_endpoint(
    file: UploadFile = File(...),
    sheet_name: str | None = Form(default=None),
) -> dict:
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided.")
    try:
        raw = await file.read()
        return inspect_uploaded_file(file_name=file.filename, raw_bytes=raw, sheet_name=sheet_name or None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc