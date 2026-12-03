import asyncio
from pathlib import Path

db_path = Path("app/database.py")

content = '''from collections.abc import AsyncGenerator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import settings

engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    title TEXT NOT NULL,
                    file_name TEXT NOT NULL UNIQUE,
                    file_hash TEXT NOT NULL,
                    department_code TEXT NOT NULL DEFAULT 'general',
                    category TEXT NOT NULL DEFAULT 'general',
                    subcategory TEXT,
                    project_code TEXT,
                    doc_version TEXT NOT NULL DEFAULT '1.0',
                    is_approved BOOLEAN NOT NULL DEFAULT TRUE,
                    uploaded_by TEXT NOT NULL DEFAULT 'system',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding vector(768) NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id BIGSERIAL PRIMARY KEY,
                    employee_username TEXT NOT NULL,
                    assistant_module TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    input_summary TEXT NOT NULL,
                    referenced_doc_ids UUID[] NOT NULL DEFAULT '{}',
                    output_summary TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'success',
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS audit_reviews (
                    id BIGSERIAL PRIMARY KEY,
                    audit_log_id BIGINT REFERENCES audit_logs(id) ON DELETE SET NULL,
                    verdict TEXT NOT NULL CHECK (verdict IN ('approved', 'flagged')),
                    comment TEXT NOT NULL DEFAULT '',
                    output_excerpt TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
'''

db_path.write_text(content, encoding="utf-8")
print("Wrote clean app/database.py")


async def run_init() -> None:
    from app.core.database import init_db
    await init_db()
    print("init_db() completed successfully.")


asyncio.run(run_init())
