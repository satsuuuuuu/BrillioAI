from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.files import router as files_router
from app.api.knowledge import router as knowledge_router
from app.api.knowledge import sync_knowledge_base_dir
from app.api.system import health_check as system_health_check
from app.api.system import router as system_router
from app.api.tasks import router as tasks_router
from app.core.database import AsyncSessionLocal, get_db, init_db

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    try:
        async with AsyncSessionLocal() as session:
            await sync_knowledge_base_dir(session)
    except Exception as exc:
        print(f"[Startup KB Sync Warning]: {exc}")
    yield


app = FastAPI(
    title="Brillio AI Companion",
    description="Generalist internal assistant, knowledge retrieval, file reader, and QPSMR skill executor.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(system_router)
app.include_router(knowledge_router)
app.include_router(files_router)
app.include_router(tasks_router)

for mount_path, subdir in (
    ("/css", FRONTEND_DIR / "css"),
    ("/js", FRONTEND_DIR / "js"),
    ("/assets", FRONTEND_DIR / "assets"),
    ("/resources", FRONTEND_DIR / "assets"),
):
    if subdir.exists():
        app.mount(mount_path, StaticFiles(directory=str(subdir)), name=mount_path.lstrip("/"))


@app.get("/health")
async def root_health(db: AsyncSession = Depends(get_db)) -> dict:
    return await system_health_check(db)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def home_ui():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file, media_type="text/html")
    return HTMLResponse("<h1>Brillio AI Companion</h1><p>frontend/index.html not found.</p>", status_code=404)
