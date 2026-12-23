# site2md

Crawls a website locally and saves every page of its host as a Markdown file.

```bash
uv sync
uv run scrape https://example.com -o output/
```

- Follows links on the start URL's exact host only. Subdomains and other sites stay as plain links.
- Fetches static HTML only and does not run JavaScript.
- Each `.md` keeps only the page's main content, with a YAML front matter header (`title`, `source_url`, `fetched_at`).
- Files mirror the URL structure: `output/<host>/<path>.md`. Internal links point to the local `.md` files.
- Respects `robots.txt` and spaces out requests. Retries 429 and 5xx responses.
- Interrupting with Ctrl+C is safe: re-run the same command to resume (pages that failed are tried again, and a larger `--max-depth` continues from where the previous limit stopped). Use `--restart` to start over: it deletes the saved state and the `.md` files the previous crawl wrote (and nothing else). It refuses a folder that holds the crawl of a different start URL.
- `output/_report.md` lists the pages that failed or were skipped, plus notices such as an unreachable `robots.txt` or a start URL that redirects to another host.
- Redirects are checked hop by hop: other hosts are never requested. A URL that redirects inside the site gets a short `.md` pointing to the real page.

Options: `--max-pages N`, `--max-depth N`, `--concurrency 4`, `--delay 0.5`, `--timeout 20`, `--restart` and `-v`. See `uv run scrape --help`.

Known limitation: main-content extraction (trafilatura) drops blocks made only of links, such as tables of contents, from the Markdown. Those pages are still crawled.

## Development

```bash
uv run pytest -q
uv run ruff check && uv run ruff format --check
```

Design docs: [architecture](docs/architecture.md), [decisions](docs/decisions/), [plan](docs/plans/site-to-markdown-crawler/).
