"""Findings from crawling a MkDocs site and a JavaScript-only page."""

from pathlib import Path

from site2md.convert import to_markdown
from site2md.crawler import Config, run
from site2md.urls import is_non_html
from tests.site import FILLER, make_transport

MKDOCS = f"""<html><head><title>Install</title></head><body><main>
<h1 id="install">Install<a class="headerlink" href="#install">¶</a></h1>
<h2 id="installing-uv"><a href="#installing-uv">Installing uv</a></h2>
<p>{FILLER}</p><p>Use <code>curl</code> to download the script:</p>
<div class="highlight"><pre><span></span><code><a id="__codelineno-0-1" name="__codelineno-0-1"
href="#__codelineno-0-1"></a><span class="gp">$ </span>curl -LsSf https://ex.com/install.sh
</code></pre></div><p>{FILLER}</p></main></body></html>"""


def test_mkdocs_code_blocks_are_kept() -> None:
    doc = to_markdown(MKDOCS, "https://ex.com/install/")
    assert doc is not None
    assert "```" in doc.body
    assert "curl -LsSf https://ex.com/install.sh" in doc.body


def test_headings_that_only_link_to_themselves_become_plain_text() -> None:
    doc = to_markdown(MKDOCS, "https://ex.com/install/")
    assert doc is not None
    assert "## Installing uv" in doc.body
    assert "](#installing-uv)" not in doc.body and "#installing-uv)" not in doc.body


def test_cloudflare_utility_paths_are_not_crawled() -> None:
    assert is_non_html("https://ex.com/cdn-cgi/l/email-protection")
    assert not is_non_html("https://ex.com/docs/cdn-cgi-guide")


JS_PAGE = (
    "<html><head><title>Quotes</title></head><body><nav>Login</nav><p>Next →</p></body></html>"
)


def test_pages_with_almost_no_text_are_flagged(tmp_path: Path) -> None:
    pages = {
        "/": f"<html><body><main><h1>Home</h1><p>{FILLER} <a href='/js'>quotes</a>.</p>"
        "</main></body></html>",
        "/js": JS_PAGE,
    }
    summary = run(
        Config(start_url="https://ex.com/", output=tmp_path, delay=0), make_transport(pages)
    )
    assert summary.thin == ["https://ex.com/js"]
    assert any("JavaScript" in notice for notice in summary.notices)
    assert "https://ex.com/js" in (tmp_path / "_report.md").read_text()


SPHINX_PAGE = """<html><head><title>x</title></head><body><main>
<h1>Vulnerability Disclosure<a class="headerlink" href="#vulnerability-disclosure"
 title="Link to this heading">¶</a></h1>
<p>Requests is an elegant and simple HTTP library for Python, built for human beings.
It lets you send HTTP requests very easily without manual work on query strings.</p>
<dl class="py function"><dt id="requests.request"><code>requests.request(method, url)</code>
<a class="headerlink" href="#requests.request" title="Link to this definition">¶</a></dt>
<dd><p>Constructs and sends a Request object to the server and returns the Response.</p></dd>
</dl></main></body></html>"""


def test_sphinx_headerlinks_are_dropped():
    doc = to_markdown(SPHINX_PAGE, "https://docs.example/vuln/")
    assert doc is not None
    assert "¶" not in doc.body
    assert "¶" not in doc.title
    assert "requests.request" in doc.body


DOCUSAURUS_PAGE = """<html><head><title>Tabs</title></head><body><main><article>
<h1>Tabs</h1>
<p>Docusaurus provides a component to show the same example for several platforms at once.</p>
<h2 class="anchor" id="copy">Copying text<a href="#copy" class="hash-link"
 aria-label="Direct link to Copying text">\u200b</a></h2>
<p>The shortcut to copy text depends on the operating system that the reader is using.</p>
<div class="tabs-container"><ul role="tablist" class="tabs">
<li role="tab" aria-selected="true">Windows</li><li role="tab" aria-selected="false">macOS</li>
</ul><div class="margin-top--md">
<div role="tabpanel">Use Ctrl + C to copy.</div>
<div role="tabpanel" hidden>Use Command + C to copy.</div>
</div></div>
<p>Both shortcuts work in every browser and in most desktop applications as well.</p>
</article></main></body></html>"""


def test_docusaurus_heading_anchor_is_dropped():
    doc = to_markdown(DOCUSAURUS_PAGE, "https://docs.example/tabs")
    assert doc is not None
    assert "## Copying text\n" in doc.body + "\n"
    assert "](#" not in doc.body


def test_every_tab_panel_is_kept_with_its_label():
    doc = to_markdown(DOCUSAURUS_PAGE, "https://docs.example/tabs")
    assert doc is not None
    assert "**Windows:** Use Ctrl + C to copy." in doc.body
    assert "**macOS:** Use Command + C to copy." in doc.body
    assert "- Windows" not in doc.body
