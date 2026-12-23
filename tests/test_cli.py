from click.testing import CliRunner

from site2md.cli import main


def test_rejects_non_http_url() -> None:
    result = CliRunner().invoke(main, ["ftp://ex.com/"])
    assert result.exit_code == 1
    assert "not an http(s) URL" in result.output


def test_different_start_url_in_same_folder_exits_with_1(tmp_path, monkeypatch) -> None:
    import site2md.cli as cli

    def fake_run(config):
        raise ValueError("holds a crawl with a different start URL")

    monkeypatch.setattr(cli, "run", fake_run)
    result = CliRunner().invoke(main, ["https://ex.com/", "-o", str(tmp_path)])
    assert result.exit_code == 1
    assert "different start URL" in result.output


def test_interrupt_exits_with_130(tmp_path, monkeypatch) -> None:
    import site2md.cli as cli

    def fake_run(config):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run", fake_run)
    result = CliRunner().invoke(main, ["https://ex.com/", "-o", str(tmp_path)])
    assert result.exit_code == 130
