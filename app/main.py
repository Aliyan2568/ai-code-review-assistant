"""FastAPI application: startup, routers, health check and the web UI."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from sqlalchemy.exc import SQLAlchemyError

from app.auth import require_api_key
from app.config import get_settings
from app.database import init_db
from app.routes import analyze, health, review
from app.utils.logger import get_logger, setup_logging

settings = get_settings()
setup_logging(settings.log_level)
logger = get_logger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        init_db()
        logger.info("Database migrations are up to date")
    except SQLAlchemyError as exc:
        # Keep the API up (e.g. /analyze works without a DB); /health will report the problem.
        logger.error("Could not run database migrations: %s", exc)
    logger.info("%s started (environment=%s)", settings.app_name, settings.environment)
    yield


app = FastAPI(
    title=settings.app_name,
    description="Analyzes Python code for bugs, security issues, and inefficiencies "
    "using static analysis and AI.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health.router)
protected = [Depends(require_api_key)]
app.include_router(analyze.router, dependencies=protected)
app.include_router(review.router, dependencies=protected)


@app.get("/", tags=["Root"])
def root():
    return {
        "message": f"{settings.app_name} is running. Visit /ui for the web UI or /docs for the API docs.",
        "version": app.version,
    }


@app.get("/ui", include_in_schema=False)
def web_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
