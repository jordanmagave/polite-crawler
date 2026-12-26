from collections.abc import Callable

import httpx
import pytest

from politecrawl.fetcher import ContactNotConfiguredError, HttpxFetcher, classify, create_fetcher, user_agent
from politecrawl.models import (
    REASON_LEGACY_DOMAIN,
    REASON_NO_CONNECTION,
    REASON_NO_DNS,
    REASON_ROBOTS_DISALLOWED,
    REASON_ROBOTS_UNREADABLE,
    REASON_TLS,
    REASON_TLS_EXPIRED,
)

Handler = Callable[[httpx.Request], httpx.Response]
HTML = {"content-type": "text/html; charset=utf-8"}


def make(handler: Handler) -> tuple[HttpxFetcher, list[float], list[httpx.Request]]:
    seen: list[httpx.Request] = []
    pauses: list[float] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(record))
    return HttpxFetcher("ops@example.test", client=client, sleep=pauses.append), pauses, seen


def site(robots: httpx.Response | None = None, pages: dict[str, httpx.Response] | None = None) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return robots or httpx.Response(404)
        return (pages or {}).get(str(request.url), httpx.Response(404))

    return handle


def test_no_contact_means_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POLITECRAWL_CONTACT", raising=False)

    with pytest.raises(ContactNotConfiguredError):
        create_fetcher()
    with pytest.raises(ContactNotConfiguredError):
        create_fetcher("   ")
    assert create_fetcher(" ops@example.test ").contact == "ops@example.test"


def test_the_user_agent_names_the_tool_and_the_contact() -> None:
    fetcher, _, seen = make(site(pages={"https://s.test/": httpx.Response(200, headers=HTML, text="<p>")}))

    fetcher.fetch("https://s.test/")

    assert (
        seen[0].headers["user-agent"]
        == user_agent("ops@example.test")
        == "PoliteCrawl/1.0 (+ops@example.test)"
    )


def test_a_page_is_fetched_and_robots_is_read_once_per_origin() -> None:
    pages = {f"https://s.test/{p}": httpx.Response(200, headers=HTML, text=p) for p in ("a", "b")}
    fetcher, pauses, seen = make(site(pages=pages))

    first = fetcher.fetch("https://s.test/a")
    fetcher.fetch("https://s.test/b")

    assert first is not None
    assert first.html == "a"
    assert [r.url.path for r in seen] == ["/robots.txt", "/a", "/b"]
    assert pauses == [1.0, 1.0]


def test_robots_disallow_is_obeyed_and_explained() -> None:
    robots = httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
    fetcher, _, seen = make(site(robots=robots))

    assert fetcher.fetch("https://s.test/private/x") is None
    assert fetcher.last_reason == REASON_ROBOTS_DISALLOWED
    assert [r.url.path for r in seen] == ["/robots.txt"]


@pytest.mark.parametrize("status", [401, 403, 500, 503])
def test_an_unreadable_robots_means_do_not_crawl(status: int) -> None:
    fetcher, _, seen = make(site(robots=httpx.Response(status)))

    assert fetcher.fetch("https://s.test/") is None
    assert fetcher.last_reason == REASON_ROBOTS_UNREADABLE
    assert len(seen) == 1


def test_non_html_and_error_statuses_are_refused_with_a_reason() -> None:
    pages = {
        "https://s.test/a": httpx.Response(200, headers={"content-type": "application/pdf"}),
        "https://s.test/b": httpx.Response(500),
    }
    fetcher, _, _ = make(site(pages=pages))

    assert fetcher.fetch("https://s.test/a") is None
    assert fetcher.last_reason == "the response is not HTML (application/pdf)"
    assert fetcher.fetch("https://s.test/b") is None
    assert fetcher.last_reason == "the server answered 500"


def test_resources_accept_xml_and_refuse_html_and_huge_files() -> None:
    pages = {
        "https://s.test/sitemap.xml": httpx.Response(
            200, headers={"content-type": "application/xml"}, text="<x/>"
        ),
        "https://s.test/home-for-anything": httpx.Response(200, headers=HTML, text="<html>"),
        "https://s.test/big.xml": httpx.Response(
            200, headers={"content-type": "text/xml"}, text="x" * 2_000_001
        ),
    }
    fetcher, _, _ = make(site(pages=pages))

    assert fetcher.fetch_resource("https://s.test/sitemap.xml") == "<x/>"
    assert fetcher.fetch_resource("https://s.test/home-for-anything") is None
    assert fetcher.fetch_resource("https://s.test/big.xml") is None
    assert fetcher.fetch_resource("https://s.test/missing.xml") is None


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired", REASON_TLS_EXPIRED),
        ("hostname mismatch, certificate is not valid", REASON_TLS),
        ("[Errno -2] Name or service not known", REASON_NO_DNS),
        ("connection refused", REASON_NO_CONNECTION),
    ],
)
def test_network_failures_are_classified(message: str, reason: str) -> None:
    assert classify(httpx.ConnectError(message)) == reason


def test_an_expired_certificate_that_redirects_elsewhere_is_a_legacy_domain() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https" and request.url.host == "old.test":
            raise httpx.ConnectError("certificate has expired")
        if request.url.host == "old.test":
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(301, headers={"location": "https://new.test/"})
        return httpx.Response(200, headers=HTML, text="<p>")

    fetcher, _, _ = make(handle)

    assert fetcher.fetch("https://old.test/") is None
    assert fetcher.last_reason is not None
    assert fetcher.last_reason.startswith(REASON_LEGACY_DOMAIN)
    assert "https://new.test/" in fetcher.last_reason


def test_an_expired_certificate_without_a_redirect_stays_expired() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https":
            raise httpx.ConnectError("certificate has expired")
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers=HTML, text="<p>")

    fetcher, _, _ = make(handle)

    assert fetcher.fetch("https://old.test/") is None
    assert fetcher.last_reason == REASON_TLS_EXPIRED
