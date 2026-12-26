"""Every network call goes through a Protocol here, so tests never touch a third-party site."""

from __future__ import annotations

from typing import Protocol

from politecrawl.models import NetworkCapture, Page


class BrowserUnavailableError(Exception):
    """The browser pass cannot run in this environment (no Chromium system libraries)."""


class PageFetcher(Protocol):
    """Fetches a public page, honouring robots.txt and a rate limit."""

    last_reason: str | None
    """Why the last fetch returned ``None``. The caller uses it for the failure message."""

    def fetch(self, url: str) -> Page | None:
        """The page, or ``None`` on network error, timeout, error status or robots.txt."""
        ...

    def fetch_resource(self, url: str) -> str | None:
        """A public non-page text file (``sitemap.xml``), or ``None``. HTML answers are refused."""
        ...

    def allowed(self, url: str) -> bool:
        """Whether robots.txt allows this URL. The browser reuses it."""
        ...


class PageBrowser(Protocol):
    """Loads a page in a real browser and records what goes out on the network.

    Load only: never clicks, scrolls, fills or submits anything.
    """

    def capture(self, url: str, budget_seconds: float) -> NetworkCapture | None:
        """The capture, or ``None`` (robots.txt, budget exceeded, browser failure)."""
        ...
