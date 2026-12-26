"""Crawl a fake site, both passes, with no network.

uv run python -m politecrawl.demo
"""

from __future__ import annotations

from politecrawl.collect import collect, path_keyword_finder
from politecrawl.fakes import FakeBrowser, FakeClock, FakeFetcher
from politecrawl.models import Page

HOME = "https://example-clinic.test"

HTML = """<html><head><script src="https://www.googletagmanager.com/gtm.js?id=GTM-X"></script></head>
<body><a href="/about">About</a> <a href="/contact">Contact</a> <a href="/blog/post-1">Blog</a>
<a href="mailto:hello@example-clinic.test">Email</a> <a href="https://elsewhere.test/contact">Partner</a>
</body></html>"""

SITEMAP = f"""<?xml version="1.0"?><urlset><url><loc>{HOME}/booking/thank-you</loc></url>
<url><loc>{HOME}/blog/post-1</loc></url></urlset>"""


def main() -> None:
    fetcher = FakeFetcher(
        pages={
            HOME: Page(HOME, 200, HTML),
            f"{HOME}/contact": Page(f"{HOME}/contact", 200, "<form></form>"),
            f"{HOME}/about": Page(f"{HOME}/about", 200, "<p>about</p>"),
            f"{HOME}/booking/thank-you": Page(f"{HOME}/booking/thank-you", 200, "<p>thanks</p>"),
        },
        resources={f"{HOME}/sitemap.xml": SITEMAP},
        disallowed={f"{HOME}/admin"},
    )
    clock = FakeClock()
    browser = FakeBrowser(
        fired={
            HOME: ("https://www.googletagmanager.com/gtm.js?id=GTM-X",),
            f"{HOME}/booking/thank-you": ("https://www.facebook.com/tr?ev=Lead",),
        },
        cost_seconds=8.0,
        advance=clock.advance,
    )
    result = collect("example-clinic.test", fetcher, browser, path_keyword_finder(("thank",)), clock)

    print(f"domain: {result.domain}")
    print("pass one, static pages:", [p.url.removeprefix(HOME) or "/" for p in result.pages])
    print("pass two, home requests:", [r.url for r in result.capture.requests] if result.capture else None)
    for visit in result.visits:
        print(
            f"visited {visit.url.removeprefix(HOME)} ({visit.origin}):",
            [r.url for r in visit.capture.requests],
        )
    print(f"browser time used: {clock.now:.0f}s of 60s")
    print("requests made, in order:", len(fetcher.fetched))


if __name__ == "__main__":
    main()
