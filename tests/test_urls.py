import pytest

from site2md.urls import Scope, is_non_html, normalize, url_to_path


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTPS://Ex.COM:443/a#frag", "https://ex.com/a"),
        ("http://ex.com:8080", "http://ex.com:8080/"),
        ("https://ex.com/p?b=2&a=1&utm_source=x&fbclid=y", "https://ex.com/p?a=1&b=2"),
        ("mailto:a@b.c", None),
        ("ftp://ex.com/f", None),
    ],
)
def test_normalize(raw: str, expected: str | None) -> None:
    assert normalize(raw) == expected


def test_normalize_resolves_relative_urls() -> None:
    assert normalize("../b?x=1", "https://ex.com/docs/a/") == "https://ex.com/docs/b?x=1"


def test_scope_same_host_only_and_unifies_scheme() -> None:
    scope = Scope("https://ex.com/start")
    assert scope.normalize("http://ex.com/x") == "https://ex.com/x"
    assert scope.contains("https://ex.com/x")
    assert not scope.contains("https://docs.ex.com/x")
    assert not scope.contains("https://other.com/")


def test_scope_rejects_invalid_start_url() -> None:
    with pytest.raises(ValueError):
        Scope("not a url")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://ex.com/", "ex.com/index.md"),
        ("https://ex.com/docs/", "ex.com/docs/index.md"),
        ("https://ex.com/docs", "ex.com/docs.md"),
        ("https://ex.com/a/page.html", "ex.com/a/page.md"),
        ("https://ex.com/a%20b/c:d", "ex.com/a b/c_d.md"),
        ("https://ex.com:8080/x", "ex.com_8080/x.md"),
    ],
)
def test_url_to_path(url: str, expected: str) -> None:
    assert url_to_path(url) == expected


def test_url_to_path_query_gets_hash_suffix() -> None:
    a = url_to_path("https://ex.com/list?page=2")
    b = url_to_path("https://ex.com/list?page=3")
    assert a.startswith("ex.com/list__q-") and a.endswith(".md")
    assert a != b


def test_trailing_slash_and_file_do_not_collide() -> None:
    assert url_to_path("https://ex.com/a") != url_to_path("https://ex.com/a/")


@pytest.mark.parametrize(
    ("url", "expected"),
    [("https://ex.com/f.PDF", True), ("https://ex.com/i.png", True), ("https://ex.com/p", False)],
)
def test_is_non_html(url: str, expected: bool) -> None:
    assert is_non_html(url) is expected


@pytest.mark.parametrize(
    "url",
    ["https://h.com/..%2f..%2fetc", "https://h.com/a/%2e%2e/%2e%2e/x", "https://h.com/%2fabs"],
)
def test_url_to_path_never_escapes_host_folder(url: str) -> None:
    parts = url_to_path(url).split("/")
    assert parts[0] == "h.com"
    assert ".." not in parts and "" not in parts


def test_url_to_path_shortens_long_segments() -> None:
    path = url_to_path("https://h.com/" + "a" * 300 + "/" + "é" * 200)
    assert all(len(seg.encode()) <= 200 for seg in path.split("/"))
    assert path != url_to_path("https://h.com/" + "a" * 301 + "/" + "é" * 200)
