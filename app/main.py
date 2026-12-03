from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import AsyncSessionLocal, get_db, init_db
from app.routers.files import router as files_router
from app.routers.knowledge import router as knowledge_router
from app.routers.knowledge import sync_knowledge_base_dir
from app.routers.system import health_check as system_health_check
from app.routers.system import router as system_router
from app.routers.tasks import router as tasks_router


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

_resources_dir = Path(__file__).resolve().parent / "Resources"
if _resources_dir.exists():
    app.mount("/resources", StaticFiles(directory=str(_resources_dir)), name="resources")



@app.get("/health")
async def root_health(db: AsyncSession = Depends(get_db)) -> dict:
    return await system_health_check(db)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def home_ui() -> str:
    return r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Brillio AI Companion</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --sidebar-bg: #262626;
      --canvas-bg: #F4F5F6;
      --surface-white: #FFFFFF;
      --forest-card: #2B593F;
      --forest-card-dark: #214631;
      --user-green: #2B593F;
      --chip-mint: #53F2BE;
      --chip-x: #C93B3B;
      --accent-green: #42B873;
      --text-primary: #262B29;
      --text-muted: #9BA39F;
      --text-on-dark: #F3F6F4;
      --text-on-dark-muted: #B6C6BD;
      --border-dark: #1E2421;
      --border-subtle: #D5DBD7;
      --preview-header: #2B593F;
      --preview-body: #FFFFFF;
    }
    * { box-sizing: border-box; }
    body {
      font-family: 'Inter', system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      background: var(--canvas-bg);
      color: var(--text-primary);
      margin: 0;
      padding: 0;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }
    button, input, select, textarea { font-family: inherit; }

    .app-shell {
      min-height: 100vh;
      display: grid;
      grid-template-columns: 230px minmax(0, 1fr);
    }
    @media (max-width: 960px) {
      .app-shell {
        grid-template-columns: 1fr;
      }
    }

    /* Left Sidebar */
    .left-sidebar {
      background: var(--sidebar-bg);
      color: var(--text-on-dark);
      padding: 26px 20px 22px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 24px;
      position: sticky;
      top: 0;
      align-self: start;
      min-height: 100vh;
    }
    @media (max-width: 960px) {
      .left-sidebar {
        position: static;
        height: auto;
        flex-direction: row;
        align-items: center;
        flex-wrap: wrap;
        padding: 16px 20px;
      }
    }
    .brand-title {
      font-size: 1.45rem;
      font-weight: 700;
      letter-spacing: -0.02em;
      margin: 0 0 6px;
      color: #FFFFFF;
    }
    .brand-sub {
      font-size: 0.68rem;
      color: var(--text-on-dark-muted);
      line-height: 1.4;
    }
        .dev-toggle-btn {
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.18);
  color: #FFFFFF;
  font-weight: 600;
  font-size: 0.72rem;
  cursor: pointer;
  padding: 6px 10px;
  text-align: left;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.dev-toggle-btn:hover { background: rgba(255, 255, 255, 0.14); }
