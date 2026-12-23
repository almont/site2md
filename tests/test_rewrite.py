from site2md.rewrite import rewrite_links

PATHS = {
    "https://ex.com/a%20b": "ex.com/a b#1.md",
    "https://ex.com/wiki/Foo_(bar)": "ex.com/wiki/Foo_(bar).md",
}


def test_rewritten_targets_are_url_encoded() -> None:
    out = rewrite_links("[x](https://ex.com/a%20b)", "ex.com/index.md", PATHS.get)
    assert out == "[x](a%20b%231.md)"


def test_targets_with_parentheses_are_rewritten() -> None:
    out = rewrite_links("[x](https://ex.com/wiki/Foo_(bar))", "ex.com/index.md", PATHS.get)
    assert out == "[x](wiki/Foo_%28bar%29.md)"


def test_images_and_unknown_links_are_untouched() -> None:
    md = "![i](https://ex.com/a%20b) [y](https://other.com/)"
    assert rewrite_links(md, "ex.com/index.md", PATHS.get) == md


def test_link_text_with_escaped_brackets_is_rewritten() -> None:
    paths = {"https://ex.com/other": "ex.com/other.md"}
    out = rewrite_links(r"[\[1\]](https://ex.com/other#c1)", "ex.com/index.md", paths.get)
    assert out == r"[\[1\]](other.md#c1)"


def test_link_to_same_page_becomes_bare_anchor() -> None:
    paths = {"https://ex.com/wiki/Star_Wars": "ex.com/wiki/Star_Wars.md"}
    md = r"Fact<sup>[\[1\]](https://ex.com/wiki/Star_Wars#cite_note-1)</sup>"
    out = rewrite_links(md, "ex.com/wiki/Star_Wars.md", paths.get)
    assert out == r"Fact<sup>[\[1\]](#cite_note-1)</sup>"


def test_mediawiki_red_links_become_plain_text() -> None:
    md = "See [Chris K](https://ex.com/wiki/Chris_K?action=edit&redlink=1) here."
    assert rewrite_links(md, "ex.com/index.md", PATHS.get) == "See Chris K here."


def test_angle_bracket_targets_with_unbalanced_parentheses_are_handled() -> None:
    md = "*[Vulture](<https://ex.com/wiki/Vulture_(website?action=edit&redlink=1>)*"
    assert rewrite_links(md, "ex.com/index.md", PATHS.get) == "*Vulture*"
    paths = {"https://ex.com/wiki/A_(b": "ex.com/wiki/A_(b.md"}
    out = rewrite_links("[a](<https://ex.com/wiki/A_(b>)", "ex.com/index.md", paths.get)
    assert out == "[a](wiki/A_%28b.md)"
