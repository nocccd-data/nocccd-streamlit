"""Tableau Cloud download resilience (2026-12-10).

That evening Tableau Cloud refused about half of all data source downloads
with ``400037: Bad Request ... LogicException: Internal Error``. Each failure
was random: the same data source downloaded fine seconds later. The app
showed a raw traceback each time. These tests pin the two fixes: the
download retries that one error, and a tab that still fails after the
retries shows a short "try again" message instead of the traceback.
"""

import logging
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest
from tableauserverclient.server.endpoint.exceptions import ServerResponseError

from src.pipeline import publish
from src.scripts import data_provider
from src.scripts.tabs import kpi_persistence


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
    assert "click **Query**" in shown[0]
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


def test_download_logs_each_retry_and_the_final_failure(caplog):
    server = _FakeServer([_err("400037")] * 3)
    with (
        caplog.at_level(logging.WARNING, logger="src.pipeline.publish"),
        pytest.raises(ServerResponseError),
    ):
        publish._download_with_retry(server, "ds-1", "/tmp", sleep=lambda _s: None)
    levels = [r.levelno for r in caplog.records]
    assert levels == [logging.WARNING, logging.WARNING, logging.ERROR]
    assert all("ds-1" in r.getMessage() for r in caplog.records)


# --- wiring: these fail if the retry or the wrapper is unplugged ---------


class _DS:
    def __init__(self, ds_id, name, project_id):
        self.id, self.name, self.project_id = ds_id, name, project_id


class _WiredDatasources:
    def __init__(self, failures):
        self.failures = failures
        self.calls = 0

    def download(self, ds_id, filepath):
        self.calls += 1
        if self.calls <= self.failures:
            raise _err("400037")
        tdsx = Path(filepath) / "x.tdsx"
        with zipfile.ZipFile(tdsx, "w") as zf:
            zf.writestr("Data/x.hyper", b"hyper-bytes")
        return str(tdsx)


class _WiredServer:
    def __init__(self, failures):
        self.datasources = _WiredDatasources(failures)

        class _Auth:
            @contextmanager
            def sign_in(self, _auth):
                yield

        self.auth = _Auth()


def test_download_hyper_goes_through_the_retry(monkeypatch, tmp_path):
    server = _WiredServer(failures=2)
    monkeypatch.setattr(publish, "_sign_in", lambda *a: (server, object()))
    monkeypatch.setattr(publish, "_find_project", lambda *_a: "proj")
    monkeypatch.setattr(publish.TSC, "Pager", lambda _ep: [_DS("ds-1", "demo", "proj")])
    monkeypatch.setattr(publish.time, "sleep", lambda _s: None)

    path = publish.download_hyper("demo", tmp_path, "url", "site", "pat", "secret")
    assert path.read_bytes() == b"hyper-bytes"
    assert server.datasources.calls == 3


def test_app_dispatch_renders_every_tab_through_the_fallback():
    src = Path("src/scripts/streamlit_app.py").read_text()
    assert src.count("render_with_tableau_fallback(render_fn)") == 2
    assert "render_fn()" not in src


# --- tabs that catch the error themselves --------------------------------


def test_persistence_noce_extract_gives_retry_message_not_pipeline_command(monkeypatch):
    def boom(_terms):
        raise _err("400037")

    monkeypatch.setattr(kpi_persistence, "fetch_kpi_persistence_noce", boom)
    pair, error = kpi_persistence._load_noce_extract(("202510",))
    assert pair is None
    assert error == data_provider.TABLEAU_RETRY_MESSAGE


def test_persistence_term_calendar_gives_retry_message(monkeypatch):
    def boom():
        raise _err("400037")

    monkeypatch.setattr(kpi_persistence, "fetch_term_calendar", boom)
    assert kpi_persistence._load_term_calendar() == (None, data_provider.TABLEAU_RETRY_MESSAGE)


def test_persistence_other_errors_keep_the_pipeline_command(monkeypatch):
    def boom(_terms):
        raise FileNotFoundError("Datasource 'kpi_persistence_noce' not found")

    monkeypatch.setattr(kpi_persistence, "fetch_kpi_persistence_noce", boom)
    _pair, error = kpi_persistence._load_noce_extract(("202510",))
    assert error is not None and "python -m src.pipeline.run kpi_persistence_noce" in error
