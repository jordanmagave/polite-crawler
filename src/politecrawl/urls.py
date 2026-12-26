"""URL helpers. Pure functions, no I/O."""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, urlsplit

_IGNORED_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp",
    ".zip", ".doc", ".docx", ".xls", ".xlsx", ".mp4", ".mp3",
)  # fmt: skip
_IGNORED_SCHEMES = ("mailto:", "tel:", "javascript:", "whatsapp:", "sms:", "callto:")


def host_of(url: str) -> str | None:
    """The host without ``www.``, so ``www`` and the apex count as the same site."""
    host = urlparse(url).hostname
    return None if host is None else host.removeprefix("www.")


def page_url(base: str, href: str | None, base_host: str | None) -> str | None:
    """Resolve ``href`` to a page URL on the same host, or ``None`` if it is not one."""
    if href is None:
        return None
    clean = href.strip()
    if not clean or clean.startswith("#") or clean.lower().startswith(_IGNORED_SCHEMES):
        return None
    url = urljoin(base, clean).split("#")[0]
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or host_of(url) != base_host:
        return None
    path = parts.path.rstrip("/")
    if not path or path.lower().endswith(_IGNORED_EXTENSIONS):
        return None
    return url


class _Anchors(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def links(html: str) -> list[str]:
    """Every ``<a href>`` in document order. Malformed HTML is fine."""
    parser = _Anchors()
    parser.feed(html)
    parser.close()
    return parser.hrefs


_BOUNDARIES = ("&", "/", "?")
_MIN_AFTER_HOST = 12


def shorten_url(url: str, limit: int = 80) -> str:
    """Shorten a URL for a message without losing what identifies the destination.

    The host is always kept whole. The cut falls on the last segment boundary
    (``&``, ``/`` or ``?``) that fits, so it never ends mid-token; with no
    boundary after 12 characters of path, it cuts by length. Evidence keeps the
    full URL: this is only for prose.
    """
    no_fragment = url.split("#")[0]
    if len(no_fragment) <= limit:
        return no_fragment
    parts = urlsplit(no_fragment)
    base = f"{parts.scheme}://{parts.netloc}"
    rest = no_fragment[len(base) :]
    if not rest:
        return base
    room = max(limit - len(base), _MIN_AFTER_HOST)
    cut = rest[:room]
    if rest[room : room + 1] in _BOUNDARIES:
        return base + cut.rstrip("/?&") + "…"
    boundary = max(cut.rfind(b) for b in _BOUNDARIES)
    if boundary >= _MIN_AFTER_HOST:
        cut = cut[:boundary]
    return base + cut.rstrip("/?&") + "…"
