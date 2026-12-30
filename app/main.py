"""Application entry point: wires together the REST API, the voice webhook and the dashboard."""

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api import calls, patients
from app.api.deps import SessionDep
from app.api.errors import add_error_handlers
from app.config import get_settings
from app.db import init_db
from app.voice import webhook

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stdout,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Patient Registration API", version="1.0.0", lifespan=lifespan)
add_error_handlers(app)
app.include_router(patients.router)
app.include_router(calls.router)
app.include_router(webhook.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(STATIC / "dashboard.html")


@app.get("/health", tags=["system"])
def health(session: SessionDep) -> dict:
    """Checks the database too, so an uptime monitor also keeps the service warm."""
    session.execute(text("SELECT 1"))
    return {"data": {"status": "ok"}, "error": None}


@app.get("/dashboard-config", include_in_schema=False)
def dashboard_config() -> dict:
    """Browser-safe settings only."""
    settings = get_settings()
    return {
        "data": {
            "clinic_name": settings.clinic_name,
            "phone_number": settings.clinic_phone_number,
            "vapi_public_key": settings.vapi_public_key,
            "vapi_assistant_id": settings.vapi_assistant_id,
        },
        "error": None,
    }
