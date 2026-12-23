"""Link discovery from the full HTML page."""

from urllib.parse import urljoin

from lxml import html as lxml_html

IGNORED_PREFIXES = ("mailto:", "javascript:", "tel:", "data:", "#")


def extract_links(page_html: str, page_url: str) -> tuple[str, list[str]]:
    """Return the base URL for the page and the raw href values found in it."""
    try:
        tree = lxml_html.fromstring(page_html)
    except (ValueError, lxml_html.etree.ParserError):
        return page_url, []
    base = page_url
    base_href = tree.xpath("//base/@href")
    if base_href:
        base = urljoin(page_url, base_href[0].strip())
    hrefs = [
        href.strip()
        for href in tree.xpath("//a/@href | //area/@href")
        if href.strip() and not href.strip().lower().startswith(IGNORED_PREFIXES)
    ]
    return base, hrefs