.dev-panel {
  display: none;
  flex-direction: column;
  gap: 8px;
  background: rgba(0, 0, 0, 0.24);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 8px;
  padding: 10px;
  font-size: 0.7rem;
}
.dev-panel.is-open { display: flex; }
.dev-switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--text-on-dark);
  cursor: pointer;
}
.dev-switch-row input { accent-color: var(--chip-mint); cursor: pointer; }
    .sidebar-footer {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    @media (max-width: 960px) {
      .sidebar-footer {
        flex-direction: row;
        align-items: center;
        flex-wrap: wrap;
      }
    }
    .sync-btn {
      background: transparent;
      border: none;
      color: #FFFFFF;
      font-weight: 700;
      font-size: 0.78rem;
      cursor: pointer;
      padding: 4px 0;
      text-align: left;
      border-radius: 4px;
    }
    .sync-btn:hover { text-decoration: underline; }
    .sync-btn:disabled { opacity: 0.5; cursor: wait; }
    .sidebar-links {
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }
    .sidebar-links a {
      color: var(--text-on-dark-muted);
      text-decoration: underline;
      text-underline-offset: 2px;
      font-size: 0.7rem;
    }
    .sidebar-links a:hover { color: #FFFFFF; }

    /* Main Right Column */
    .main-pane {
      display: flex;
      flex-direction: column;
      justify-content: flex-start;
      min-height: 100vh;
      padding: 44px 36px 370px;
      gap: 24px;
    }
    @media (max-width: 960px) {
      .main-pane { padding: 16px; min-height: auto; }
    }

    /* Conversation & Preview Stream */
        .chat-history {
      width: 100%;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }
    .history-turn {
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding-bottom: 14px;
      }
    .history-ai-answer {
      color: var(--text-primary);
      font-size: 0.78rem;
      line-height: 1.6;
      white-space: pre-wrap;
    }
        #runTaskBtn.is-stopping {
      background: #DC2626 !important;
      color: #FFFFFF !important;
      border-color: #DC2626 !important;
      cursor: pointer !important;
      opacity: 1 !important;
    }
    #runTaskBtn.is-stopping:hover {
      background: #B91C1C !important;
    }
    .stream-area {
      max-width: 780px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .stream-area.is-welcome {
      flex: 1;
      justify-content: center;
      align-items: center;
      text-align: center;
      min-height: calc(100vh - 260px);
    }
    .stream-area.is-welcome .ai-block {
      align-items: center;
    }
    .stream-area.is-welcome .answer {
      font-size: 0.92rem;
      font-weight: 500;
    }
    .user-row {
      display: none;
      flex-direction: column;
      align-items: flex-end;
      gap: 3px;
    }
    .user-tag {
      font-size: 0.62rem;
      color: var(--text-muted);
      padding-right: 2px;
    }
        .user-attachments {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 6px;
      margin-bottom: 4px;
      max-width: 420px;
    }
    .sent-file-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: var(--surface-white);
      color: var(--forest-card);
      border: 1px solid rgba(43, 89, 63, 0.28);
      border-radius: 10px;
      padding: 4px 10px;
      font-size: 0.68rem;
      font-weight: 600;
      box-shadow: 0 1px 4px rgba(30, 36, 33, 0.06);
      max-width: 240px;
    }
    .sent-file-pill svg {
      width: 14px;
      height: 14px;
      flex-shrink: 0;
    }
    .sent-file-pill span {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
.user-bubble {
      background: var(--user-green);
      color: #FFFFFF;
      border-radius: 14px;
      padding: 10px 16px;
      font-size: 0.76rem;
      max-width: 520px;
      white-space: pre-wrap;
      line-height: 1.45;
      box-shadow: 0 2px 6px rgba(43, 89, 63, 0.18);
    }

    .output-panel { display: none; flex-direction: column; gap: 14px; }

    .thinking-block { display: flex; flex-direction: column; gap: 3px; }
    .block-label-muted { font-size: 0.6rem; color: var(--text-muted); font-weight: 500; }
    .thinking-text {
      font-size: 0.64rem;
      line-height: 1.4;
      color: var(--text-muted);
      white-space: pre-wrap;
      margin: 0;
      max-height: 170px;
      overflow-y: auto;
    }
    ul.steps { margin: 4px 0 0; padding-left: 16px; color: var(--text-muted); font-size: 0.64rem; }

    .ai-block { display: flex; flex-direction: column; gap: 6px; }
    .ai-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .block-label-dark { font-size: 0.72rem; color: var(--text-primary); font-weight: 600; }
    .badge {
      display: none;
      background: var(--forest-card);
      color: #FFFFFF;
      padding: 2px 9px;
      border-radius: 999px;
      font-size: 0.64rem;
      font-weight: 600;
    }
    .answer {
      font-size: 0.78rem;
      color: var(--text-primary);
      white-space: pre-wrap;
    }
    .copy-pill {
      align-self: flex-start;
      background: var(--surface-white);
      border: 1px solid var(--accent-green);
      border-radius: 999px;
      padding: 2px 12px;
      font-size: 0.64rem;
      font-weight: 600;
      color: var(--forest-card);
      cursor: pointer;
    }
    .copy-pill:hover { background: #ECF9F1; }

    /* File Preview Card */
    .preview-card {
      display: none;
      border: 1.5px solid var(--forest-card);
      border-radius: 8px;
      overflow: hidden;
      background: var(--preview-body);
      box-shadow: 0 3px 12px rgba(30, 36, 33, 0.06);
    }
    .preview-bar {
      background: var(--preview-header);
      color: #FFFFFF;
      padding: 7px 12px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      font-size: 0.72rem;
      font-weight: 500;
    }
    .preview-actions { display: flex; align-items: center; gap: 8px; }
    .icon-action {
      background: transparent;
      border: none;
      padding: 2px;
      color: #FFFFFF;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      text-decoration: none;
    }
    .icon-action:hover { opacity: 0.8; }
    .preview-stage {
      min-height: 220px;
      max-height: 380px;
      overflow: auto;
      padding: 18px 22px;
      color: #1F2421;
      font-size: 0.78rem;
      line-height: 1.55;
      font-family: 'Inter', system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      background: #FFFFFF;
    }
    .doc-render h1 {
      font-size: 1.08rem;
      font-weight: 700;
      margin: 0 0 8px;
      color: #141917;
    }
    .doc-render h2 {
      font-size: 0.92rem;
      font-weight: 700;
      margin: 14px 0 6px;
      color: #1C2621;
      border-bottom: 1px solid #E6ECE8;
      padding-bottom: 3px;
    }
    .doc-render h3 {
      font-size: 0.82rem;
      font-weight: 600;
      margin: 10px 0 4px;
      color: #26332D;
    }
    .doc-render p {
      margin: 0 0 7px;
      white-space: pre-wrap;
    }
    .doc-render ul, .doc-render ol {
      margin: 4px 0 10px;
      padding-left: 20px;
    }
    .doc-render li {
      margin-bottom: 3px;
    }
    .doc-table-wrap {
      width: 100%;
      overflow-x: auto;
      margin: 8px 0 12px;
    }
    .doc-render table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.72rem;
    }
    .doc-render th, .doc-render td {
      border: 1px solid #D5DDD8;
      padding: 6px 9px;
      text-align: left;
      vertical-align: top;
    }
    .doc-render th {
      background: #F1F5F3;
      font-weight: 700;
      color: #1B2420;
    }
    .doc-render tr:nth-child(even) td {
      background: #FAFBFB;
    }
    .preview-stage.is-placeholder {
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 220px;
      text-align: center;
      font-family: inherit;
      font-size: 1.15rem;
      font-weight: 500;
      color: var(--text-primary);
    }

    /* Collapsible Json Drawer */
    details.json-drawer { font-size: 0.72rem; color: var(--text-primary); }
    details.json-drawer summary {
      cursor: pointer;
      font-weight: 500;
      user-select: none;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .json-tools { display: inline-flex; gap: 6px; }
    .pill-btn-sm {
      background: var(--surface-white);
      border: 1px solid var(--border-subtle);
      border-radius: 999px;
      padding: 2px 10px;
      font-size: 0.62rem;
      font-weight: 500;
      color: var(--text-primary);
      cursor: pointer;
    }
    .pill-btn-sm:hover { background: #E9EEEB; }
    pre#rawJson {
      background: var(--surface-white);
      border: 1px solid var(--border-subtle);
      border-radius: 6px;
      padding: 10px;
      font-size: 0.72rem;
      max-height: 260px;
      overflow: auto;
      white-space: pre-wrap;
      word-break: break-word;
      margin-top: 6px;
    }
    pre#rawJson.expanded-full { max-height: none; }

    /* Green Review Bar */
    .review-card {
      background: var(--forest-card);
      color: #FFFFFF;
      border-radius: 8px;
      padding: 10px 14px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .review-row {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      font-size: 0.72rem;
    }
    .approve-btn {
      background: var(--surface-white);
      color: var(--forest-card);
      border: none;
      border-radius: 999px;
      padding: 2px 12px;
      font-size: 0.68rem;
      font-weight: 600;
      cursor: pointer;
    }
    .approve-btn:hover { filter: brightness(0.96); }
    .flag-link {
      background: transparent;
      border: none;
      color: #E07A7A;
      font-size: 0.68rem;
      font-weight: 600;
      cursor: pointer;
      padding: 2px 4px;
    }
    .flag-link:hover { text-decoration: underline; }
    .review-input {
      width: 100%;
      background: transparent;
      border: none;
      border-bottom: 1px solid rgba(255, 255, 255, 0.35);
      padding: 4px 2px;
      font-size: 0.7rem;
      color: #FFFFFF;
    }
    .review-input::placeholder { color: rgba(255, 255, 255, 0.65); }
    .review-input:focus { outline: none; border-bottom-color: #FFFFFF; }

    /* Bottom Dock 3-Column Grid */
    .bottom-dock {
      position: fixed;
      left: 230px;
      right: 0;
      bottom: 0;
      z-index: 30;
      display: grid;
      grid-template-columns: 215px minmax(0, 820px) 225px;
      justify-content: center;
      gap: 20px;
      align-items: end;
      width: auto;
      max-width: none;
      margin: 0 auto;
      padding: 12px 36px 20px;
      background: linear-gradient(to top, var(--canvas-bg) 86%, rgba(244, 245, 246, 0));
    }
    @media (max-width: 1240px) {
      .main-pane {
        padding-bottom: 400px;
      }
      .bottom-dock {
        grid-template-columns: 1fr;
        max-width: 820px;
        gap: 12px;
      }
    }
    @media (max-width: 960px) {
      .main-pane {
        padding: 16px 16px 380px;
      }
      .bottom-dock {
        left: 0;
        padding: 10px 16px 16px;
      }
    }

    .green-panel {
      background: var(--forest-card);
      color: #FFFFFF;
      border-radius: 12px;
      padding: 14px 16px;
      box-shadow: 0 4px 14px rgba(30, 36, 33, 0.08);
    }
    .panel-label {
      display: block;
      font-size: 0.7rem;
      font-weight: 500;
      color: #FFFFFF;
      margin-bottom: 8px;
    }
    .panel-label a { color: #A9F5CE; font-size: 0.64rem; }
    .green-underline-input {
      width: 100%;
      background: transparent;
      border: none;
      border-bottom: 1px solid rgba(255, 255, 255, 0.45);
      padding: 4px 2px;
      font-size: 0.72rem;
      color: #FFFFFF;
    }
    .green-underline-input::placeholder { color: rgba(255, 255, 255, 0.55); }
    .green-underline-input:focus { outline: none; border-bottom-color: #FFFFFF; }
    .green-select {
      width: 100%;
      margin-top: 8px;
      background: var(--forest-card-dark);
      border: 1px solid rgba(255, 255, 255, 0.25);
      border-radius: 6px;
      padding: 5px 8px;
      font-size: 0.68rem;
      color: #FFFFFF;
    }
    .green-select:focus { outline: none; }

    /* Center Composer Card */
    .composer-card {
      background: var(--forest-card);
      color: #FFFFFF;
      border-radius: 14px;
      padding: 14px 16px;
      box-shadow: 0 6px 18px rgba(30, 36, 33, 0.12);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .chips-row {
      display: none;
      flex-wrap: wrap;
      gap: 8px;
    }
    .file-chip {
      position: relative;
      display: inline-flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 5px;
      background: var(--chip-mint);
      color: #16231D;
      border: 1.5px solid rgba(22, 35, 29, 0.35);
      border-radius: 8px;
      padding: 10px 8px 7px;
      font-size: 0.64rem;
      font-weight: 500;
      width: 86px;
      height: 86px;
      text-align: center;
      overflow: hidden;
      flex-shrink: 0;
    }
    .file-chip.is-image {
      padding: 3px;
      gap: 0;
      border: 2px solid #FFFFFF;
      box-shadow: 0 2px 6px rgba(0, 0, 0, 0.22);
    }
    .file-chip-icon {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      color: #16231D;
      line-height: 1;
      width: 44px;
      height: 44px;
      overflow: hidden;
      border-radius: 5px;
    }
    .file-chip.is-image .file-chip-icon {
      width: 100%;
      height: 100%;
      border-radius: 5px;
    }
    .file-chip-thumb {
      width: 100%;
      height: 100%;
      object-fit: cover;
      border-radius: 5px;
      display: block;
    }
    .file-chip.is-image .file-chip-name {
      position: absolute;
      left: 3px;
      right: 3px;
      bottom: 3px;
      padding: 2px 4px;
      border-radius: 0 0 4px 4px;
      background: rgba(22, 35, 29, 0.78);
      color: #FFFFFF;
      font-size: 0.56rem;
    }
    .file-chip.is-image .chip-remove {
      background: rgba(255, 255, 255, 0.9);
      border-radius: 50%;
    }
    .file-chip-name {
      width: 100%;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .chip-remove {
      position: absolute;
      top: 4px;
      right: 4px;
      width: 16px;
      height: 16px;
      background: transparent;
      border: none;
      color: var(--chip-x);
      font-size: 0.82rem;
      font-weight: 700;
      line-height: 1;
      padding: 0;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
    }
    .chip-remove:hover { opacity: 0.75; }
    .prompt-input {
      width: 100%;
      background: transparent;
      border: none;
      border-bottom: 1px solid rgba(255, 255, 255, 0.35);
      padding: 5px 2px;
      font-size: 0.74rem;
      line-height: 1.45;
      color: #FFFFFF;
      resize: none;
      min-height: 28px;
      max-height: 200px;
      overflow-y: auto;
    }
    .prompt-input::placeholder { color: rgba(255, 255, 255, 0.65); }
    .prompt-input:focus { outline: none; border-bottom-color: #FFFFFF; }

    .composer-controls {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }
    .ctrl-group { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .add-file-btn {
      background: var(--surface-white);
      border: none;
      border-radius: 999px;
      padding: 5px 11px;
      font-size: 0.68rem;
      font-weight: 600;
      color: var(--forest-card);
      display: inline-flex;
      align-items: center;
      gap: 5px;
      cursor: pointer;
    }
    .add-file-btn:hover { filter: brightness(0.96); }
    .file-status {
      font-size: 0.64rem;
      color: rgba(255, 255, 255, 0.75);
      padding-right: 6px;
    }
    .kb-check {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-size: 0.68rem;
      color: #FFFFFF;
      cursor: pointer;
    }
    .kb-check input { accent-color: var(--chip-mint); cursor: pointer; }

    .dept-select {
      background: var(--surface-white);
      color: var(--forest-card);
      border: none;
      border-radius: 999px;
      padding: 5px 12px;
      font-size: 0.68rem;
      font-weight: 600;
      cursor: pointer;
    }
    .dept-select:focus { outline: none; }

    .inspect-btn {
      background: var(--surface-white);
      color: var(--forest-card);
      border: none;
      border-radius: 999px;
      padding: 5px 12px;
      font-size: 0.68rem;
      font-weight: 600;
      cursor: pointer;
    }
    .inspect-btn:hover { filter: brightness(0.96); }
    .inspect-btn:disabled { opacity: 0.5; cursor: wait; }

    .send-btn {
      width: 30px;
      height: 30px;
      border-radius: 50%;
      background: var(--surface-white);
      border: none;
      color: var(--forest-card);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      flex-shrink: 0;
    }
    .send-btn:hover { filter: brightness(0.96); }
    .send-btn:disabled { opacity: 0.5; cursor: wait; }

    /* Specific Task Execution Card */
    .task-list {
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin-top: 6px;
    }
    .task-item-btn {
      background: transparent;
      border: none;
      color: #FFFFFF;
      padding: 3px 2px;
      font-size: 0.7rem;
      text-align: left;
      display: flex;
      align-items: center;
      gap: 8px;
      cursor: pointer;
      border-radius: 5px;
    }
    .task-item-btn:hover { background: rgba(255, 255, 255, 0.1); }
    .task-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--chip-mint);
      flex-shrink: 0;
    }

    /* Fullscreen Modal */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(15, 17, 26, 0.55);
      z-index: 50;
      display: none;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }
    .modal-card {
      background: var(--canvas-bg);
      border: 1.5px solid var(--forest-card);
      border-radius: 10px;
      width: min(920px, 95vw);
      max-height: 88vh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .modal-body {
      padding: 24px 28px;
      overflow: auto;
      background: #FFFFFF;
      color: #1F2421;
      font-family: 'Inter', system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      font-size: 0.82rem;
      line-height: 1.6;
    }
    .companion-widget {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 35;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  pointer-events: auto;
}
@media (max-width: 960px) {
  .companion-widget {
    right: 16px;
    bottom: 18px;
  }
}
    .companion-gif {
      width: 84px;
      height: 84px;
      object-fit: contain;
      border-radius: 12px;
      background: rgba(255, 255, 255, 0.85);
      border: 1px solid rgba(43, 89, 63, 0.22);
      padding: 4px;
      box-shadow: 0 4px 12px rgba(30, 36, 33, 0.1);
    }

  </style>
</head>
<body>
  <div class="app-shell">
    <aside class="left-sidebar">
      <div>
        <h1 class="brand-title">Brillio AI</h1>
        <div class="brand-sub">DP-SC-001 Showcards &bull; BR-DP-001/002 &bull; Knowledge Base</div>
      </div>

      <div class="sidebar-footer">
        <button id="syncKbBtn" type="button" class="sync-btn" onclick="syncBrain()">Sync Brain (KB)</button>
                <button id="devNavBtn" type="button" class="dev-toggle-btn" onclick="toggleDevPanel()">
      <span>Dev Controls</span>
      <span id="devNavArrow">&#9662;</span>
    </button>
    <div id="devPanel" class="dev-panel">
      <label class="dev-switch-row">
        <span>Thinking</span>
        <input id="devShowThinking" type="checkbox" checked onchange="applyDevVisibility()" />
      </label>
      <label class="dev-switch-row">
        <span>JSON</span>
        <input id="devShowJson" type="checkbox" checked onchange="applyDevVisibility()" />
      </label>
      <label class="dev-switch-row">
        <span>Review</span>
        <input id="devShowReview" type="checkbox" checked onchange="applyDevVisibility()" />
      </label>
    </div>
        <div class="sidebar-links">
          <a href="/knowledge/documents" target="_blank">Docs</a>
          <a href="/docs" target="_blank">Swagger</a>
          <a href="/health" target="_blank">Health</a>
        </div>
      </div>
    </aside>

    <main class="main-pane">
      <section class="stream-area">
        <div id="userPromptRow" class="user-row">
          <span class="user-tag">User 0001</span>
          <div id="userPromptBubble" class="user-bubble"></div>
        </div>

        <div id="conversationHistory" class="chat-history"></div>
      <div id="outputPanel" class="output-panel">
          <div id="thinkingBlock" class="thinking-block">
            <span class="block-label-muted">Brillio AI thinking... <span id="thinkingStatus"></span></span>
            <pre id="thinkingBox" class="thinking-text"></pre>
            <ul id="stepsList" class="steps" style="display:none;"></ul>
          </div>

          <div class="ai-block">
            <div class="ai-head">
              <span class="block-label-dark">Brillio AI</span>
              <span id="skillBadge" class="badge"></span>
            </div>
            <div id="answerBox" class="answer"></div>
            <button type="button" id="copyBtn" class="copy-pill" onclick="copyAnswer()">Copy</button>
          </div>

          <!-- Shown ONLY when a file artifact or file inspection payload exists -->
          <div id="previewCard" class="preview-card">
            <div class="preview-bar">
              <span id="previewFileName">File name</span>
              <div class="preview-actions">
                <a id="downloadLink" href="#" class="icon-action" title="Download File" style="display:none;">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                </a>
                <button type="button" class="icon-action" title="Expand Preview" onclick="openPreviewModal()">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
                </button>
              </div>
            </div>
            <div id="previewStage" class="preview-stage"></div>
          </div>

          <details id="rawJsonDetails" class="json-drawer">
            <summary>
              <span>&#9656; Json</span>
              <span class="json-tools">
                <button type="button" class="pill-btn-sm" onclick="event.preventDefault(); toggleFullJson();">Expand</button>
                <button type="button" class="pill-btn-sm" onclick="event.preventDefault(); copyFullJson();">Copy JSON</button>
              </span>
            </summary>
            <pre id="rawJson"></pre>
          </details>

          <div id="reviewBar" class="review-card">
            <div class="review-row">
              <strong>Review Output:</strong>
              <button type="button" class="approve-btn" onclick="submitTaskReview('approved')">Approve</button>
              <button type="button" class="flag-link" onclick="submitTaskReview('flagged')">Flag Mistake</button>
              <span id="reviewStatus" style="font-size:0.66rem; color:rgba(255,255,255,0.8);"></span>
            </div>
            <input type="text" id="reviewCommentBox" class="review-input" placeholder="Comment Here..." />
          </div>
        </div>
      </section>

      <section class="bottom-dock">
        <div class="green-panel">
          <label for="taskSheet" class="panel-label">Excel Sheet Name (Optional)</label>
          <input type="text" id="taskSheet" class="green-underline-input" placeholder="name..." />

          <label for="workspaceSelect" class="panel-label" style="margin-top:10px; margin-bottom:2px;">
            Workspace File <a href="#" onclick="refreshWorkspace(); return false;">(Refresh)</a>
          </label>
          <select id="workspaceSelect" class="green-select">
          <option value="All" selected>All</option>
            <option value="">-- None --</option>
          </select>
        </div>

        <div class="composer-card">
          <div id="stagedFilesList" class="chips-row"></div>

          <textarea id="taskPrompt" class="prompt-input" rows="1" placeholder="Prompt Here..."></textarea>

          <div class="composer-controls">
            <div class="ctrl-group">
              <input type="file" id="taskFilePicker" multiple style="display:none;" onchange="handleFilesAdded(this.files)" />
              <button type="button" class="add-file-btn" onclick="document.getElementById('taskFilePicker').click()">
                <span>Add File</span>
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/></svg>
              </button>
              <span id="fileCountLabel" class="file-status">No Files Added</span>
              <label class="kb-check">
                <input type="checkbox" id="taskUseKb" />
                <span>KB SOP</span>
              </label>
            </div>

            <div class="ctrl-group">
              <select id="taskDept" class="dept-select" title="Department Filter">
                <option value="" selected>All</option>
                <option value="dp">Data Processing</option>
                <option value="">All / General</option>
                <option value="organizational">Organizational Knowledge</option>
                <option value="research">Research Department</option>
                <option value="field">Field Operations</option>
                <option value="qc">Quality Control (QC)</option>
                <option value="it">Information Technology (IT)</option>
                <option value="admin">Administration</option>
              </select>

              <button type="button" id="inspectBtn" class="inspect-btn" onclick="inspectOnly()">Inspect File</button>

              <button type="button" id="runTaskBtn" class="send-btn" title="Run Task" onclick="executeTask()">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
              </button>
            </div>
          </div>
        </div>

        <div class="green-panel">
          <div class="panel-label" style="margin-bottom:4px;">Specific Task Execution</div>
          <div class="task-list">
            <button type="button" class="task-item-btn" onclick="applyTaskPreset('Run BR-DP-002 topline reconciliation on the attached topline and panel workbooks. Populate CHECK RESULTS and list every discrepancy.')">
              <span class="task-dot"></span>
              <span>BR-DP-002 Topline Check</span>
            </button>
            <button type="button" class="task-item-btn" onclick="applyTaskPreset('Generate showcards following DP-SC-001 on the attached questionnaire and report any exclusions or issues.')">
              <span class="task-dot"></span>
              <span>DP-SC-001 Showcards</span>
            </button>
            <button type="button" class="task-item-btn" onclick="applyTaskPreset('Perform a zero-skip audit and cross-check across the attached document against SOP requirements.')">
              <span class="task-dot"></span>
              <span>Zero-Skip Cross-Check</span>
            </button>
          </div>
        </div>
      </section>
      <div id="companionWidget" class="companion-widget" title="Brillio AI Companion Mascot">
        <img id="companionGif" class="companion-gif" src="/resources/idle.gif" alt="Brillio AI Companion" />
      </div>

    </main>
  </div>

  <!-- Fullscreen File Preview Modal -->
  <div id="previewModal" class="modal-backdrop" onclick="if(event.target===this) closePreviewModal()">
    <div class="modal-card">
      <div class="preview-bar">
        <span id="modalFileName">File Preview</span>
        <button type="button" class="pill-btn-sm" onclick="closePreviewModal()">Close</button>
      </div>
      <div id="modalStage" class="modal-body"></div>
    </div>
  </div>

  <script>
    const stagedFiles = [];
    let lastRawJsonPayload = '';
    let currentPreviewText = '';
    let currentPreviewHtml = '';

    function escapeHtml(str) {
      return String(str ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }

    function formatInlineRichText(raw) {
      let safe = escapeHtml(raw);
      safe = safe.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
      safe = safe.replace(/^([A-Za-z][A-Za-z0-9 _/-]{1,28}:)(\s+)/, '<strong>$1</strong>$2');
      return safe;
    }

    function renderBlocksToHtml(blocks) {
      if (!Array.isArray(blocks) || !blocks.length) return '';
      const out = ['<div class="doc-render">'];
      let listMode = null;
      const closeList = () => {
        if (listMode === 'ul') out.push('</ul>');
        if (listMode === 'ol') out.push('</ol>');
        listMode = null;
      };
      for (const b of blocks) {
        if (b.type === 'ul_item') {
          if (listMode !== 'ul') { closeList(); out.push('<ul>'); listMode = 'ul'; }
          out.push(`<li>${formatInlineRichText(b.text)}</li>`);
        } else if (b.type === 'ol_item') {
          if (listMode !== 'ol') { closeList(); out.push('<ol>'); listMode = 'ol'; }
          out.push(`<li>${formatInlineRichText(b.text)}</li>`);
        } else {
          closeList();
          if (b.type === 'h1') out.push(`<h1>${formatInlineRichText(b.text)}</h1>`);
          else if (b.type === 'h2') out.push(`<h2>${formatInlineRichText(b.text)}</h2>`);
          else if (b.type === 'h3') out.push(`<h3>${formatInlineRichText(b.text)}</h3>`);
          else if (b.type === 'table' && Array.isArray(b.rows) && b.rows.length) {
            out.push('<div class="doc-table-wrap"><table><thead><tr>');
            b.rows[0].forEach(cell => out.push(`<th>${formatInlineRichText(cell)}</th>`));
            out.push('</tr></thead><tbody>');
            b.rows.slice(1).forEach(r => {
              out.push('<tr>');
              r.forEach(cell => out.push(`<td>${formatInlineRichText(cell)}</td>`));
              out.push('</tr>');
            });
            out.push('</tbody></table></div>');
          } else {
            out.push(`<p>${formatInlineRichText(b.text || '')}</p>`);
          }
        }
      }
      closeList();
      out.push('</div>');
      return out.join('');
    }

    function renderPlainOrMarkdownToHtml(text) {
      const lines = String(text || '').split(/\r?\n/);
      const blocks = [];
      let tableBuffer = [];
      const flushTable = () => {
        if (tableBuffer.length) {
          blocks.push({ type: 'table', rows: tableBuffer });
          tableBuffer = [];
        }
      };
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line) { flushTable(); continue; }
        if (line.includes(' | ')) {
          const cells = line.split('|').map(c => c.trim()).filter((_, idx, arr) => !(idx === 0 && _ === '') && !(idx === arr.length - 1 && _ === ''));
          if (cells.every(c => /^:?-{2,}:?$/.test(c))) continue;
          tableBuffer.push(cells);
          continue;
        }
        flushTable();
        if (line.startsWith('=== ') && line.endsWith(' ===')) {
          blocks.push({ type: 'h2', text: line.slice(4, -4) });
        } else if (line.startsWith('### ')) {
          blocks.push({ type: 'h3', text: line.slice(4) });
        } else if (line.startsWith('## ')) {
          blocks.push({ type: 'h2', text: line.slice(3) });
        } else if (line.startsWith('# ')) {
          blocks.push({ type: 'h1', text: line.slice(2) });
        } else if (/^[-*]\s+/.test(line)) {
          blocks.push({ type: 'ul_item', text: line.replace(/^[-*]\s+/, '') });
        } else if (/^\d+\.\s+/.test(line)) {
          blocks.push({ type: 'ol_item', text: line.replace(/^\d+\.\s+/, '') });
        } else if (line === line.toUpperCase() && line.length >= 4 && line.length <= 60 && /[A-Z]/.test(line)) {
          blocks.push({ type: 'h3', text: line });
        } else {
          blocks.push({ type: 'p', text: line });
        }
      }
      flushTable();
      return renderBlocksToHtml(blocks);
    }

    function autoResizePrompt(el) {
      if (!el) return;
      el.style.height = 'auto';
      const maxH = 200;
      const nextH = Math.min(el.scrollHeight, maxH);
      el.style.height = `${Math.max(nextH, 28)}px`;
      el.style.overflowY = el.scrollHeight > maxH ? 'auto' : 'hidden';
    }

    function applyTaskPreset(promptText) {
      const promptEl = document.getElementById('taskPrompt');
      if (!promptEl) return;
      promptEl.value = promptText;
      autoResizePrompt(promptEl);
      promptEl.focus();
    }

    function getFileIconSvg(fileName) {
      const ext = (fileName || '').split('.').pop().toLowerCase();
      if (['xlsx', 'xlsm', 'xls', 'csv'].includes(ext)) {
        return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/><line x1="12" y1="11" x2="12" y2="19"/></svg>';
      }
      if (['docx', 'doc', 'pdf', 'txt', 'md'].includes(ext)) {
        return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>';
      }
      return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/></svg>';
    }

    const activeChipUrls = [];

    function isImageFile(file) {
      if (!file) return false;
      if (file.type && file.type.startsWith('image/')) return true;
      const ext = (file.name || '').split('.').pop().toLowerCase();
      return ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg'].includes(ext);
    }

    function clearChipUrls() {
      while (activeChipUrls.length) {
        const url = activeChipUrls.pop();
        URL.revokeObjectURL(url);
      }
    }

    function renderStagedFiles() {
      clearChipUrls();
      const list = document.getElementById('stagedFilesList');
      const countLbl = document.getElementById('fileCountLabel');
      list.innerHTML = '';
      if (!stagedFiles.length) {
        list.style.display = 'none';
        countLbl.textContent = 'No Files Added';
        return;
      }
      list.style.display = 'flex';
      countLbl.textContent = `${stagedFiles.length} File(s) Added`;
      stagedFiles.forEach((f, idx) => {
        const isImg = isImageFile(f);
        const chip = document.createElement('div');
        chip.className = isImg ? 'file-chip is-image' : 'file-chip';
        let mediaHtml = getFileIconSvg(f.name);
        if (isImg) {
          const objUrl = URL.createObjectURL(f);
          activeChipUrls.push(objUrl);
          mediaHtml = `<img src="${objUrl}" alt="${f.name}" class="file-chip-thumb" />`;
        }
        chip.innerHTML = `<button type="button" class="chip-remove" onclick="removeStagedFile(${idx})">&#8855;</button><div class="file-chip-icon">${mediaHtml}</div><span class="file-chip-name" title="${f.name}">${f.name}</span>`;
        list.appendChild(chip);
      });
    }

    function handleFilesAdded(fileList) {
      for (const f of fileList) stagedFiles.push(f);
      document.getElementById('taskFilePicker').value = '';
      renderStagedFiles();
    }

    function removeStagedFile(idx) {
      stagedFiles.splice(idx, 1);
      renderStagedFiles();
    }

    async function parseApiResponse(res) {
      const rawText = await res.text();
      try {
        return { parsed: JSON.parse(rawText), rawText };
      } catch (e) {
        return { parsed: {}, rawText };
      }
    }

    async function syncBrain() {
      const btn = document.getElementById('syncKbBtn');
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Syncing KB...';
      try {
        const res = await fetch('/knowledge/sync', { method: 'POST' });
        const { parsed, rawText } = await parseApiResponse(res);
        if (!res.ok) throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
        btn.textContent = 'KB Synced';
        setTimeout(() => { btn.textContent = orig; }, 2200);
      } catch (err) {
        alert('Sync failed: ' + err.message);
        btn.textContent = orig;
      } finally {
        if (answerBox.textContent === 'Generating response...') {
          answerBox.textContent = '(Stream ended without a text response ? check Json below or server logs.)';
        }
        const activeBadge = document.getElementById('skillBadge');
        const activeSkill = activeBadge && activeBadge.textContent
          ? activeBadge.textContent.replace(/^Skill:\s*/i, '').trim()
          : '';
        finalizeCurrentTurnInHistory(answerBox.textContent, activeSkill);
        btn.disabled = false;
      }
    }

    async function refreshWorkspace() {
      const sel = document.getElementById('workspaceSelect');
      try {
        const res = await fetch('/tasks/workspace/files');
        const { parsed } = await parseApiResponse(res);
        const files = Array.isArray(parsed) ? parsed : (parsed.files || []);
        sel.innerHTML = '<option value="">-- None selected --</option>';
        files.forEach(name => {
          const opt = document.createElement('option');
          opt.value = name;
          opt.textContent = name;
          sel.appendChild(opt);
        });
      } catch (e) {
        console.warn('Workspace refresh failed:', e);
      }
    }

    function copyAnswer() {
      const txt = document.getElementById('answerBox').textContent || lastRawJsonPayload || '';
      if (navigator.clipboard && txt) {
        navigator.clipboard.writeText(txt).then(() => {
          const btn = document.getElementById('copyBtn');
          btn.textContent = 'Copied';
          setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
        }).catch(() => {});
      }
    }

    function toggleFullJson() {
      document.getElementById('rawJson').classList.toggle('expanded-full');
    }

    function copyFullJson() {
      if (navigator.clipboard && lastRawJsonPayload) {
        navigator.clipboard.writeText(lastRawJsonPayload).catch(() => {});
      }
    }

    function openPreviewModal() {
      document.getElementById('modalFileName').textContent = document.getElementById('previewFileName').textContent;
      const modalStage = document.getElementById('modalStage');
      if (currentPreviewHtml) {
        modalStage.innerHTML = currentPreviewHtml;
      } else {
        modalStage.textContent = currentPreviewText || '';
      }
      document.getElementById('previewModal').style.display = 'flex';
    }

    function closePreviewModal() {
      document.getElementById('previewModal').style.display = 'none';
    }

    async function submitTaskReview(verdict) {
      const statusEl = document.getElementById('reviewStatus');
      const commentEl = document.getElementById('reviewCommentBox');
      const answerEl = document.getElementById('answerBox');
      const comment = commentEl ? commentEl.value.trim() : '';
      const excerpt = (answerEl ? answerEl.textContent : '').trim().slice(0, 2000);
      if (statusEl) statusEl.textContent = 'Saving review...';
      try {
        const resp = await fetch('/tasks/review', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ verdict, comment, output_excerpt: excerpt }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || ('HTTP ' + resp.status));
        const label = verdict === 'approved' ? 'Approved' : 'Flagged as mistake';
        if (statusEl) statusEl.textContent = `${label} (Review #${data.review.id})`;
      } catch (err) {
        if (statusEl) statusEl.textContent = 'Review failed: ' + err.message;
      }
    }

    function formatInspectedFilesPreview(files) {
      if (!Array.isArray(files) || !files.length) return '(No file preview available)';
      return files.map((f, i) => {
        const name = f.file_name || f.filename || `File ${i + 1}`;
        const lines = [`=== ${name} ===`];
        if (f.sheet_name) lines.push(`Sheet: ${f.sheet_name}`);
        if (Array.isArray(f.sheets) && f.sheets.length) {
          lines.push(`Sheets: ${f.sheets.join(', ')}`);
        }
        if (Array.isArray(f.columns) && f.columns.length) {
          lines.push(`Columns: ${f.columns.join(' | ')}`);
        }
        if (typeof f.row_count === 'number') {
          lines.push(`Rows: ${f.row_count}`);
        }
        if (typeof f.preview_text === 'string' && f.preview_text.trim()) {
          lines.push(f.preview_text.trim());
        } else if (typeof f.text_preview === 'string' && f.text_preview.trim()) {
          lines.push(f.text_preview.trim());
        } else if (typeof f.content === 'string' && f.content.trim()) {
          lines.push(f.content.trim());
        } else if (Array.isArray(f.sample_rows) && f.sample_rows.length) {
          lines.push('--- Sample Rows ---');
          f.sample_rows.slice(0, 30).forEach(r => {
            lines.push(Array.isArray(r) ? r.join(' | ') : String(r));
          });
        } else if (Array.isArray(f.rows) && f.rows.length) {
          lines.push('--- Rows ---');
          f.rows.slice(0, 30).forEach(r => {
            lines.push(Array.isArray(r) ? r.join(' | ') : String(r));
          });
        } else {
          const metaEntries = Object.entries(f).filter(([k, v]) =>
            !['file_name', 'filename', 'raw', 'schema'].includes(k) &&
            v !== null && v !== undefined && typeof v !== 'object'
          );
          if (metaEntries.length) {
            metaEntries.forEach(([k, v]) => lines.push(`${k}: ${v}`));
          } else {
            lines.push('(Structured file inspected ? expand Json below for full metadata)');
          }
        }
        return lines.join('\n');
      }).join('\n\n');
    }

    async function updateFilePreview(data, finalText) {
      const previewCard = document.getElementById('previewCard');
      const previewName = document.getElementById('previewFileName');
      const previewStage = document.getElementById('previewStage');
      const dlLink = document.getElementById('downloadLink');

      const hasArtifact = Boolean(data && (data.artifact_file || data.download_url));
      const hasInspectedFiles = Boolean(data && Array.isArray(data.files) && data.files.length > 0);

      if (!hasArtifact && !hasInspectedFiles) {
        previewCard.style.display = 'none';
        previewStage.innerHTML = '';
        previewStage.classList.remove('is-placeholder');
        currentPreviewText = '';
        currentPreviewHtml = '';
        dlLink.style.display = 'none';
        return;
      }

      previewCard.style.display = 'block';
      if (hasArtifact) {
        const fileName = data.artifact_file || (data.download_url ? decodeURIComponent(data.download_url.split('/').pop() || '') : 'Generated File');
        previewName.textContent = fileName || 'Generated File';
        if (data.download_url) {
          dlLink.href = data.download_url;
          dlLink.style.display = 'inline-flex';
        } else if (fileName && fileName !== 'Generated File') {
          dlLink.href = `/tasks/download/${encodeURIComponent(fileName)}`;
          dlLink.style.display = 'inline-flex';
        } else {
          dlLink.style.display = 'none';
        }

        previewStage.textContent = 'File Preview';
        previewStage.classList.add('is-placeholder');
        currentPreviewText = finalText || JSON.stringify(data, null, 2);
        currentPreviewHtml = '';

        if (fileName && fileName !== 'Generated File') {
          try {
            const resp = await fetch(`/tasks/preview/${encodeURIComponent(fileName)}`);
            const payload = await resp.json();
            if (!resp.ok) throw new Error(payload.detail || `HTTP ${resp.status}`);
            previewStage.classList.remove('is-placeholder');
            currentPreviewText = payload.preview || '(No preview content)';
            currentPreviewHtml = (Array.isArray(payload.blocks) && payload.blocks.length)
              ? renderBlocksToHtml(payload.blocks)
              : renderPlainOrMarkdownToHtml(currentPreviewText);
            previewStage.innerHTML = currentPreviewHtml;
            return;
          } catch (err) {
            previewStage.classList.remove('is-placeholder');
            currentPreviewText = `Preview unavailable: ${err.message}`;
            currentPreviewHtml = '';
            previewStage.textContent = currentPreviewText;
            return;
          }
        }
      } else {
        previewName.textContent = data.files.map(f => f.file_name || f.filename || 'File').join(', ');
        previewStage.classList.remove('is-placeholder');
        currentPreviewText = formatInspectedFilesPreview(data.files);
        currentPreviewHtml = renderPlainOrMarkdownToHtml(currentPreviewText);
        previewStage.innerHTML = currentPreviewHtml;
        dlLink.style.display = 'none';
      }
    }


    function formatRichText(raw) {
      if (!raw) return '';
      let s = String(raw).replace(/\r\n/g, '\n');
      s = s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
      s = s.replace(/^###\s+(.+)$/gm, '<strong>$1</strong>');
      s = s.replace(/^##\s+(.+)$/gm, '<strong>$1</strong>');
      s = s.replace(/^#\s+(.+)$/gm, '<strong>$1</strong>');
      s = s.replace(/\*\*([\s\S]+?)\*\*/g, '<strong>$1</strong>');
      s = s.replace(/(^|[^*])\*([^\*\n]+?)\*(?!\*)/g, '$1<em>$2</em>');
      s = s.replace(/`([^`\n]+?)`/g, '<code>$1</code>');
      s = s.replace(/^([ \t]*)[*-]\s+(.+)$/gm, '$1&bull; $2');
      return s;
    }

    async function renderResult(title, answerText, data) {
      setWelcomeMode(false);
      const panel = document.getElementById('outputPanel');
      const thinkingBlock = document.getElementById('thinkingBlock');
      const jsonDetails = document.getElementById('rawJsonDetails');
      const reviewBar = document.getElementById('reviewBar');
      const copyBtn = document.getElementById('copyBtn');
      if (thinkingBlock) thinkingBlock.style.display = 'none';
      if (jsonDetails) jsonDetails.style.display = 'none';
      if (copyBtn) copyBtn.style.display = 'inline-block';
      panel.style.display = 'flex';
      const finalText = (answerText && String(answerText).trim())
        ? answerText
        : (data && typeof data.answer === 'string' && data.answer.trim() ? data.answer : '');
      document.getElementById('answerBox').innerHTML = formatRichText(finalText || '(No text summary returned ? check Json below.)');
      try { lastRawJsonPayload = JSON.stringify(data, null, 2); } catch (e) { lastRawJsonPayload = String(data); }
      document.getElementById('rawJson').textContent = lastRawJsonPayload;

      const badge = document.getElementById('skillBadge');
      if (data && data.skill_used) {
        badge.textContent = `Skill: ${data.skill_used}`;
        badge.style.display = 'inline-block';
      } else {
        badge.style.display = 'none';
      }

      const stepsList = document.getElementById('stepsList');
      stepsList.innerHTML = '';
      if (data && Array.isArray(data.executed_steps) && data.executed_steps.length) {
        stepsList.style.display = 'block';
        data.executed_steps.forEach(s => {
          const li = document.createElement('li');
          li.textContent = s;
          stepsList.appendChild(li);
        });
      } else {
        stepsList.style.display = 'none';
      }

      await updateFilePreview(data, finalText);
      panel.scrollIntoView({ behavior: 'smooth', block: 'end' });
      if (typeof archiveActiveTurnIfAny === 'function') { /* ready for next turn */ }
      if (typeof applyDevVisibility === 'function') applyDevVisibility();
    }


    function appendUserTurnToHistory(promptText, attachedFiles = []) {
      const histEl = document.getElementById('conversationHistory');
      const userRowEl = document.getElementById('userPromptRow');
      if (userRowEl) userRowEl.style.display = 'none';
      if (!histEl || (!promptText && !attachedFiles.length)) return null;

      const turnEl = document.createElement('div');
      turnEl.className = 'history-turn';

      const uRow = document.createElement('div');
      uRow.className = 'user-row';
      uRow.style.display = 'flex';

      const uTag = document.createElement('span');
      uTag.className = 'user-tag';
      uTag.textContent = 'User 0001';
      uRow.appendChild(uTag);

      if (Array.isArray(attachedFiles) && attachedFiles.length) {
        const attWrap = document.createElement('div');
        attWrap.className = 'user-attachments';
        attachedFiles.forEach(item => {
          const pill = document.createElement('div');
          pill.className = 'sent-file-pill';
          pill.title = item.name;
          pill.innerHTML = `${getFileIconSvg(item.name)}<span>${escapeHtml(item.name)}</span>`;
          attWrap.appendChild(pill);
        });
        uRow.appendChild(attWrap);
      }

      const uBubble = document.createElement('div');
      uBubble.className = 'user-bubble';
      uBubble.textContent = promptText;
      uRow.appendChild(uBubble);

      turnEl.appendChild(uRow);

      const aiSlot = document.createElement('div');
      aiSlot.className = 'ai-block history-ai-pending';
      turnEl.appendChild(aiSlot);

      histEl.appendChild(turnEl);
      window.__currentHistoryAiSlot = aiSlot;
      return aiSlot;
    }

    function finalizeCurrentTurnInHistory(replyText, skillUsed) {
      const aiSlot = window.__currentHistoryAiSlot;
      if (!aiSlot) return;
      const cleanText = String(replyText || '').trim();
      if (!cleanText || cleanText === 'Generating response...') return;

      aiSlot.classList.remove('history-ai-pending');
      aiSlot.innerHTML = '';

      const head = document.createElement('div');
      head.className = 'ai-head';

      const title = document.createElement('span');
      title.className = 'block-label-dark';
      title.textContent = 'Brillio AI';
      head.appendChild(title);

      if (skillUsed) {
        const badge = document.createElement('span');
        badge.className = 'badge';
        badge.style.display = 'inline-block';
        badge.textContent = `Skill: ${skillUsed}`;
        head.appendChild(badge);
      }

      const body = document.createElement('div');
      body.className = 'history-ai-answer';
      body.innerHTML = formatRichText(cleanText);

      aiSlot.appendChild(head);
      aiSlot.appendChild(body);
    }

    function archiveActiveTurnIfAny() {
      const answerEl = document.getElementById('answerBox');
      const badgeEl = document.getElementById('skillBadge');
      const skillText = badgeEl && badgeEl.textContent
        ? badgeEl.textContent.replace(/^Skill:\s*/i, '').trim()
        : '';
      if (window.__currentHistoryAiSlot && answerEl) {
        finalizeCurrentTurnInHistory(answerEl.textContent, skillText);
      }
    }

    window.__activeTaskController = null;
    const SEND_ICON_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>';
    const STOP_ICON_SVG = '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="14" height="14" rx="2.5"></rect></svg>';

    function setSendButtonStopping(isGenerating) {
      const btn = document.getElementById('runTaskBtn');
      if (!btn) return;
      if (!btn.dataset.defaultHtml) {
        btn.dataset.defaultHtml = btn.innerHTML;
      }
      if (isGenerating) {
        btn.disabled = false;
        btn.classList.add('is-stopping');
        btn.title = 'Stop response';
        btn.setAttribute('aria-label', 'Stop response');
        btn.innerHTML = STOP_ICON_SVG;
      } else {
        btn.disabled = false;
        btn.classList.remove('is-stopping');
        btn.title = 'Send prompt';
        btn.setAttribute('aria-label', 'Send prompt');
        btn.innerHTML = btn.dataset.defaultHtml || SEND_ICON_SVG;
      }
    }

    function stopCurrentTask() {
      if (window.__activeTaskController) {
        window.__activeTaskController.abort();
        window.__activeTaskController = null;
      }
    }
    async function executeTask() {
      const runBtnEl = document.getElementById('runTaskBtn');
      if (window.__activeTaskController && runBtnEl && !runBtnEl.classList.contains('is-stopping')) {
        window.__activeTaskController = null;
      }
      if (window.__activeTaskController) {
        stopCurrentTask();
        return;
      }

      const promptEl = document.getElementById('taskPrompt');
      const reqText = promptEl.value.trim();
      if (!reqText) { alert('Please enter a prompt.'); return; }

      promptEl.value = '';
      autoResizePrompt(promptEl);

      if (typeof archiveActiveTurnIfAny === 'function') {
        archiveActiveTurnIfAny();
      }
      window.__currentHistoryAiSlot = null;

      const wsSelectEl = document.getElementById('workspaceSelect');
      const wsVal = wsSelectEl ? wsSelectEl.value : '';
      const sentAttachments = [
        ...stagedFiles.map(f => ({ name: f.name })),
        ...(wsVal ? [{ name: wsVal }] : []),
      ];

      appendUserTurnToHistory(reqText, sentAttachments);

      const formData = new FormData();
      formData.append('request', reqText);
      stagedFiles.forEach(file => formData.append('files', file));
      if (wsVal) formData.append('workspace_file', wsVal);

      // Clear attached files from the composer box once sent
      stagedFiles.length = 0;
      renderStagedFiles();
      if (wsSelectEl) wsSelectEl.value = '';
      const sheetVal = document.getElementById('taskSheet').value.trim();
      if (sheetVal) formData.append('sheet_name', sheetVal);
      const deptVal = document.getElementById('taskDept').value;
      if (deptVal) formData.append('department_code', deptVal);
      formData.append('use_knowledge_base', document.getElementById('taskUseKb').checked);

      const panel = document.getElementById('outputPanel');
      const thinkingBox = document.getElementById('thinkingBox');
      const thinkingStatus = document.getElementById('thinkingStatus');
      const answerBox = document.getElementById('answerBox');

      setWelcomeMode(false);
      const welcomeCard = document.getElementById('welcomeCard');
      if (welcomeCard) welcomeCard.style.display = 'none';
      panel.style.display = 'flex';

      const thinkingBlock = document.getElementById('thinkingBlock');
      const jsonDetails = document.getElementById('rawJsonDetails');
      const reviewBar = document.getElementById('reviewBar');
      const copyBtn = document.getElementById('copyBtn');
      if (copyBtn) copyBtn.style.display = 'none';
      if (typeof applyDevVisibility === 'function') applyDevVisibility();

      document.getElementById('previewCard').style.display = 'none';
      thinkingBox.innerHTML = '';
      thinkingBox.textContent = '[Request] Sending prompt to Brillio AI...\n';
      thinkingStatus.textContent = '(Running...)';
      setCompanionState('thinking');
      answerBox.textContent = 'Generating response...';
      document.getElementById('skillBadge').style.display = 'none';
      document.getElementById('stepsList').style.display = 'none';
      document.getElementById('rawJson').textContent = '';

      const controller = new AbortController();
      window.__activeTaskController = controller;
      setSendButtonStopping(true);

      try {
        const res = await fetch('/tasks/execute/stream', {
          method: 'POST',
          body: formData,
          signal: controller.signal,
        });
        if (!res.ok || !res.body) {
          const { parsed, rawText } = await parseApiResponse(res);
          throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let streamedAnswer = '';
        let completedPayload = null;

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const events = buffer.split('\n\n');
          buffer = events.pop() || '';

          for (const rawEvent of events) {
            let evType = 'message';
            let evData = '';
            for (const line of rawEvent.split('\n')) {
              if (line.startsWith('event:')) evType = line.slice(6).trim();
              else if (line.startsWith('data:')) evData += line.slice(5).trim();
            }
            if (!evData) continue;

            let payload = {};
            try {
              payload = JSON.parse(evData);
            } catch (_) {
              payload = { text: evData };
            }
            if (payload && typeof payload === 'object' && payload.event && evType === 'message') {
              evType = String(payload.event);
            }

            const chunk =
              (typeof payload.text === 'string' && payload.text) ||
              (typeof payload.delta === 'string' && payload.delta) ||
              (typeof payload.token === 'string' && payload.token) ||
              (typeof payload.content === 'string' && payload.content) ||
              (typeof payload.data === 'string' && payload.data) ||
              '';

            if (evType === 'thinking' || evType === 'status' || evType === 'step') {
              if (chunk) {
                thinkingBox.textContent += chunk.endsWith('\n') ? chunk : `${chunk}\n`;
                thinkingBox.scrollTop = thinkingBox.scrollHeight;
              }
            } else if (evType === 'answer' || evType === 'chunk' || evType === 'token') {
              setCompanionState('generating');
              if (answerBox.textContent === 'Generating response...') {
                answerBox.textContent = '';
              }
              streamedAnswer += chunk;
              answerBox.innerHTML = formatRichText(streamedAnswer);
            } else if (evType === 'done' || evType === 'complete' || evType === 'final') {
              completedPayload = payload;
              const latencyLabel = typeof payload.latency_ms === 'number'
                ? `(Completed in ${(payload.latency_ms / 1000).toFixed(1)}s)`
                : '(Completed)';
              thinkingStatus.textContent = latencyLabel;
              const candidateAnswer =
                (typeof payload.answer === 'string' && payload.answer.trim()) ||
                (typeof payload.response === 'string' && payload.response.trim()) ||
                (typeof payload.message === 'string' && payload.message.trim()) ||
                (typeof payload.output === 'string' && payload.output.trim()) ||
                '';
              const mergedAnswer = candidateAnswer || streamedAnswer || (answerBox.textContent === 'Generating response...' ? '' : answerBox.textContent);
              await renderResult('Task Completed', mergedAnswer, payload);
            } else if (evType === 'error') {
              throw new Error(payload.detail || payload.error || payload.message || 'Stream error');
            } else if (chunk) {
              if (answerBox.textContent === 'Generating response...') {
                answerBox.textContent = '';
              }
              streamedAnswer += chunk;
              answerBox.innerHTML = formatRichText(streamedAnswer);
            }
          }
        }

        if (!completedPayload && (streamedAnswer.trim() || (answerBox.textContent && answerBox.textContent !== 'Generating response...'))) {
          await renderResult('Task Completed', streamedAnswer || answerBox.textContent, { answer: streamedAnswer || answerBox.textContent });
        }
      } catch (err) {
        if (err && err.name === 'AbortError') {
          thinkingStatus.textContent = '(Stopped)';
          thinkingBox.textContent += '\n[Stopped by user]';
          if (answerBox.textContent === 'Generating response...' || !answerBox.textContent.trim()) {
            answerBox.textContent = 'Response stopped.';
          }
        } else {
          thinkingStatus.textContent = '(Error)';
          setCompanionState('error');
          answerBox.textContent = `Error: ${err.message || err}`;
        }
      } finally {
        window.__activeTaskController = null;
        setSendButtonStopping(false);
        if (typeof companionAutoState !== 'undefined' && companionAutoState !== 'error') {
          setCompanionState('idle');
        }
        if (answerBox.textContent === 'Generating response...') {
          answerBox.textContent = '(Stream ended without a text response ? check Json below or server logs.)';
        }
      }
    }

    async function inspectOnly() {
      const wsVal = document.getElementById('workspaceSelect').value;
      const sheetVal = document.getElementById('taskSheet').value.trim();
      if (!stagedFiles.length && !wsVal) {
        alert('Add one or more files or select one from storage\\workspace\\ first.');
        return;
      }

      const btn = document.getElementById('inspectBtn');
      btn.disabled = true;
      try {
        const results = [];
        for (const f of stagedFiles) {
          const fd = new FormData();
          fd.append('file', f);
          if (sheetVal) fd.append('sheet_name', sheetVal);
          const res = await fetch('/files/inspect', { method: 'POST', body: fd });
          const { parsed, rawText } = await parseApiResponse(res);
          if (!res.ok) throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
          results.push(parsed);
        }
        if (wsVal) {
          const fd = new FormData();
          fd.append('workspace_file', wsVal);
          if (sheetVal) fd.append('sheet_name', sheetVal);
          const res = await fetch('/tasks/workspace/inspect', { method: 'POST', body: fd });
          const { parsed, rawText } = await parseApiResponse(res);
          if (!res.ok) throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
          results.push(parsed);
        }
        await renderResult(
          `Inspected ${results.length} File(s)`,
          `Deterministic inspection completed for ${results.map(r => r.file_name).join(', ')}. Expand Json below to view full schemas.`,
          { count: results.length, files: results }
        );
      } catch (err) {
        await renderResult('Error', err.message, { error: err.message });
      } finally {
        btn.disabled = false;
      }
    }

    function setWelcomeMode(enabled) {
      const streamArea = document.querySelector('.stream-area');
      if (!streamArea) return;
      streamArea.classList.toggle('is-welcome', Boolean(enabled));
    }

    function showInitialWelcome() {
      const panel = document.getElementById('outputPanel');
      const thinkingBlock = document.getElementById('thinkingBlock');
      const jsonDetails = document.getElementById('rawJsonDetails');
      const reviewBar = document.getElementById('reviewBar');
      const copyBtn = document.getElementById('copyBtn');
      const answerBox = document.getElementById('answerBox');
      if (!panel || !answerBox) return;

      setWelcomeMode(true);
      panel.style.display = 'flex';
      if (thinkingBlock) thinkingBlock.style.display = 'none';
      if (jsonDetails) jsonDetails.style.display = 'none';
      if (reviewBar) reviewBar.style.display = 'none';
      if (copyBtn) copyBtn.style.display = 'none';
      answerBox.textContent = "Welcome! What file or task would you like to work on first?";
      if (typeof setCompanionState === 'function') setCompanionState('idle');
    }

    
function toggleDevPanel() {
  const panel = document.getElementById('devPanel');
  const arrow = document.getElementById('devNavArrow');
  if (!panel) return;
  const open = panel.classList.toggle('is-open');
  if (arrow) arrow.innerHTML = open ? '&#9652;' : '&#9662;';
}

    function applyDevVisibility() {
      const streamArea = document.querySelector('.stream-area');
      const isWelcome = Boolean(streamArea && streamArea.classList.contains('is-welcome'));
      const showThinking = !isWelcome && Boolean(document.getElementById('devShowThinking')?.checked);
      const showJson = !isWelcome && Boolean(document.getElementById('devShowJson')?.checked);
      const showReview = !isWelcome && Boolean(document.getElementById('devShowReview')?.checked);

      const thinkingEl = document.getElementById('thinkingBlock');
      const jsonEl = document.getElementById('rawJsonDetails');
      const reviewEl = document.getElementById('reviewBar');

      if (thinkingEl) thinkingEl.style.display = showThinking ? 'flex' : 'none';
      if (jsonEl) jsonEl.style.display = showJson ? 'block' : 'none';
      if (reviewEl) reviewEl.style.display = showReview ? 'flex' : 'none';
    }

    document.addEventListener('DOMContentLoaded', () => {
      const promptEl = document.getElementById('taskPrompt');
      if (promptEl) {
        autoResizePrompt(promptEl);
        promptEl.addEventListener('input', () => {
          autoResizePrompt(promptEl);
          if (companionAutoState !== 'thinking' && companionAutoState !== 'generating') {
            setCompanionState('usertyping');
            clearTimeout(typingResetTimer);
            typingResetTimer = setTimeout(() => {
              if (companionAutoState === 'usertyping') setCompanionState('idle');
            }, 900);
          }
        });
        promptEl.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
            e.preventDefault();
            const runBtn = document.getElementById('runTaskBtn');
            if (!runBtn || !runBtn.disabled) {
              executeTask();
            }
          }
        });
      }
      showInitialWelcome();
      if (typeof enforceDefaultAllTeam === 'function') enforceDefaultAllTeam();
      refreshWorkspace();
    });

    let companionMode = 'auto';
    let companionAutoState = 'idle';
    let typingResetTimer = null;

    const COMPANION_STATE_GIFS = {
      idle: 'idle.gif',
      usertyping: 'usertyping.gif',
      thinking: 'thinking.gif',
      generating: 'generating.gif',
      error: 'error.gif',
    };

    function refreshCompanionGif() {
      const img = document.getElementById('companionGif');
      if (!img) return;
      const targetFile = (companionMode && companionMode !== 'auto')
        ? companionMode
        : (COMPANION_STATE_GIFS[companionAutoState] || 'idle.gif');
      const nextSrc = `/resources/${targetFile}`;
      if (!img.getAttribute('src') || !img.getAttribute('src').endsWith(targetFile)) {
        img.setAttribute('src', nextSrc);
      }
    }

    function setCompanionChoice(val) {
      companionMode = 'auto';
      refreshCompanionGif();
    }

    function setCompanionState(stateName) {
      if (COMPANION_STATE_GIFS[stateName]) {
        companionAutoState = stateName;
        refreshCompanionGif();
      }
    }


    function enforceDefaultAllTeam() {
      const teamSel = document.getElementById('taskDept');
      if (!teamSel) return;
      let allOpt = Array.from(teamSel.options || []).find((o) =>
        /^all$/i.test((o.textContent || '').trim()) || o.value === ''
      );
      if (!allOpt) {
        allOpt = document.createElement('option');
        allOpt.value = '';
        allOpt.textContent = 'All';
        teamSel.insertBefore(allOpt, teamSel.firstChild);
      }
      teamSel.selectedIndex = Array.from(teamSel.options).indexOf(allOpt);
      teamSel.value = allOpt.value;
    }
    document.addEventListener('DOMContentLoaded', enforceDefaultAllTeam);

  </script>
</body>
</html>"""