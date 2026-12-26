import pytest

from politecrawl.browser import PlaywrightBrowser, is_collection, should_load


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/tr?id=1&ev=PageView",
        "https://www.google-analytics.com/g/collect?v=2",
        "https://googleads.g.doubleclick.net/pagead/viewthroughconversion/123/",
        "https://analytics.tiktok.com/api/v2/pixel",
    ],
)
def test_collection_endpoints_never_load_whatever_their_type(url: str) -> None:
    assert is_collection(url)
    assert should_load("script", url, main_navigation=True) is False


@pytest.mark.parametrize(
    ("kind", "url", "main", "expected"),
    [
        ("script", "https://www.googletagmanager.com/gtm.js?id=GTM-X", False, True),
        ("stylesheet", "https://cdn.test/site.css", False, True),
        ("document", "https://site.test/", True, True),
        ("document", "https://video.test/embed", False, False),
        ("image", "https://site.test/hero.jpg", False, False),
        ("xhr", "https://site.test/api", False, False),
        ("ping", "https://site.test/beacon", False, False),
    ],
)
def test_only_what_the_page_needs_to_run_loads(kind: str, url: str, main: bool, expected: bool) -> None:
    assert should_load(kind, url, main) is expected


def test_host_matching_is_by_suffix_not_substring() -> None:
    assert is_collection("https://notfacebook.com/tr") is False
    assert is_collection("https://facebook.com/tr") is True


def test_the_browser_refuses_to_run_outside_a_context_manager() -> None:
    browser = PlaywrightBrowser(allowed=lambda url: True, user_agent="ua")

    with pytest.raises(RuntimeError):
        browser.capture("https://site.test/", 10)


def test_the_browser_checks_robots_before_anything() -> None:
    browser = PlaywrightBrowser(allowed=lambda url: False, user_agent="ua")
    browser._browser = object()  # pretend it started

    assert browser.capture("https://site.test/", 10) is None
