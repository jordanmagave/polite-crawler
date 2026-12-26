import pytest

from politecrawl.sitemap import MAX_URLS, child_sitemaps, is_sitemap_index, urls_in_sitemap
from politecrawl.urls import host_of, links, page_url, shorten_url

BASE = "https://www.site.test/"


def test_host_of_drops_www() -> None:
    assert host_of("https://www.site.test/x") == "site.test"
    assert host_of("not a url") is None


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("/contact", "https://www.site.test/contact"),
        ("https://site.test/about#team", "https://site.test/about"),
        ("contact/", "https://www.site.test/contact/"),
        ("#top", None),
        ("mailto:a@site.test", None),
        ("javascript:void(0)", None),
        ("https://other.test/contact", None),
        ("/brochure.PDF", None),
        ("/", None),
        ("ftp://site.test/x", None),
        (None, None),
    ],
)
def test_page_url(href: str | None, expected: str | None) -> None:
    assert page_url(BASE, href, "site.test") == expected


def test_links_survive_malformed_html() -> None:
    assert links('<a href="/a">x<a href=/b><div><a name="n"><a href="">') == ["/a", "/b"]


def test_shorten_keeps_short_urls_and_drops_fragments() -> None:
    assert shorten_url("https://s.test/a#b") == "https://s.test/a"


def test_shorten_cuts_on_a_boundary_and_keeps_the_host() -> None:
    url = "https://api.chat.test/send?phone=5511999999999&text=" + "x" * 100

    short = shorten_url(url)

    assert short.startswith("https://api.chat.test/send?phone=5511999999999")
    assert short.endswith("…")
    assert len(short) <= 81


def test_shorten_cuts_by_length_without_a_boundary() -> None:
    short = shorten_url("https://s.test/" + "t" * 200, limit=40)

    assert short == "https://s.test/" + "t" * 25 + "…"


def test_shorten_with_only_a_host() -> None:
    host = "https://" + "a" * 90 + ".test"

    assert shorten_url(host) == host


SITEMAP = """<urlset><url><loc> https://s.test/a?x=1&amp;y=2 </loc></url>
<url><LOC><![CDATA[https://s.test/b]]></LOC></url></urlset>"""


def test_urls_in_sitemap() -> None:
    assert urls_in_sitemap(SITEMAP) == ["https://s.test/a?x=1&y=2", "https://s.test/b"]
    assert is_sitemap_index(SITEMAP) is False


def test_sitemap_is_bounded() -> None:
    big = "".join(f"<loc>https://s.test/{i}</loc>" for i in range(MAX_URLS + 10))

    assert len(urls_in_sitemap(big)) == MAX_URLS


def test_index_children_put_page_sitemaps_first() -> None:
    index = "<sitemapindex><sitemap><loc>https://s.test/image-sitemap.xml</loc></sitemap>" + (
        "<sitemap><loc>https://s.test/page-sitemap.xml</loc></sitemap></sitemapindex>"
    )

    assert is_sitemap_index(index) is True
    assert child_sitemaps(index)[0] == "https://s.test/page-sitemap.xml"
