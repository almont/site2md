from click.testing import CliRunner

from site2md.cli import main


def test_rejects_non_http_url() -> None:
    result = CliRunner().invoke(main, ["ftp://ex.com/"])
    assert result.exit_code == 1
    assert "not an http(s) URL" in result.output
