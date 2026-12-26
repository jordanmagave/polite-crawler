"""Domain types. Nothing here does I/O."""

from __future__ import annotations

from dataclasses import dataclass, field

REASON_ROBOTS_DISALLOWED = "robots.txt disallows this address"
REASON_ROBOTS_UNREADABLE = "robots.txt could not be read: when in doubt, do not crawl"
REASON_TLS = "invalid TLS certificate"
REASON_TLS_EXPIRED = "expired TLS certificate"
REASON_NO_DNS = "domain does not exist (DNS does not resolve)"
REASON_LEGACY_DOMAIN = "legacy domain: https fails and http leads to another host"
"""https fails on an expired certificate, but http redirects to a host that answers.

The site is not down, it moved and nobody renewed the old address. Telling the
two apart matters: "your site is down" sent to someone whose site is up falls
apart at the first check.
"""
REASON_NO_CONNECTION = "no connection: the server did not answer"
"""Failure reasons are specific on purpose. They call for opposite actions:
robots disallowing is a conversation, an expired certificate is urgent for the
owner, dead DNS means the source data is wrong, and a network block has no
remedy from here."""


@dataclass(frozen=True, slots=True)
class Page:
    """A public page already fetched. Analysis code receives this, never fetches."""

    url: str
    status: int
    html: str


@dataclass(frozen=True, slots=True)
class Request:
    """A network request the browser saw while loading a page."""

    url: str
    method: str
    kind: str
    """Resource type as the browser reports it: ``script``, ``image``, ``xhr``, ``ping``..."""
    aborted: bool = False
    """True when the browser recorded the request and cancelled it before it left."""
    body: str | None = None
    """Only kept for known collection endpoints, truncated. Any other body may carry personal data."""


@dataclass(frozen=True, slots=True)
class NetworkCapture:
    """What left the page while the browser loaded it. Load only, never interaction."""

    url: str
    requests: tuple[Request, ...]
    final_url: str | None = None
    status: int | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    url: str
    origin: str
    """Where the URL came from: ``link``, ``sitemap`` or whatever the caller's finder says."""


@dataclass(frozen=True, slots=True)
class Visit:
    """A candidate page the browser opened, with what it captured."""

    url: str
    origin: str
    capture: NetworkCapture


@dataclass(frozen=True, slots=True)
class Collection:
    """Everything gathered for one domain, ready for whatever analysis runs next.

    ``failure`` set means the home could not be read: that is never "crawled and
    found nothing".
    """

    domain: str
    pages: tuple[Page, ...]
    failure: str | None = None
    capture: NetworkCapture | None = None
    browser_failure: str | None = None
    visits: tuple[Visit, ...] = field(default=())
