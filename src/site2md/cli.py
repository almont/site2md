"""Command-line interface: `scrape URL -o OUTPUT`."""

import logging
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.logging import RichHandler

from site2md.crawler import REPORT_NAME, Config, Summary, run

console = Console(stderr=True)


def format_counts(summary: Summary) -> str:
    return (
        f"[green]saved {summary.saved}[/] · skipped {summary.skipped} · "
        f"[red]errors {summary.errors}[/] · pending {summary.pending}"
    )


class _Command(click.Command):
    """Usage errors exit with 1, as the CLI contract says (click's default is 2)."""

    def make_context(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        try:
            return super().make_context(*args, **kwargs)
        except click.UsageError as exc:
            exc.exit_code = 1
            raise


@click.command(cls=_Command)
@click.argument("url")
@click.option(
    "-o",
    "--output",
    type=click.Path(path_type=Path, file_okay=False),
    default=Path("output"),
    show_default=True,
    help="Output folder.",
)
@click.option("--max-pages", type=click.IntRange(1), help="Stop after saving N pages.")
@click.option("--max-depth", type=click.IntRange(0), help="Follow links at most N levels deep.")
@click.option("--concurrency", type=click.IntRange(1, 64), default=4, show_default=True)
@click.option(
    "--delay",
    type=click.FloatRange(0),
    default=0.5,
    show_default=True,
    help="Minimum seconds between requests (robots.txt Crawl-delay wins if larger).",
)
@click.option("--timeout", type=click.FloatRange(1), default=20.0, show_default=True)
@click.option(
    "--restart",
    is_flag=True,
    help="Start over: delete the saved state and the files the previous crawl wrote.",
)
@click.option("-v", "--verbose", is_flag=True, help="Debug logging.")
def main(
    url: str,
    output: Path,
    max_pages: int | None,
    max_depth: int | None,
    concurrency: int,
    delay: float,
    timeout: float,
    restart: bool,
    verbose: bool,
) -> None:
    """Crawl every page of URL's host and save each one as Markdown.

    Re-running with the same output folder resumes an interrupted crawl.
    """
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_path=False)],
    )
    # trafilatura warns about every icon-only link; keep that noise for --verbose.
    logging.getLogger("trafilatura").setLevel(logging.DEBUG if verbose else logging.ERROR)
    with console.status("starting…") as status:

        def on_progress(summary: Summary, url: str) -> None:
            status.update(f"{format_counts(summary)} · {url}")

        config = Config(
            start_url=url,
            output=output,
            concurrency=concurrency,
            delay=delay,
            timeout=timeout,
            max_pages=max_pages,
            max_depth=max_depth,
            restart=restart,
            on_progress=on_progress,
        )
        try:
            summary = run(config)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        except KeyboardInterrupt:
            console.print("[yellow]interrupted — run the same command again to resume[/]")
            sys.exit(130)
    console.print(format_counts(summary))
    for notice in summary.notices:
        console.print(f"[bold yellow]notice:[/] {notice}")
    console.print(f"report: {output / REPORT_NAME}")
