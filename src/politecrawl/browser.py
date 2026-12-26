"""The real browser for pass two, over Playwright (``uv sync --extra browser``).

Same conduct as :class:`~politecrawl.fetcher.HttpxFetcher`:

* robots.txt is the fetcher's (``allowed``), read once per host;
* the User-Agent is the honest one with a contact, never ``HeadlessChrome``;
* every domain gets a fresh context, with no inherited cookies;
* **load only**: never clicks, scrolls, fills or submits;
* **strict abort policy**: only the main navigation ``document``, ``script``,
  ``stylesheet`` and ``font`` load, and **never** a known collection endpoint,
  whatever its type. Everything else (images, xhr, fetch, ping, beacons,
  iframes) is recorded and **cancelled before it leaves**.

The last rule is what makes it safe to load a page that fires tracking pixels:
the scripts run and the tags fire, but no collection request reaches its
destination, so a robot visit never becomes a page view or a lead in someone
else's ad account. Resource type alone is not enough: some ad platforms serve
their conversion beacon as a ``<script>``, so the endpoint list is checked
first.

A budget overrun returns ``None``, not a partial capture: an incomplete
capture would read as "nothing fired", and "did not finish" must never look
like "found nothing".
"""

from __future__ import annotations

import time
from collections.abc import Callable
from types import TracebackType
from typing import Any, Self

from politecrawl.models import NetworkCapture, Request
from politecrawl.ports import BrowserUnavailableError

SETTLE_SECONDS = 3.0
"""Wait after the ``load`` event for tags to fire. Always capped by the budget."""
MAX_BODY = 2048
LOADED_RESOURCES = frozenset({"script", "stylesheet", "font"})

COLLECTION_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("facebook.com", "/tr"),
    ("google-analytics.com", "/collect"),
    ("google-analytics.com", "/g/collect"),
    ("analytics.google.com", "/g/collect"),
    ("googleadservices.com", "/pagead/conversion"),
    ("googleads.g.doubleclick.net", "/pagead/viewthroughconversion"),
    ("google.com", "/ccm/collect"),
    ("analytics.tiktok.com", "/api/v2/pixel"),
    ("px.ads.linkedin.com", "/collect"),
)
"""``(host suffix, path prefix)`` of public, well-known collection endpoints.

The known limit: a server-side tag manager on the site's own domain is not
recognized, which is why this is a list to extend, not a guarantee.
"""


def is_collection(url: str, endpoints: tuple[tuple[str, str], ...] = COLLECTION_ENDPOINTS) -> bool:
    from urllib.parse import urlparse

    parts = urlparse(url)
    host = (parts.hostname or "").casefold()
    return any(
        (host == suffix or host.endswith("." + suffix)) and parts.path.startswith(prefix)
        for suffix, prefix in endpoints
    )


def should_load(
    kind: str,
    url: str,
    main_navigation: bool,
    endpoints: tuple[tuple[str, str], ...] = COLLECTION_ENDPOINTS,
) -> bool:
    """The load rule, pure: collection endpoint first, resource type second.

    Pure so the safety policy runs in the ordinary test suite, not only in the
    tests that need Chromium.
    """
    if is_collection(url, endpoints):
        return False
    if kind in LOADED_RESOURCES:
        return True
    return kind == "document" and main_navigation


class PlaywrightBrowser:
    """Implements :class:`~politecrawl.ports.PageBrowser`. Use it as a context manager."""

    def __init__(
        self,
        allowed: Callable[[str], bool],
        user_agent: str,
        endpoints: tuple[tuple[str, str], ...] = COLLECTION_ENDPOINTS,
        settle_seconds: float = SETTLE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._allowed = allowed
        self.user_agent = user_agent
        self._endpoints = endpoints
        self._settle = settle_seconds
        self._clock = clock
        self._playwright: Any = None
        self._browser: Any = None

    def __enter__(self) -> Self:
        from playwright.sync_api import Error, sync_playwright

        self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch(headless=True)
        except Error as error:
            self._playwright.stop()
            self._playwright = None
            raise BrowserUnavailableError(f"Chromium did not start: {error}") from error
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if self._browser is not None:
            self._browser.close()
            self._browser = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None

    def capture(self, url: str, budget_seconds: float) -> NetworkCapture | None:
        if self._browser is None:
            raise RuntimeError("use PlaywrightBrowser as a context manager")
        if not self._allowed(url):
            return None
        from playwright.sync_api import Error

        start = self._clock()
        requests: list[Request] = []
        context = self._browser.new_context(
            user_agent=self.user_agent, service_workers="block", accept_downloads=False
        )
        try:
            context.route("**/*", lambda route, request: self._handle(route, request, requests))
            page = context.new_page()
            remaining = budget_seconds - (self._clock() - start)
            if remaining <= 0:
                return None
            response = page.goto(url, wait_until="load", timeout=remaining * 1000)
            settle = min(self._settle, budget_seconds - (self._clock() - start))
            if settle > 0:
                page.wait_for_timeout(settle * 1000)
            final_url = str(page.url)
        except Error:
            return None
        finally:
            context.close()
        return NetworkCapture(
            url=url,
            requests=tuple(requests),
            final_url=final_url,
            status=None if response is None else int(response.status),
        )

    def _handle(self, route: Any, request: Any, requests: list[Request]) -> None:
        main = _is_main_navigation(request)
        load = should_load(request.resource_type, request.url, main, self._endpoints)
        body = _truncated_body(request) if is_collection(request.url, self._endpoints) else None
        requests.append(Request(request.url, request.method, request.resource_type, not load, body))
        if load:
            route.continue_()
        else:
            route.abort()


def _is_main_navigation(request: Any) -> bool:
    """False for an iframe's document: an embedded third-party page does not load."""
    try:
        return request.frame.parent_frame is None
    except Exception:
        return False


def _truncated_body(request: Any) -> str | None:
    try:
        body = request.post_data
    except UnicodeDecodeError:
        return None
    return None if body is None else str(body)[:MAX_BODY]
