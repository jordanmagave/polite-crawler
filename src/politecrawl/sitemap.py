"""Read ``sitemap.xml`` without an XML parser: regex over ``<loc>``, bounded.

An XML parser on untrusted input invites entity expansion; the crawler only
needs the URLs.
"""

from __future__ import annotations

import re

_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)\s*(?:\]\]>)?\s*</loc>", re.IGNORECASE)
_INDEX = re.compile(r"<sitemapindex[\s>]", re.IGNORECASE)
MAX_URLS = 5_000


def urls_in_sitemap(xml: str) -> list[str]:
    return [m.group(1).replace("&amp;", "&") for m in _LOC.finditer(xml)][:MAX_URLS]


def is_sitemap_index(xml: str) -> bool:
    return bool(_INDEX.search(xml))


def child_sitemaps(index: str) -> list[str]:
    """Children of an index, page sitemaps first (``page``/``post`` before images or videos)."""
    children = urls_in_sitemap(index)
    return sorted(children, key=lambda url: 0 if re.search(r"page|post", url, re.IGNORECASE) else 1)
