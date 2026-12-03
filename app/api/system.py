import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.database import get_db

router = APIRouter(prefix="/system", tags=["System"])


@router.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)) -> dict:
    try:
        res = await db.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector';"))
        pgvector_version = res.scalar_one_or_none()
        if not pgvector_version:
            raise HTTPException(status_code=500, detail="pgvector extension not installed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database error: {exc}") from exc

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags")
            resp.raise_for_status()
            models = [m["name"] for m in resp.json().get("models", [])]
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Ollama unreachable: {exc}") from exc

    return {
        "status": "healthy",
        "pgvector_version": pgvector_version,
        "ollama_url": settings.ollama_base_url,
        "loaded_models": models,
    }