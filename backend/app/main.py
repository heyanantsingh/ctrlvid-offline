import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import text

from app.api.errors import handle_ai_error, handle_youtube_error
from app.api.v1 import (
    ask,
    auth,
    channel_library,
    collections,
    search,
    setup,
    transcripts,
    video_library,
)
from app.core.config import settings
from app.core.database import AsyncSessionLocal, close_db, engine
from app.services.ai_client import AIError
from app.services.youtube_api import YouTubeAPIError
from app.workers.channel_worker import run_worker
from app.workers.details_worker import run_details_worker
from app.workers.embedding_worker import run_embedding_worker
from app.workers.transcript_worker import run_transcript_worker


@asynccontextmanager
async def lifespan(app: FastAPI):
    workers = [
        asyncio.create_task(run_worker(AsyncSessionLocal)),
        asyncio.create_task(run_embedding_worker(AsyncSessionLocal)),
        asyncio.create_task(run_transcript_worker(AsyncSessionLocal)),
        asyncio.create_task(run_details_worker(AsyncSessionLocal)),
    ]
    yield
    for worker in workers:
        worker.cancel()
    await asyncio.gather(*workers, return_exceptions=True)
    await close_db()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_exception_handler(YouTubeAPIError, handle_youtube_error)
app.add_exception_handler(AIError, handle_ai_error)
app.include_router(setup.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(video_library.router, prefix="/api/v1")
app.include_router(channel_library.router, prefix="/api/v1")
app.include_router(collections.router, prefix="/api/v1")
app.include_router(search.router, prefix="/api/v1")
app.include_router(ask.router, prefix="/api/v1")
app.include_router(transcripts.router, prefix="/api/v1")
app.include_router(transcripts.library_router, prefix="/api/v1")


@app.get("/health")
async def health():
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
        }
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "unhealthy",
                "database": "disconnected",
            },
        )
