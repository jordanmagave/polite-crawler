# Polite Crawler

[![CI](https://github.com/jordanmagave/polite-crawler/actions/workflows/ci.yml/badge.svg)](https://github.com/jordanmagave/polite-crawler/actions/workflows/ci.yml)
[![Checked with mypy](https://www.mypy-lang.org/static/mypy_badge.svg)](https://mypy-lang.org/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue)](https://www.python.org/)

A two-pass website crawler built to visit other people's sites without
abusing them: robots.txt read the way RFC 9309 says, an honest User-Agent it
refuses to run without, a pause between requests, a hard time budget per
domain, and a browser pass that lets tracking tags run but never lets a single
analytics or ad beacon leave the machine.

**This repository is the collection layer of a private tool** that audits, from
the outside, how small and mid-sized businesses measure their websites (tag
setup, lead forms, conversion tracking), and feeds an outbound cadence with
one concrete finding per prospect. The crawler is here. The defect catalog and
the detection rules that turn a collection into findings are not, by design.

```bash
uv sync
uv run python -m politecrawl.demo   # both passes over a fake site, no network
./scripts/check.sh                   # ruff -> ruff format -> mypy --strict -> pytest

# one real domain, static pass only (refuses to start without a contact)
POLITECRAWL_CONTACT=you@example.com uv run python -m politecrawl.cli example.com
```

---

## The problem

An audit that cites what it saw on a prospect's site is only defensible if
the visit itself was. Three things can go wrong, and each one ends the
conversation before it starts:

1. **Crawling a site that asked not to be crawled.** A real robots.txt had a
   `User-agent: *` group with `Allow:` near the top and, much further down,
   a second `User-agent: *` group with `Disallow: /`. The standard parser read
   only the first group and said "allowed".
2. **Polluting the prospect's own data.** Loading a page in a real browser
   fires its Meta pixel and Google tags. A robot visit would land in their ad
   account as a page view, or worse, as a lead on a thank-you page.
3. **Mistaking "could not check" for "nothing there".** A page that timed out
   in the browser looks exactly like a page with no tags, unless the code
   refuses to confuse the two.

## How a domain is collected

```mermaid
flowchart TD
    D[domain] --> R{robots.txt<br/>allows?}
    R -- no / unreadable --> F[failure with a specific reason]
    R -- yes --> H[pass 1: home + up to 3 obvious pages<br/>contact first]
    H --> G{tag snippets<br/>in the HTML?}
    G -- no --> C[collection: static only]
    G -- yes --> S[sitemap.xml + caller's finder<br/>pick candidate pages]
    S --> B[pass 2: browser, one 60 s budget<br/>home capped at 35 s, then up to 2 candidates]
    B --> C2[collection: pages + network captures]
```

The output is a `Collection`: the static pages, the network capture of the
home, the candidate pages visited and every failure, each with its reason.
What a downstream analysis concludes from it is outside this repository.

## Design decisions

**robots.txt per RFC 9309, without writing a matcher.** Repeated groups for
the same agent are merged and the rules reordered longest-path-first (with
`Allow` winning ties) before the text reaches `RobotFileParser`. The library
keeps doing the subtle part, path matching; the merge fixes the grouping and
the first-match order. A robots.txt that answers 401, 403 or 5xx means "do
not crawl": when in doubt, do not.

**No contact, no network.** The User-Agent is `PoliteCrawl/1.0 (+contact)`
and the fetcher raises before any request when the contact is missing. The
browser reuses the same User-Agent and the same robots check, never
`HeadlessChrome`.

**A strict abort policy in the browser.** Only the main document, scripts,
stylesheets and fonts load. Images, XHR, fetch, pings, beacons and iframes are
recorded and cancelled before they leave, and known collection endpoints are
cancelled whatever their resource type, because some ad platforms send their
conversion beacon as a `<script>`. The rule is a pure function, tested in the
ordinary suite, not only where Chromium is available.

**Budgets that protect the valuable part.** One 60 second budget per domain,
with a hard cut. The home gets its own 35 second cap, because a home that
never fires `load` used to consume everything and leave no time for the
candidate pages, which held the most valuable evidence. A candidate is first
fetched statically: a 404, a robots block or a redirect elsewhere costs no
browser time.

**Specific failure reasons.** "Robots disallows", "robots unreadable",
"expired certificate", "DNS does not resolve" and "no connection" call for
different actions, so they are never collapsed into "did not answer". An
expired certificate gets one more check: if plain http redirects to another
host that answers, the domain is reported as *legacy*, because telling someone
their site is down when it moved is wrong at the first click.

**A budget overrun is not a capture.** A partial capture would read as
"nothing fired". The browser returns `None` and the collection records why.

**Small scope on purpose.** At most three internal pages, chosen from a fixed
priority list, and two candidate pages. Crawling a whole blog spends someone
else's bandwidth and adds no signal.

## Architecture

```
src/politecrawl/
├── models.py     # Page, Request, NetworkCapture, Collection, failure reasons
├── ports.py      # PageFetcher and PageBrowser protocols
├── robots.py     # RFC 9309 group merge and longest-match ordering
├── fetcher.py    # httpx fetcher: robots, pause, contact, reasons, legacy domains
├── browser.py    # Playwright browser: abort policy, budget, fresh context per domain
├── collect.py    # the two passes, internal page choice, sitemap, budgets
├── sitemap.py    # bounded <loc> extraction, index children on the same host
├── urls.py       # same-host page URLs, link extraction, URL shortening
├── fakes.py      # in-memory fetcher, browser and clock
├── cli.py        # static pass against one real domain
└── demo.py
```

## Stack

Python 3.13, httpx, Playwright (optional extra, Chromium in a container),
pytest with `httpx.MockTransport`, mypy in strict mode, Ruff, uv, GitHub
Actions. In production also Docker, Supabase for the audit runs and the Attio
API for publishing findings to the CRM.

## Tests

72 tests, no network. They cover the robots.txt merge and precedence, every
fetcher branch over a mock transport (pauses, robots once per origin,
unreadable robots, content types, resource size, failure classification,
legacy domain probe), the browser abort policy, the static pass, the budget
split, candidate redirects, browser failure isolation and sitemap indexes.

## What was left out

The production tool also has the defect catalog, the detectors that read a
collection (forms, click IDs, consent, pixels, thank-you pages, chat links,
duplicates), the confidence model that decides what may be cited, the batch
runner with its gate for the browser pass, the audit database, the report and
the CRM publisher. The detectors and the catalog are the product; they stay
private.
