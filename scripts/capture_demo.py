"""Capture README screenshots from the isolated demo dashboard with Playwright."""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="Path to an installed Chromium browser")
    args = parser.parse_args()
    subprocess.run([sys.executable, "-m", "chess_tracker.seed_demo"], check=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "chess_tracker.demo_app:app", "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Demo server exited before becoming ready")
            try:
                with urlopen(url, timeout=1):
                    break
            except (URLError, TimeoutError):
                time.sleep(0.2)
        else:
            raise RuntimeError("Demo server did not become ready")

        output = Path("docs/screenshots")
        output.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.browser_path)
            try:
                for filename, viewport, full_page in (
                    ("demo-dashboard.png", {"width": 1440, "height": 1050}, True),
                    ("demo-mobile.png", {"width": 390, "height": 844}, False),
                ):
                    page = browser.new_page(viewport=viewport, device_scale_factor=1)
                    page.goto(url, wait_until="networkidle")
                    page.get_by_text("Demo data", exact=False).first.wait_for()
                    page.wait_for_function(
                        "() => window.Chart && Chart.getChart('phase-chart') "
                        "&& Chart.getChart('rating-chart')"
                    )
                    page.wait_for_timeout(1500)
                    page.screenshot(path=str(output / filename), full_page=full_page)
                    page.close()
            finally:
                browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
