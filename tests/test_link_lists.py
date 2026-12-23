"""ADR 0004: link lists restored in emptied sections; dangling links repaired after a crawl."""

from pathlib import Path

import httpx

from site2md.convert import link_card_items, restore_link_lists, to_markdown
from site2md.crawler import Config, run
from tests.site import FILLER, make_transport

ARTICLE = f"""<html><head><title>Saga</title></head><body>
<nav><ul><li><a href='/menu'>Menu item</a></li></ul></nav>
<main><h1>Saga</h1><p>{FILLER}</p>
<h2>History<span class='mw-editsection'>[edit]</span></h2><p>{FILLER}</p>
<h2>See also</h2>
<ul><li><a href='/films'>List of films</a> (1977)</li><li><a href='/chars'>Characters</a></li></ul>
<h2>Notes</h2><p>{FILLER}</p></main>
<footer><ul><li><a href='/about'>About</a></li></ul></footer></body></html>"""


def test_link_list_in_an_emptied_section_comes_back() -> None:
    doc = to_markdown(ARTICLE, "https://ex.com/saga")
    assert doc is not None
    section = doc.body.split("See also", 1)[1].split("Notes", 1)[0]
    assert "- [List of films](https://ex.com/films) (1977)" in section
    assert "- [Characters](https://ex.com/chars)" in section


def test_menus_and_footers_do_not_come_back() -> None:
    doc = to_markdown(ARTICLE, "https://ex.com/saga")
    assert doc is not None
    assert "Menu item" not in doc.body and "About" not in doc.body


def test_sections_with_content_are_untouched() -> None:
    md = "## History\n\nText.\n\n## Notes\n\nMore."
    assert restore_link_lists(md, ARTICLE, "https://ex.com/saga") == md


PAGES = {
    "/": f"<html><body><main><h1>Home</h1><p>{FILLER} Read <a href='/gone'>the gone page</a>"
    f" and <a href='/later'>the later page</a>.</p></main></body></html>",
    "/gone": lambda r: httpx.Response(404),
    "/later": f"<html><body><main><h1>Later</h1><p>{FILLER}</p></main></body></html>",
}


def crawl(out: Path, **kw):
    run(Config(start_url="https://ex.com/", output=out, delay=0, **kw), make_transport(PAGES))


def test_links_to_pages_without_a_file_point_to_the_web(tmp_path: Path) -> None:
    crawl(tmp_path, max_pages=1)
    home = (tmp_path / "ex.com" / "index.md").read_text()
    assert "](https://ex.com/later)" in home  # still pending: no file yet
    assert "](later.md)" not in home


def test_links_become_local_once_the_file_exists(tmp_path: Path) -> None:
    crawl(tmp_path, max_pages=1)
    crawl(tmp_path)
    home = (tmp_path / "ex.com" / "index.md").read_text()
    assert "](later.md)" in home
    assert "](https://ex.com/gone)" in home  # 404: never gets a file


def test_sections_with_the_same_title_keep_their_own_lists() -> None:
    page = (
        "<h2>See also</h2><ul><li><a href='/a'>A</a></li></ul><h2>Notes</h2><p>x</p>"
        "<h2>See also</h2><ul><li><a href='/b'>B</a></li></ul>"
    )
    md = restore_link_lists("## See also\n\n## Notes\n\nx\n\n## See also", page, "https://ex.com/")
    first, second = md.split("## Notes")
    assert "/a)" in first and "/b)" not in first
    assert "/b)" in second and "/a)" not in second


def test_non_web_links_in_restored_lists_keep_only_their_text() -> None:
    page = (
        "<h2>See also</h2><ul><li><a href='javascript:x()'>Run</a> and <a href='/a'>A</a></li></ul>"
    )
    md = restore_link_lists("## See also", page, "https://ex.com/")
    assert "- Run and [A](https://ex.com/a)" in md
    assert "javascript" not in md


CARD_PAGE = """<html><body><main><section><h1>News</h1><ul class="demais-noticias">
<li class="noticia"><a href="/news/2026/roraima">
  <div class="imagem-16-9"><img src="/news/2026/roraima/image.jpg"></div>
  <div class="caixa-texto-noticia"><!-- tema -->
    <div class="data-noticia">23/12/2026 15:00</div>
    <p class="chapeu">POVO YANOMAMI</p>
    <p class="titulo-noticia">Government keeps [the] office in Roraima</p></div></a></li>
<li class="noticia"><a href="/news/2026/a">Two</a> <a href="/news/2026/b">links</a></li>
</ul></section>
<nav><ul><li><a href="/menu">Menu item</a></li></ul></nav></main></body></html>"""

# What the extraction gives for a long page of such cards: the link is gone and the item
# text starts on its own indented line.
CARD_MARKDOWN = """# News

- 
                    23/12/2026 15:00 POVO YANOMAMI Government keeps [the] office in Roraima
- Two links
- Menu item
- Plain item"""


def test_card_list_items_get_their_link_back():
    assert link_card_items(CARD_MARKDOWN, CARD_PAGE, "https://news.example/news") == (
        "# News\n\n"
        "- [23/12/2026 15:00 POVO YANOMAMI Government keeps \\[the\\] office in Roraima]"
        "(https://news.example/news/2026/roraima)\n"
        "- Two links\n"
        "- Menu item\n"
        "- Plain item"
    )
