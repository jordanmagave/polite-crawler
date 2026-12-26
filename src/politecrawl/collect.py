"""Turn a domain into a :class:`Collection`, in two passes.

* **Pass one, static and cheap.** The home and at most three obvious internal
  pages linked from it (contact first). Never opens a browser.
* **Pass two, the browser, only when worth it.** If the static HTML shows any
  tag-manager or pixel snippet, open the home and up to two candidate pages in
  a real browser and record the network, all inside one time budget per domain.

Choosing internal pages and candidates is pure code over HTML, testable with
no network. What counts as a candidate is the caller's decision (a
:data:`CandidateFinder`); this module only enforces scope and budget.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from urllib.parse import urlparse

from politecrawl.models import Candidate, Collection, Page, Visit
from politecrawl.ports import PageBrowser, PageFetcher
from politecrawl.sitemap import child_sitemaps, is_sitemap_index, urls_in_sitemap
from politecrawl.urls import host_of, links, page_url

MAX_INTERNAL_PAGES = 3
"""Internal pages per domain, besides the home. Crawling a whole blog spends someone else's bandwidth."""
MAX_VISITS = 2
MAX_SITEMAPS = 3

BROWSER_BUDGET_SECONDS = 60.0
"""One budget per domain, shared by the home and the candidates, with a hard cut."""
HOME_BUDGET_SECONDS = 35.0
"""The home's own cap inside the budget.

A home that never reaches the ``load`` event used to burn all 60 seconds and
leave nothing for the candidate pages, which is where the most valuable
evidence was. Capping the home keeps the rest reserved.
"""
MIN_BUDGET_TO_OPEN_SECONDS = 5.0

OBVIOUS_PATHS = ("contact", "get-in-touch", "quote", "services", "products", "about", "company")
"""Internal paths worth fetching, in priority order. Pages outside this list are not fetched."""

TAG_SIGNALS = ("googletagmanager.com", "google-analytics.com", "fbevents.js", "fbq(", "gtag(", "ttq.")
"""Cheap hints that a page carries measurement or ad tags. A false hit costs one browser
open, so precision is not the point: it only avoids opening a browser on a site with no tags."""

CandidateFinder = Callable[[str, Sequence[Page], Sequence[str]], Iterable[Candidate]]
"""``(home_url, static_pages, sitemap_urls) -> candidates``, in priority order."""


