"""Merge repeated groups for the same user-agent in a robots.txt before parsing it.

The standard library's ``RobotFileParser``, in the Python versions this was
written against, reads only the **first** group of each user-agent and
ignores the rest, and lets the first matching line win. A real site had a ``User-agent: *``
group with ``Allow:`` near the top and, dozens of lines below, another
``User-agent: *`` with ``Disallow: /``. The parser read the first one,
concluded "allowed", and the crawler visited a site that had asked not to be
crawled.

That is not a data false positive, it is a permission false positive, and it
is the one error with no excuse afterwards. RFC 9309 (section 2.2.1) says to
**merge** the records of the same product, which is what Google does. This
module merges the text and hands it to ``RobotFileParser`` instead of writing
a matcher: the longest-match precedence between ``Allow`` and ``Disallow`` is
subtle, and the library already implements it. What it gets wrong is only the
grouping and the order.

Pure function over text: it fetches nothing.
"""

from __future__ import annotations

_RULE_FIELDS = ("allow", "disallow", "crawl-delay", "request-rate")
"""Fields that belong to a group. ``Sitemap`` and the like are global and pass through."""


def merge_groups(text: str) -> list[str]:
    """The robots.txt lines with one group per user-agent and all its rules combined.

    Keeps the lines that belong to no group (``Sitemap``) and puts the rules in
    the order that makes the library's first-match equal RFC 9309's longest-match.
    """
    rules_by_agent: dict[str, list[tuple[str, str]]] = {}
    original_names: dict[str, str] = {}
    loose: list[str] = []
    group_agents: list[str] = []
    just_read_agent = False

    for line in text.splitlines():
        content = line.split("#", 1)[0].strip()
        if not content or ":" not in content:
            continue
        name, _, value = content.partition(":")
        name = name.strip().casefold()
        value = value.strip()

        if name == "user-agent":
            # A new group starts only when the previous line was not another User-agent:
            # consecutive agents share the rules that follow.
            if not just_read_agent:
                group_agents = []
            key = value.casefold()
            original_names.setdefault(key, value)
            rules_by_agent.setdefault(key, [])
            group_agents.append(key)
            just_read_agent = True
            continue

        just_read_agent = False
        if name not in _RULE_FIELDS:
            loose.append(content)
            continue
        for key in group_agents:
            rules_by_agent[key].append((name, value))

    lines = list(loose)
    for key, rules in rules_by_agent.items():
        lines.append(f"User-agent: {original_names[key]}")
        lines.extend(_longest_match_first(rules))
    return lines


def _longest_match_first(rules: list[tuple[str, str]]) -> list[str]:
    """Order rules so the library reaches the RFC verdict.

    ``RobotFileParser`` lets the **first** matching rule win; RFC 9309 (section
    2.2.2) lets the **longest** path win, with ``Allow`` winning ties. Putting
    the longest first makes the first match the longest match. Without this the
    verdict depended on line order: an empty ``Allow:`` (matches everything)
    before ``Disallow: /`` allowed the whole site.
    """
    ordered = sorted(rules, key=lambda r: (-len(r[1]), r[0] != "allow"))
    return [f"{field.title()}: {value}" for field, value in ordered]
