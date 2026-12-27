import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.config import settings
from app.directory import HospitalDirectory
from app.routes import router
from app.service import BulkService

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(
        base_url=settings.directory_url,
        timeout=httpx.Timeout(settings.directory_timeout, connect=10),
    ) as client:
        directory = HospitalDirectory(client, settings.max_concurrent_requests)
        app.state.service = BulkService(
            directory,
            max_attempts=settings.max_attempts,
            retry_delay=settings.retry_delay,
            max_stored_batches=settings.max_stored_batches,
        )
        yield
        await app.state.service.finish_running()


app = FastAPI(title="Hospital Bulk Processing API", lifespan=lifespan)
app.include_router(router)


@app.get("/health")
async def health():
    return {"status": "ok"}
