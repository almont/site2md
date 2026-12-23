"""Main-content extraction and Markdown generation with trafilatura."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin

import lxml.html
import trafilatura

# Page-chrome elements that sit inside the main content and add only noise.
PRUNE_XPATH = [
    "//*[contains(concat(' ', normalize-space(@class), ' '), ' mw-editsection ')]",  # MediaWiki
    # Empty line anchors in code (MkDocs, Sphinx): with them the extraction drops the block.
    "//pre//a[not(normalize-space())]",
    # Sphinx "¶" permalinks after headings and API definitions.
    "//a[contains(concat(' ', normalize-space(@class), ' '), ' headerlink ')]",
    # Heading permalinks with no visible text (Docusaurus puts a zero-width space in them).
    "//*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6]"
    "//a[starts-with(@href, '#')][not(normalize-space(translate(., '\u200b', '')))]",
]


# "## [Title](#title)": a heading whose whole text links to its own anchor.
_SELF_LINKED_HEADING = re.compile(r"^(#{1,6}\s+)\[([^\]\n]+)\]\(([^)#\s]*)#[^)\s]*\)\s*$", re.M)


@dataclass
class Document:
    title: str
    body: str


def to_markdown(page_html: str, url: str) -> Document | None:
    """Extract the main content as Markdown; None when nothing useful was found."""
    body = trafilatura.extract(
        show_all_tabs(page_html),
        url=url,
        output_format="markdown",
        include_links=True,
        include_tables=True,
        include_images=False,
        include_comments=False,
        prune_xpath=PRUNE_XPATH,
    )
    if not body or not body.strip():
        return None
    body = _SELF_LINKED_HEADING.sub(
        lambda m: m.group(1) + m.group(2) if m.group(3) in ("", url) else m.group(0), body
    )
    body = restore_link_lists(body, page_html, url)
    body = link_card_items(body, page_html, url)
    metadata = trafilatura.extract_metadata(page_html, default_url=url)
    title = (metadata.title if metadata and metadata.title else "") or url
    # The title can come from an <h1> that still holds a Sphinx "¶" permalink.
    return Document(title=title.strip().removesuffix("¶").strip(), body=body.strip())


_BLOCKS = {"p", "div", "pre", "ul", "ol", "table", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"}


def show_all_tabs(page_html: str) -> str:
    """Unhide every tab panel and put its tab's label before it, so that the extraction,
    which drops hidden content, keeps all of them. The page is returned as is when it has
    no tabs."""
    if 'role="tablist"' not in page_html and "role='tablist'" not in page_html:
        return page_html
    try:
        tree = lxml.html.fromstring(page_html)
    except (ValueError, lxml.etree.ParserError):
        return page_html
    for tablist in tree.xpath("//*[@role='tablist']"):
        labels = [
            " ".join(tab.text_content().split()) for tab in tablist.xpath(".//*[@role='tab']")
        ]
        container = tablist.getparent()
        if container is None:
            continue
        found = container.xpath(".//*[@role='tabpanel']")
        # Panels of nested tab sets are handled with their own tablist.
        panels = [p for p in found if not any(a in found for a in p.iterancestors())]
        if not labels or len(panels) != len(labels):
            continue
        for label, panel in zip(labels, panels, strict=True):
            panel.attrib.pop("hidden", None)
            if not any(child.tag in _BLOCKS for child in panel.iter() if child is not panel):
                # Loose short text in a <div> is dropped by the extraction; a <p> is kept.
                panel.tag = "p"
                strong = lxml.html.Element("strong")
                strong.text, strong.tail = f"{label}:", " " + (panel.text or "").lstrip()
                panel.text = None
                panel.insert(0, strong)
            else:
                heading = lxml.html.fromstring("<p><strong></strong></p>")
                heading[0].text = f"{label}:"
                panel.addprevious(heading)
        tablist.drop_tree()
    return lxml.html.tostring(tree, encoding="unicode")


def render(doc: Document, source_url: str, fetched_at: datetime | None = None) -> str:
    """Render the Markdown file with a YAML front matter header."""
    when = (fetched_at or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    # JSON strings are valid YAML double-quoted scalars, so this escapes safely.
    header = f"---\ntitle: {json.dumps(doc.title, ensure_ascii=False)}\n"
    header += f"source_url: {source_url}\nfetched_at: {when}\n---\n\n"
    return header + doc.body + "\n"


# --- ADR 0004: link lists in sections the extraction left empty --------------------------

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_HTML_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_CHROME_XPATH = (
    "ancestor::*[self::nav or self::header or self::footer or self::aside or self::table "
    "or @role='navigation']"
)


def _plain(text: str) -> str:
    """Heading text without Markdown links, emphasis and extra spaces, case folded."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"[*_`]", "", text).split()).casefold()


def _inline(element: lxml.html.HtmlElement, base: str) -> str:
    """One list item as Markdown text, with links kept and nested lists left out."""
    out = [element.text or ""]
    for child in element:
        if child.tag in ("ul", "ol"):
            pass
        elif child.tag == "a" and child.get("href"):
            label = " ".join(child.text_content().split())
            href = urljoin(base, child.get("href"))
            web = href.lower().startswith(("http://", "https://"))
            out.append(f"[{label}]({href})" if label and web else label)
        elif not isinstance(child.tag, str):  # comments, processing instructions
            pass
        else:
            out.append(_inline(child, base))
        out.append(child.tail or "")
    return "".join(out)


def _section_lists(page_html: str, base: str) -> dict[str, list[list[str]]]:
    """Heading text -> for each section with that title, in page order, the Markdown items
    of its linked lists."""
    try:
        tree = lxml.html.fromstring(page_html)
    except (ValueError, lxml.etree.ParserError):
        return {}
    for edit in tree.xpath(PRUNE_XPATH[0]):
        edit.drop_tree()
    sections: dict[str, list[list[str]]] = {}
    current: list[str] | None = None
    for element in tree.iter(*_HTML_HEADINGS, "ul", "ol"):
        if element.tag in _HTML_HEADINGS:
            current = []
            sections.setdefault(_plain(element.text_content()), []).append(current)
            continue
        if (
            current is None
            or element.xpath(_CHROME_XPATH)
            or element.xpath("ancestor::ul|ancestor::ol")
        ):
            continue
        items = [
            " ".join(_inline(item, base).split())
            for item in element.findall("li")
            if item.xpath(".//a[@href]")
        ]
        current.extend(f"- {item}" for item in items if item)
    return sections


def restore_link_lists(markdown: str, page_html: str, url: str) -> str:
    """Fill each section left with only its heading with the link lists of that section."""
    lines = markdown.split("\n")
    headings = [i for i, line in enumerate(lines) if _MD_HEADING.match(line)]
    empty = [
        i
        for n, i in enumerate(headings)
        if not "".join(lines[i + 1 : headings[n + 1] if n + 1 < len(headings) else None]).strip()
    ]
    if not empty:
        return markdown
    lists = _section_lists(page_html, url)
    inserts = []
    for i in headings:  # the n-th section with a title matches the n-th one in the page
        occurrences = lists.get(_plain(_MD_HEADING.match(lines[i]).group(2)))
        items = occurrences.pop(0) if occurrences else None
        if i in empty and items:
            inserts.append((i, items))
    for i, items in reversed(inserts):
        lines[i + 1 : i + 1] = ["", *items]
    return "\n".join(lines)


# --- Card lists: items whose single link wraps block content ------------------------------

# A bullet whose text the extraction moved to the next, indented line.
_SPLIT_ITEM = re.compile(r"^([-*+]) *\n[ \t]+(?=\S)", re.M)
_BULLET = re.compile(r"^([-*+]) (?!.*\]\()(.+)$")


def _card_links(page_html: str, base: str) -> dict[str, str]:
    """Plain item text -> link target, for list items holding exactly one web link."""
    try:
        tree = lxml.html.fromstring(page_html)
    except (ValueError, lxml.etree.ParserError):
        return {}
    cards: dict[str, str] = {}
    for item in tree.iter("li"):
        links = item.xpath(".//a[@href]")
        if len(links) != 1 or item.xpath(_CHROME_XPATH) or item.xpath(".//ul|.//ol"):
            continue
        href = urljoin(base, links[0].get("href"))
        if href.lower().startswith(("http://", "https://")):
            cards.setdefault(_plain(item.text_content()), href)
    return cards


def link_card_items(markdown: str, page_html: str, url: str) -> str:
    """Give back its link to each bullet that lost it because the link wrapped a card."""
    markdown = _SPLIT_ITEM.sub(r"\1 ", markdown)
    cards: dict[str, str] | None = None
    lines = markdown.split("\n")
    for n, line in enumerate(lines):
        match = _BULLET.match(line)
        if not match:
            continue
        if cards is None:
            cards = _card_links(page_html, url)
        href = cards.get(_plain(match.group(2).replace("\\[", "[").replace("\\]", "]")))
        if href:
            label = " ".join(match.group(2).split())
            label = re.sub(r"(?<!\\)([\[\]])", r"\\\1", label)
            lines[n] = f"{match.group(1)} [{label}]({href})"
    return "\n".join(lines)
