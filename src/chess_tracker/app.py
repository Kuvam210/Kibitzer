"""HTTP application entry point."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from chess_tracker.analytics_api import router as analytics_router

app = FastAPI(title="Chess Tracker", version="0.0.1")
STATIC_DIR = Path(__file__).parent / "static"
app.include_router(analytics_router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    """Serve the no-build static dashboard."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the HTTP process is responding."""
    return {"status": "ok"}
