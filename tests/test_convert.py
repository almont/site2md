from site2md.convert import to_markdown

FILLER = " ".join(["This paragraph carries enough real prose for the extractor."] * 4)


def test_mediawiki_edit_section_links_are_removed() -> None:
    html = f"""<html><head><title>T</title></head><body><main>
    <h1>Article</h1><p>{FILLER}</p>
    <h2><span class="mw-headline">History</span><span class="mw-editsection">
      <span class="mw-editsection-bracket">[</span>
      <a href="/w/index.php?title=A&veaction=edit&section=1">editar</a> |
      <a href="/w/index.php?title=A&action=edit&section=1">editar código</a>
      <span class="mw-editsection-bracket">]</span></span></h2>
    <p>{FILLER}</p></main></body></html>"""
    doc = to_markdown(html, "https://ex.com/wiki/A")
    assert doc is not None
    assert "History" in doc.body
    assert "editar" not in doc.body
    assert "action=edit" not in doc.body
