"""The real fetcher, over httpx.

The conduct rules live in the code, not in the memory of whoever runs it:

* robots.txt is read once per host and obeyed; a server error on robots.txt
  does **not** allow (when in doubt, do not crawl);
* there is a pause between requests;
* the User-Agent names the tool and carries a contact;
* without a configured contact the tool **refuses** to go on the network.

It never authenticates, never submits a form, never solves a captcha. Only GET
on public pages.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from politecrawl.models import (
    REASON_LEGACY_DOMAIN,
    REASON_NO_CONNECTION,
    REASON_NO_DNS,
    REASON_ROBOTS_DISALLOWED,
    REASON_ROBOTS_UNREADABLE,
    REASON_TLS,
    REASON_TLS_EXPIRED,
    Page,
)
from politecrawl.robots import merge_groups

VERSION = "1.0"
DEFAULT_PAUSE_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 15.0
CONTACT_VARIABLE = "POLITECRAWL_CONTACT"
MAX_RESOURCE_BYTES = 2_000_000
_RESOURCE_TYPES = ("xml", "text/plain")
"""HTML is left out on purpose: it is the site's catch-all for any path."""


class ContactNotConfiguredError(Exception):
    """No contact to put in the User-Agent. Crawling third-party sites anonymously is not an option."""


def user_agent(contact: str) -> str:
    return f"PoliteCrawl/{VERSION} (+{contact})"


def create_fetcher(contact: str | None = None) -> HttpxFetcher:
    """Build the fetcher from the environment; refuse to run without a contact."""
    value = contact if contact is not None else os.getenv(CONTACT_VARIABLE)
    if value is None or not value.strip():
        raise ContactNotConfiguredError(
            f"Set {CONTACT_VARIABLE} to a contact URL or email before crawling. "
            "The User-Agent has to say who is fetching and how to reach them."
        )
    return HttpxFetcher(contact=value.strip())


class HttpxFetcher:
    """Implements :class:`~politecrawl.ports.PageFetcher` with httpx."""

    def __init__(
        self,
        contact: str,
        client: httpx.Client | None = None,
        pause_seconds: float = DEFAULT_PAUSE_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.contact = contact
        self.pause_seconds = pause_seconds
        self.sleep = sleep
        self.user_agent = user_agent(contact)
        self.client = client if client is not None else httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS)
        self.client.headers["user-agent"] = self.user_agent
        self._robots: dict[str, RobotFileParser | None] = {}
        self._fetched_before = False
        self.last_reason: str | None = None

    def fetch(self, url: str) -> Page | None:
        """The page, or ``None``. On every ``None``, ``last_reason`` says why."""
        self.last_reason = None
        if not self.allowed(url):
            # Annotated so mypy does not keep the narrowing to None from the line above:
            # it cannot see that allowed() sets the attribute.
            reason: str | None = self.last_reason
            if reason == REASON_TLS_EXPIRED:
                self._probe_legacy_domain(url)
            return None
        response = self._get(url)
        if response is None:
            return None
        if response.status_code != 200:
            self.last_reason = f"the server answered {response.status_code}"
            return None
        kind = response.headers.get("content-type", "").casefold()
        if "html" not in kind:
            self.last_reason = f"the response is not HTML ({kind or 'no type'})"
            return None
        return Page(url=str(response.url), status=response.status_code, html=response.text)

    def fetch_resource(self, url: str) -> str | None:
        if not self.allowed(url):
            return None
        response = self._get(url)
        if response is None or response.status_code != 200:
            return None
        kind = response.headers.get("content-type", "").casefold()
        if not any(accepted in kind for accepted in _RESOURCE_TYPES):
            return None
        if len(response.content) > MAX_RESOURCE_BYTES:
            return None
        return response.text

    def allowed(self, url: str) -> bool:
        """robots.txt for the URL's origin, read once per origin. Missing robots.txt allows."""
        origin = _origin(url)
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        rules = self._robots[origin]
        if rules is None:
            self.last_reason = self.last_reason or REASON_ROBOTS_UNREADABLE
            return False
        if not rules.can_fetch(self.user_agent, url):
            self.last_reason = REASON_ROBOTS_DISALLOWED
            return False
        return True

    def _probe_legacy_domain(self, url: str) -> None:
        """An expired certificate does not mean the site is down.

        If plain http on the same host redirects to **another** host that
        answers, the domain is legacy: the site is up somewhere else. The probe
        goes through ``allowed`` for the http origin, so conduct does not relax
        because https broke.
        """
        host = urlparse(url).hostname
        if not host:
            return
        https_reason = self.last_reason
        alternative = f"http://{host}/"
        if not self.allowed(alternative):
            self.last_reason = https_reason
            return
        response = self._get(alternative)
        self.last_reason = https_reason
        if response is None or response.status_code != 200:
            return
        target = urlparse(str(response.url)).hostname
        if target and target.removeprefix("www.") != host.removeprefix("www."):
            self.last_reason = f"{REASON_LEGACY_DOMAIN}: the site answers at {response.url}"

    def _load_robots(self, origin: str) -> RobotFileParser | None:
        """``None`` means "do not crawl this origin"."""
        response = self._get(urljoin(origin, "/robots.txt"))
        if response is None:
            return None
        if response.status_code in (401, 403) or response.status_code >= 500:
            return None
        rules = RobotFileParser()
        rules.parse(merge_groups(response.text) if response.status_code == 200 else [])
        return rules

    def _get(self, url: str) -> httpx.Response | None:
        if self._fetched_before:
            self.sleep(self.pause_seconds)
        self._fetched_before = True
        try:
            return self.client.get(url, follow_redirects=True)
        except httpx.HTTPError as error:
            self.last_reason = classify(error)
            return None


def _origin(url: str) -> str:
    parts = urlparse(url)
    return f"{parts.scheme}://{parts.netloc}"


def classify(error: httpx.HTTPError) -> str:
    """Turn a network failure into a reason that says what to do about it."""
    text = str(error).casefold()
    if "certificate has expired" in text:
        return REASON_TLS_EXPIRED
    if any(mark in text for mark in ("certificate", "ssl", "tls")):
        return REASON_TLS
    if any(mark in text for mark in ("name or service", "nodename", "getaddrinfo", "dns")):
        return REASON_NO_DNS
    return REASON_NO_CONNECTION
