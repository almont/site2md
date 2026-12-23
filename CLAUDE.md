# site2md

Local CLI crawler that converts every page of a website's host into Markdown files. See [README.md](README.md) and [docs/architecture.md](docs/architecture.md).

## Commands

- Install: `uv sync`
- Tests: `uv run pytest -q`
- Lint and format: `uv run ruff check` and `uv run ruff format --check`
- Run: `uv run scrape <url> -o <folder>`

## Conventions

- Python >=3.12 (3.15 is the target). Use uv for everything, with versions locked in `uv.lock`.
- Layout: `src/site2md/`, with tests in `tests/`.
- Tests never touch the network: use `httpx.MockTransport` and the fixture site in `tests/site.py`.
- Accepted ADRs in `docs/decisions/` are binding. Change one only by writing a new ADR that supersedes it.