def collect(
    domain: str,
    fetcher: PageFetcher,
    browser: PageBrowser | None = None,
    finder: CandidateFinder | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Collection:
    """Both passes at once. A batch runner calls the two phases separately to gate pass two."""
    collection = collect_static(domain, fetcher)
    if collection.failure is not None or browser is None or not needs_browser(collection.pages):
        return collection
    candidates = find_candidates(collection, fetcher, finder) if finder else ()
    return complete_with_browser(collection, candidates, fetcher, browser, clock)


def collect_static(domain: str, fetcher: PageFetcher) -> Collection:
    """Pass one. A home failure is a ``failure``, never "crawled and found nothing"."""
    home_url = f"https://{domain}"
    home = fetcher.fetch(home_url)
    if home is None:
        reason = fetcher.last_reason or "the home did not answer"
        return Collection(domain=domain, pages=(), failure=f"{reason}: {home_url}")
    pages = [home]
    for url in choose_internal_pages(home_url, home.html):
        if (page := fetcher.fetch(url)) is not None:
            pages.append(page)
    return Collection(domain=domain, pages=tuple(pages))


def find_candidates(
    collection: Collection, fetcher: PageFetcher, finder: CandidateFinder
) -> tuple[Candidate, ...]:
    """Still pass one: reads ``sitemap.xml`` (cheap) and asks the finder. Opens no browser."""
    home_url = f"https://{collection.domain}"
    return tuple(finder(home_url, collection.pages, sitemap_urls(home_url, fetcher)))


def complete_with_browser(
    collection: Collection,
    candidates: Sequence[Candidate],
    fetcher: PageFetcher,
    browser: PageBrowser,
    clock: Callable[[], float] = time.monotonic,
) -> Collection:
    """Pass two. A browser failure never takes the collection down: it goes to ``browser_failure``."""
    start = clock()
    failures: list[str] = []
    home_url = collection.pages[0].url
    capture = browser.capture(home_url, HOME_BUDGET_SECONDS)
    if capture is None:
        failures.append(f"browser did not capture the network of {home_url}")

    visits: list[Visit] = []
    for candidate in candidates:
        if len(visits) >= MAX_VISITS:
            break
        remaining = BROWSER_BUDGET_SECONDS - (clock() - start)
        if remaining < MIN_BUDGET_TO_OPEN_SECONDS:
            failures.append(f"no budget left to open {candidate.url}")
            break
        # Fetch statically first: a 404, robots.txt or a redirect elsewhere costs no browser time.
        static = fetcher.fetch(candidate.url)
        if static is None or not same_path(static.url, candidate.url):
            continue
        visit = browser.capture(candidate.url, remaining)
        if visit is None:
            failures.append(f"browser did not capture the network of {candidate.url}")
            continue
        visits.append(Visit(candidate.url, candidate.origin, visit))

    return replace(
        collection, capture=capture, browser_failure="; ".join(failures) or None, visits=tuple(visits)
    )


def sitemap_urls(home_url: str, fetcher: PageFetcher) -> list[str]:
    """URLs from ``sitemap.xml``. For an index, follow a few children, same host only."""
    root = fetcher.fetch_resource(f"{home_url}/sitemap.xml")
    if root is None:
        return []
    if not is_sitemap_index(root):
        return urls_in_sitemap(root)
    host = host_of(home_url)
    urls: list[str] = []
    for child in child_sitemaps(root)[: MAX_SITEMAPS - 1]:
        if host_of(child) != host:
            continue
        if (xml := fetcher.fetch_resource(child)) is not None:
            urls += urls_in_sitemap(xml)
    return urls


def same_path(a: str, b: str) -> bool:
    """False when the fetch ended on another path: the page redirected elsewhere."""
    return urlparse(a).path.rstrip("/").casefold() == urlparse(b).path.rstrip("/").casefold()


def needs_browser(pages: Iterable[Page]) -> bool:
    return any(signal in page.html.casefold() for page in pages for signal in TAG_SIGNALS)


def choose_internal_pages(home_url: str, html: str, paths: Sequence[str] = OBVIOUS_PATHS) -> list[str]:
    """The obvious internal pages linked from the home, by priority, at most :data:`MAX_INTERNAL_PAGES`."""
    host = host_of(home_url)
    ranked: list[tuple[int, str]] = []
    seen: set[str] = set()
    for href in links(html):
        url = page_url(home_url, href, host)
        if url is None or url in seen:
            continue
        lowered = urlparse(url).path.casefold()
        priority = next((i for i, path in enumerate(paths) if path in lowered), None)
        if priority is None:
            continue
        seen.add(url)
        ranked.append((priority, url))
    ranked.sort(key=lambda pair: pair[0])
    return [url for _, url in ranked[:MAX_INTERNAL_PAGES]]


def path_keyword_finder(keywords: Sequence[str]) -> CandidateFinder:
    """A simple finder: same-host links, then sitemap URLs, whose path contains a keyword."""

    def find(home_url: str, pages: Sequence[Page], sitemap: Sequence[str]) -> Iterable[Candidate]:
        host = host_of(home_url)
        seen: set[str] = set()
        sources = [("link", page_url(p.url, href, host)) for p in pages for href in links(p.html)]
        sources += [("sitemap", url if host_of(url) == host else None) for url in sitemap]
        for origin, url in sources:
            if url is None or url in seen:
                continue
            if any(k in urlparse(url).path.casefold() for k in keywords):
                seen.add(url)
                yield Candidate(url, origin)

    return find
