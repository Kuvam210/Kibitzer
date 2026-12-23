from fastapi.testclient import TestClient

from chess_tracker.app import app


def test_dashboard_uses_vendored_chart_library_without_demo_numbers() -> None:
    client = TestClient(app)
    page = client.get("/")
    library = client.get("/static/vendor/chart.umd.min.js")
    assert page.status_code == 200
    assert "/static/dashboard.js" in page.text
    assert "/static/vendor/chart.umd.min.js" in page.text
    assert "cdn.jsdelivr.net" not in page.text
    assert library.status_code == 200
    assert "Chart.js v4.5.1" in library.text
    assert "95.41%" not in page.text
