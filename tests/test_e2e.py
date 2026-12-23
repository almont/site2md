from pathlib import Path

from site2md.crawler import Config, run
from tests.site import SITE, make_transport


def test_crawls_two_page_site_into_markdown_files(tmp_path: Path) -> None:
    run(
        Config(start_url="https://ex.com/", output=tmp_path, delay=0),
        transport=make_transport(SITE),
    )

    home = tmp_path / "ex.com" / "index.md"
    guide = tmp_path / "ex.com" / "docs" / "guide.md"
    assert home.exists()
    assert guide.exists()
    text = guide.read_text()
    assert "source_url: https://ex.com/docs/guide" in text
    assert "Installation guide content" in text
