"""In-memory fetcher and browser, for tests and the demo."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from politecrawl.models import NetworkCapture, Page, Request


@dataclass
class FakeFetcher:
    pages: dict[str, Page | str] = field(default_factory=dict)
    """URL -> page, or URL -> failure reason."""
    resources: dict[str, str] = field(default_factory=dict)
    disallowed: set[str] = field(default_factory=set)
    fetched: list[str] = field(default_factory=list)
    last_reason: str | None = None

    def fetch(self, url: str) -> Page | None:
        self.fetched.append(url)
        self.last_reason = None
        if not self.allowed(url):
            return None
        found = self.pages.get(url)
        if isinstance(found, str):
            self.last_reason = found
            return None
        if found is None:
            self.last_reason = "the server answered 404"
        return found

    def fetch_resource(self, url: str) -> str | None:
        self.fetched.append(url)
        return self.resources.get(url) if self.allowed(url) else None

    def allowed(self, url: str) -> bool:
        if url in self.disallowed:
            self.last_reason = "robots.txt disallows this address"
            return False
        return True


@dataclass
class FakeBrowser:
    fired: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """URL -> request URLs the page would send."""
    cost_seconds: float = 1.0
    clock: Callable[[], float] | None = None
    advance: Callable[[float], None] | None = None
    opened: list[tuple[str, float]] = field(default_factory=list)

    def capture(self, url: str, budget_seconds: float) -> NetworkCapture | None:
        self.opened.append((url, budget_seconds))
        if self.advance is not None:
            self.advance(self.cost_seconds)
        if url not in self.fired or self.cost_seconds > budget_seconds:
            return None
        requests = tuple(Request(u, "GET", "script") for u in self.fired[url])
        return NetworkCapture(url=url, requests=requests, final_url=url, status=200)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds
