"""Crawl one real domain, static pass only, and print what was gathered.

    POLITECRAWL_CONTACT=you@example.com uv run python -m politecrawl.cli example.com

Refuses to run without a contact for the User-Agent.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from politecrawl.collect import collect_static
from politecrawl.fetcher import ContactNotConfiguredError, create_fetcher


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m politecrawl.cli")
    parser.add_argument("domain")
    args = parser.parse_args(argv)
    try:
        fetcher = create_fetcher()
    except ContactNotConfiguredError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    result = collect_static(args.domain, fetcher)
    summary = {
        "domain": result.domain,
        "failure": result.failure,
        "pages": [{"url": p.url, "bytes": len(p.html)} for p in result.pages],
    }
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return 1 if result.failure else 0


if __name__ == "__main__":
    raise SystemExit(main())
