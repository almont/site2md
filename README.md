# site2md

Crawls a website locally and saves every page of its host as a Markdown file.

```bash
uv sync
uv run scrape https://example.com -o output/
```

- Follows links on the start URL's exact host only. Subdomains and other sites stay as plain links.
- Fetches static HTML only and does not run JavaScript.
- Each `.md` keeps only the page's main content, with a YAML front matter header (`title`, `source_url`, `fetched_at`).
- Files mirror the URL structure: `output/<host>/<path>.md`.

## Development

```bash
uv run pytest -q
uv run ruff check && uv run ruff format --check
```

Design docs: [architecture](docs/architecture.md), [decisions](docs/decisions/), [plan](docs/plans/site-to-markdown-crawler/).
