"""ASGI entry point for the read-only fictional dashboard."""

from chess_tracker.app import create_app

app = create_app(demo_mode=True)
