"""Tableau Cloud download resilience (2026-12-10).

That evening Tableau Cloud refused about half of all data source downloads
with ``400037: Bad Request ... LogicException: Internal Error``. Each failure
was random: the same data source downloaded fine seconds later. The app
showed a raw traceback each time. These tests pin the two fixes: the
download retries that one error, and a tab that still fails after the
retries shows a short "try again" message instead of the traceback.
"""

import pytest
from tableauserverclient.server.endpoint.exceptions import ServerResponseError

from src.pipeline import publish
from src.scripts import data_provider


def _err(code: str) -> ServerResponseError:
    return ServerResponseError(code, "Bad Request", "detail", "url")


class _FakeDatasources:
    def __init__(self, outcomes):
        self._outcomes = list(outcomes)
        self.calls = 0

    def download(self, ds_id, filepath):
        self.calls += 1
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeServer:
    def __init__(self, outcomes):
        self.datasources = _FakeDatasources(outcomes)


def test_download_retries_transient_error_then_succeeds():
    server = _FakeServer([_err("400037"), _err("400037"), "/tmp/x.tdsx"])
    sleeps = []
    path = publish._download_with_retry(server, "id", "/tmp", sleep=sleeps.append)
    assert path == "/tmp/x.tdsx"
    assert server.datasources.calls == 3
    assert sleeps == [2, 4]


def test_download_gives_up_after_three_attempts():
    server = _FakeServer([_err("400037")] * 3)
    with pytest.raises(ServerResponseError) as exc:
        publish._download_with_retry(server, "id", "/tmp", sleep=lambda _s: None)
    assert exc.value.code == "400037"
    assert server.datasources.calls == 3


@pytest.mark.parametrize("code", ["401002", "403004", "404004", ""])
def test_download_does_not_retry_other_errors(code):
    # A bad token or a missing data source must fail on the first try:
    # retrying it only delays the real error.
    server = _FakeServer([_err(code), "/tmp/x.tdsx"])
    with pytest.raises(ServerResponseError):
        publish._download_with_retry(server, "id", "/tmp", sleep=lambda _s: None)
    assert server.datasources.calls == 1


def test_render_shows_message_on_transient_tableau_error(monkeypatch):
    shown = []
    monkeypatch.setattr(data_provider.st, "warning", shown.append)

    def render():
        raise _err("400037")

    data_provider.render_with_tableau_fallback(render)
    assert len(shown) == 1
    assert "click **Query** again" in shown[0]
    assert "Tableau Cloud service issue" in shown[0]


@pytest.mark.parametrize("exc", [_err("401002"), ValueError("bad filter column")])
def test_render_reraises_other_errors(monkeypatch, exc):
    # Everything else keeps the traceback: a sign-in failure or a missing
    # column is a real bug, and a friendly message would hide it.
    monkeypatch.setattr(data_provider.st, "warning", lambda _m: None)

    def render():
        raise exc

    with pytest.raises(type(exc)):
        data_provider.render_with_tableau_fallback(render)


def test_render_passes_through_when_no_error():
    calls = []
    data_provider.render_with_tableau_fallback(lambda: calls.append(1))
    assert calls == [1]
