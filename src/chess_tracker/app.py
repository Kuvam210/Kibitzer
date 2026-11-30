"""HTTP application entry point."""

from fastapi import FastAPI

app = FastAPI(title="Chess Tracker", version="0.0.1")


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the HTTP process is responding."""
    return {"status": "ok"}
