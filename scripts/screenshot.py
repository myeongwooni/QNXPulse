"""Regenerate the dashboard screenshots used in the README.

    python3 -m qnxpulse serve --port 8790 &
    python3 scripts/screenshot.py http://127.0.0.1:8790

Requires Playwright with Chromium (a development-only dependency; the tool
itself needs nothing but the standard library).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8790"
DOCS = Path(__file__).resolve().parent.parent / "docs"


def main() -> int:
    DOCS.mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1180}, device_scale_factor=2)
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_selector("#gauge svg", timeout=20000)
        time.sleep(0.8)
        page.screenshot(path=str(DOCS / "screenshot-overview.png"))

        page.click('#tabs button[data-tab="findings"]')
        page.wait_for_selector("#findingsList .finding", timeout=10000)
        time.sleep(0.4)
        page.screenshot(path=str(DOCS / "screenshot-findings.png"))

        page.click('#tabs button[data-tab="overview"]')
        page.click("#actionBuild")
        page.wait_for_selector("#artifactCard:not([hidden])", timeout=20000)
        time.sleep(0.6)
        page.screenshot(path=str(DOCS / "screenshot-build.png"))

        page.click('#tabs button[data-tab="migrate"]')
        page.click("#runCompare")
        page.wait_for_selector("#compareDetail .compare", timeout=30000)
        time.sleep(0.8)
        page.screenshot(path=str(DOCS / "screenshot-compare.png"))

        page.click('#tabs button[data-tab="codelab"]')
        page.wait_for_selector("#codelabBody h1", timeout=20000)
        time.sleep(0.4)
        page.screenshot(path=str(DOCS / "screenshot-codelab.png"))

        browser.close()
    print("screenshots written to", DOCS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
