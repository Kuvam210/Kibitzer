"""HTTP application entry point."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from chess_tracker.analytics_api import get_demo_session, get_session
from chess_tracker.analytics_api import router as analytics_router
from chess_tracker.coach_api import router as coach_router
from chess_tracker.weakness_api import router as weakness_router

STATIC_DIR = Path(__file__).parent / "static"


def create_app(*, demo_mode: bool = False) -> FastAPI:
    """Create the personal dashboard or an isolated, read-only demo dashboard."""
    application = FastAPI(title="Chess Tracker", version="0.0.1")
    application.include_router(analytics_router)
    application.include_router(weakness_router)
    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    if demo_mode:
        application.dependency_overrides[get_session] = get_demo_session
    else:
        application.include_router(coach_router)

    @application.get("/", include_in_schema=False, response_model=None)
    def dashboard() -> FileResponse | HTMLResponse:
        """Serve the dashboard with a permanent banner when viewing demo data."""
        if demo_mode:
            page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
            banner = (
                '<aside class="demo-banner" role="status">'
                "Demo data · Fictional games and scores</aside>"
            )
            return HTMLResponse(page.replace("<!-- demo-banner -->", banner))
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/health")
    def health() -> dict[str, str]:
        """Report that the HTTP process is responding."""
        return {"status": "ok"}

    return application


app = create_app()
