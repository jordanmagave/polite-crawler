from urllib.robotparser import RobotFileParser

from politecrawl.robots import merge_groups

UA = "PoliteCrawl/1.0 (+ops@example.test)"


def verdict(text: str, url: str, merged: bool = True) -> bool:
    rules = RobotFileParser()
    rules.parse(merge_groups(text) if merged else text.splitlines())
    return rules.can_fetch(UA, url)


SPLIT_GROUPS = """
User-agent: *
Allow: /blog/

Sitemap: https://site.test/sitemap.xml

# many lines later
User-agent: *
Disallow: /
"""


def test_merged_groups_honour_the_disallow() -> None:
    assert verdict(SPLIT_GROUPS, "https://site.test/contact") is False
    assert verdict(SPLIT_GROUPS, "https://site.test/blog/post") is True


def test_an_empty_allow_does_not_override_disallow_all() -> None:
    assert verdict("User-agent: *\nAllow:\nDisallow: /\n", "https://site.test/x") is False


def test_longest_match_wins_regardless_of_line_order() -> None:
    allow_first = "User-agent: *\nAllow:\nDisallow: /\n"
    disallow_first = "User-agent: *\nDisallow: /\nAllow:\n"

    assert verdict(allow_first, "https://site.test/x") is verdict(disallow_first, "https://site.test/x")


def test_allow_wins_a_tie() -> None:
    text = "User-agent: *\nDisallow: /a\nAllow: /a\n"

    assert verdict(text, "https://site.test/a") is True


def test_consecutive_agents_share_the_rules() -> None:
    lines = merge_groups("User-agent: a\nUser-agent: b\nDisallow: /x\n")

    assert lines == ["User-agent: a", "Disallow: /x", "User-agent: b", "Disallow: /x"]


def test_loose_lines_and_comments() -> None:
    lines = merge_groups("Sitemap: https://s.test/map.xml # main\nUser-agent: *\nDisallow: /p # private\n")

    assert lines[0] == "Sitemap: https://s.test/map.xml"
    assert "Disallow: /p" in lines


def test_agent_names_keep_their_first_spelling() -> None:
    assert merge_groups("User-agent: GoodBot\nDisallow: /\nUser-agent: goodbot\nAllow: /a\n")[0] == (
        "User-agent: GoodBot"
    )
