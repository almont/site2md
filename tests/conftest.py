import pytest

from site2md import fetch


@pytest.fixture(autouse=True)
def _no_retry_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retries in tests do not wait; test_known_limitations checks the real backoff."""
    monkeypatch.setattr(fetch, "MIN_BACKOFF", 0.0)
