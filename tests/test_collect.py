import pytest

from politecrawl import cli, demo
from politecrawl.collect import (
    BROWSER_BUDGET_SECONDS,
    HOME_BUDGET_SECONDS,
    choose_internal_pages,
    collect,
    collect_static,
    complete_with_browser,
    needs_browser,
    path_keyword_finder,
    sitemap_urls,
)
from politecrawl.fakes import FakeBrowser, FakeClock, FakeFetcher
from politecrawl.models import Candidate, Collection, Page

HOME = "https://s.test"
TAGGED = '<script src="https://www.googletagmanager.com/gtm.js"></script>'


def page(path: str, html: str = "<p>") -> Page:
    return Page(f"{HOME}{path}", 200, html)


def test_internal_pages_are_chosen_by_priority_and_capped() -> None:
    html = "".join(
        f'<a href="{p}">x</a>'
        for p in (
            "/about",
            "/blog/1",
            "/products",
            "/contact",
            "/services",
            "https://x.test/contact",
            "/contact",
        )
    )

    assert choose_internal_pages(HOME, html) == [f"{HOME}/contact", f"{HOME}/services", f"{HOME}/products"]


def test_static_pass_fetches_home_and_obvious_pages_only() -> None:
    fetcher = FakeFetcher(
        pages={
            HOME: page("", '<a href="/contact">c</a><a href="/blog">b</a>'),
            f"{HOME}/contact": page("/contact"),
        }
    )

    result = collect_static("s.test", fetcher)

    assert [p.url for p in result.pages] == [HOME, f"{HOME}/contact"]
    assert fetcher.fetched == [HOME, f"{HOME}/contact"]


def test_a_home_failure_is_a_failure_never_an_empty_result() -> None:
    fetcher = FakeFetcher(pages={HOME: "domain does not exist (DNS does not resolve)"})

    result = collect_static("s.test", fetcher)

    assert result.pages == ()
    assert result.failure == f"domain does not exist (DNS does not resolve): {HOME}"


def test_robots_disallowing_the_home_is_reported_as_such() -> None:
    fetcher = FakeFetcher(disallowed={HOME})

    assert collect_static("s.test", fetcher).failure == f"robots.txt disallows this address: {HOME}"


def test_the_browser_only_opens_when_the_html_shows_tags() -> None:
    browser = FakeBrowser(fired={HOME: ()})

    collect("s.test", FakeFetcher(pages={HOME: page("", "<p>no tags</p>")}), browser)
    assert browser.opened == []

    collect("s.test", FakeFetcher(pages={HOME: page("", TAGGED)}), browser)
    assert browser.opened == [(HOME, HOME_BUDGET_SECONDS)]


def test_needs_browser() -> None:
    assert needs_browser([page("", "<script>fbq('init')</script>")]) is True
    assert needs_browser([page("", "<p>plain</p>")]) is False


def collection() -> Collection:
    return Collection(domain="s.test", pages=(page("", TAGGED),))


def test_candidates_share_one_budget_and_the_home_has_its_own_cap() -> None:
    clock = FakeClock()
    candidates = [Candidate(f"{HOME}/thanks-{i}", "sitemap") for i in range(3)]
    fetcher = FakeFetcher(pages={c.url: Page(c.url, 200, "") for c in candidates})
    browser = FakeBrowser(
        fired={HOME: (), **{c.url: () for c in candidates}}, cost_seconds=20, advance=clock.advance
    )

    result = complete_with_browser(collection(), candidates, fetcher, browser, clock)

    assert [v.url for v in result.visits] == [f"{HOME}/thanks-0", f"{HOME}/thanks-1"]
    assert browser.opened[0] == (HOME, HOME_BUDGET_SECONDS)
    assert browser.opened[1] == (f"{HOME}/thanks-0", BROWSER_BUDGET_SECONDS - 20)
    assert browser.opened[2] == (f"{HOME}/thanks-1", BROWSER_BUDGET_SECONDS - 40)


def test_running_out_of_budget_is_reported() -> None:
    clock = FakeClock()
    candidates = [Candidate(f"{HOME}/a", "link")]
    fetcher = FakeFetcher(pages={f"{HOME}/a": page("/a")})
    browser = FakeBrowser(fired={HOME: ()}, cost_seconds=58, advance=clock.advance)

    result = complete_with_browser(collection(), candidates, fetcher, browser, clock)

    assert result.visits == ()
    assert result.browser_failure is not None
    assert result.browser_failure.endswith(f"no budget left to open {HOME}/a")


def test_a_candidate_that_404s_or_redirects_costs_no_browser_time() -> None:
    candidates = [Candidate(f"{HOME}/gone", "sitemap"), Candidate(f"{HOME}/moved", "link")]
    fetcher = FakeFetcher(pages={f"{HOME}/moved": page("/")})
    browser = FakeBrowser(fired={HOME: ()})

    result = complete_with_browser(collection(), candidates, fetcher, browser, FakeClock())

    assert browser.opened == [(HOME, HOME_BUDGET_SECONDS)]
    assert result.browser_failure is None


def test_browser_failures_never_take_the_collection_down() -> None:
    candidates = [Candidate(f"{HOME}/a", "link")]
    fetcher = FakeFetcher(pages={f"{HOME}/a": page("/a")})

    result = complete_with_browser(collection(), candidates, fetcher, FakeBrowser(), FakeClock())

    assert result.pages == collection().pages
    assert result.capture is None
    assert result.browser_failure == (
        f"browser did not capture the network of {HOME}; browser did not capture the network of {HOME}/a"
    )


def test_sitemap_index_is_followed_on_the_same_host_only() -> None:
    index = (
        "<sitemapindex><sitemap><loc>https://cdn.other.test/page-sitemap.xml</loc></sitemap>"
        f"<sitemap><loc>{HOME}/post-sitemap.xml</loc></sitemap></sitemapindex>"
    )
    fetcher = FakeFetcher(
        resources={f"{HOME}/sitemap.xml": index, f"{HOME}/post-sitemap.xml": f"<loc>{HOME}/p</loc>"}
    )

    assert sitemap_urls(HOME, fetcher) == [f"{HOME}/p"]
    assert "https://cdn.other.test/page-sitemap.xml" not in fetcher.fetched


def test_no_sitemap_is_fine() -> None:
    assert sitemap_urls(HOME, FakeFetcher()) == []


def test_the_keyword_finder_uses_links_then_sitemap_same_host_once() -> None:
    finder = path_keyword_finder(("thank",))
    pages = [page("", '<a href="/thank-you">t</a><a href="https://x.test/thank-you">x</a>')]
    sitemap = [f"{HOME}/thank-you", f"{HOME}/booking/thanks", "https://x.test/thanks", f"{HOME}/blog"]

    found = list(finder(HOME, pages, sitemap))

    assert found == [Candidate(f"{HOME}/thank-you", "link"), Candidate(f"{HOME}/booking/thanks", "sitemap")]


def test_the_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    demo.main()

    out = capsys.readouterr().out
    assert "pass one, static pages: ['/', '/contact', '/about']" in out
    assert "visited /booking/thank-you (sitemap)" in out
    assert "browser time used: 16s of 60s" in out


def test_the_cli_refuses_to_run_without_a_contact(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("POLITECRAWL_CONTACT", raising=False)

    assert cli.main(["example.test"]) == 2
    assert "POLITECRAWL_CONTACT" in capsys.readouterr().err
