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
