"""Browser session lifecycle."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from playwright.sync_api import Page, sync_playwright

from loam_validator.config import UiSettings


@contextmanager
def browser_page(settings: UiSettings, trace_path: Path | None = None) -> Iterator[Page]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=settings.headless)
        # Wide viewport: chart ticks and table columns render unclipped.
        context = browser.new_context(viewport={"width": 1680, "height": 1050}, base_url=settings.base_url)
        context.set_default_timeout(settings.timeout_ms)
        if trace_path:
            context.tracing.start(screenshots=True, snapshots=True)
        page = context.new_page()
        try:
            yield page
        finally:
            if trace_path:
                try:
                    context.tracing.stop(path=str(trace_path))
                except Exception:
                    pass
            context.close()
            browser.close()
