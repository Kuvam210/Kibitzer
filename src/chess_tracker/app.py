"""HTTP application entry point."""

from fastapi import FastAPI

from chess_tracker.analytics_api import router as analytics_router

app = FastAPI(title="Chess Tracker", version="0.0.1")
app.include_router(analytics_router)


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the HTTP process is responding."""
    return {"status": "ok"}
