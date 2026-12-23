"""Main-content extraction and Markdown generation with trafilatura."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

import trafilatura

# Page-chrome elements that sit inside the main content and add only noise.
PRUNE_XPATH = [
    "//*[contains(concat(' ', normalize-space(@class), ' '), ' mw-editsection ')]",  # MediaWiki
]


@dataclass
class Document:
    title: str
    body: str


def to_markdown(page_html: str, url: str) -> Document | None:
    """Extract the main content as Markdown; None when nothing useful was found."""
    body = trafilatura.extract(
        page_html,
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
    metadata = trafilatura.extract_metadata(page_html, default_url=url)
    title = (metadata.title if metadata and metadata.title else "") or url
    return Document(title=title.strip(), body=body.strip())


def render(doc: Document, source_url: str, fetched_at: datetime | None = None) -> str:
    """Render the Markdown file with a YAML front matter header."""
    when = (fetched_at or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    # JSON strings are valid YAML double-quoted scalars, so this escapes safely.
    header = f"---\ntitle: {json.dumps(doc.title, ensure_ascii=False)}\n"
    header += f"source_url: {source_url}\nfetched_at: {when}\n---\n\n"
    return header + doc.body + "\n"
