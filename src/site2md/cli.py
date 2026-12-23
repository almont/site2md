"""Command-line interface: `scrape URL -o OUTPUT`."""

import logging
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.logging import RichHandler

from site2md.crawler import Config, Summary, run

console = Console(stderr=True)


def print_summary(summary: Summary) -> None:
    console.print(
        f"[green]saved {summary.saved}[/] · skipped {summary.skipped} · "
        f"[red]errors {summary.errors}[/] · pending {summary.pending}"
    )


@click.command()
@click.argument("url")
@click.option(
    "-o",
    "--output",
    type=click.Path(path_type=Path),
    default=Path("output"),
    show_default=True,
    help="Output folder.",
)
@click.option("--concurrency", type=click.IntRange(1, 64), default=4, show_default=True)
@click.option(
    "--delay",
    type=click.FloatRange(0),
    default=0.5,
    show_default=True,
    help="Seconds between requests.",
)
@click.option("--timeout", type=click.FloatRange(1), default=20.0, show_default=True)
@click.option("--restart", is_flag=True, help="Discard saved crawl state and start over.")
@click.option("-v", "--verbose", is_flag=True, help="Debug logging.")
def main(url: str, output: Path, concurrency: int, delay: float, timeout: float,
         restart: bool, verbose: bool) -> None:  # fmt: skip
    """Crawl every page of URL's host and save each one as Markdown."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_path=False)],
    )
    try:
        config = Config(start_url=url, output=output, concurrency=concurrency,
                        delay=delay, timeout=timeout, restart=restart)  # fmt: skip
        summary = run(config)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    except KeyboardInterrupt:
        console.print("[yellow]interrupted[/]")
        sys.exit(130)
    print_summary(summary)
