import subprocess
import sys
from types import SimpleNamespace

import pytest

from src.pipeline.libs import oracle_db_connector as connector


@pytest.fixture
def config(tmp_path, monkeypatch):
    """Point the connector at a config.ini whose [dwhdb] has the given password line."""

    def write(password: str) -> None:
        path = tmp_path / "config.ini"
        path.write_text(
            f"[dwhdb]\nusername = someone\npassword = {password}\ndsn = DWHDB_DB\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(connector, "CONFIG_PATH", path)

    return write


@pytest.fixture
def store_tool(monkeypatch):
    """Stand in for the store's command-line tool; returns the commands it was called with."""
    calls = []

    def install(
        platform: str,
        output: str = "",
        error: Exception | None = None,
        returncode: int | None = None,
    ) -> list:
        def run(command, **kwargs):
            calls.append(command)
            if error:
                raise error
            return SimpleNamespace(
                stdout=output,
                returncode=int(not output) if returncode is None else returncode,
            )

        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(subprocess, "run", run)
        return calls

    return install


def test_password_written_in_the_file_is_used_as_it_is(config, store_tool):
    calls = store_tool("linux", "from the store")
    config("plain-password")
    assert connector.read_config("dwhdb") == ("someone", "plain-password", "DWHDB_DB")
    assert calls == []


def test_linux_reads_the_named_entry(config, store_tool):
    calls = store_tool("linux", " s3cret ")
    config("store:ORACLE_DB_PASSWORD")
    assert connector.read_config("dwhdb") == ("someone", " s3cret ", "DWHDB_DB")
    assert calls == [
        [
            "secret-tool",
            "lookup",
            "service",
            "dev-secrets",
            "account",
            "ORACLE_DB_PASSWORD",
        ]
    ]


def test_macos_reads_the_named_entry_without_the_line_end_it_adds(config, store_tool):
    calls = store_tool("darwin", "s3cret\n")
    config("store: ORACLE_DWH_PASSWORD")
    assert connector.read_config("dwhdb")[1] == "s3cret"
    assert calls == [
        [
            "/usr/bin/security",
            "find-generic-password",
            "-s",
            "dev-secrets",
            "-a",
            "ORACLE_DWH_PASSWORD",
            "-w",
        ]
    ]


def test_windows_reads_the_named_entry_through_keyring(config, monkeypatch):
    entries = {("dev-secrets", "ORACLE_DB_PASSWORD"): "s3cret"}
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(
        sys.modules,
        "keyring",
        SimpleNamespace(
            get_password=lambda service, name: entries.get((service, name))
        ),
    )
    config("store:ORACLE_DB_PASSWORD")
    assert connector.read_config("dwhdb")[1] == "s3cret"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (None, "no such entry"),
        (subprocess.TimeoutExpired("secret-tool", 30), "locked"),
        (
            FileNotFoundError(2, "No such file or directory"),
            "secret-tool could not be run",
        ),
    ],
    ids=["no entry", "nobody answers the unlock window", "tool not installed"],
)
def test_an_entry_that_cannot_be_read_stops_with_its_name_and_the_reason(
    config, store_tool, error, reason
):
    store_tool("linux", error=error)
    config("store:ORACLE_DB_PASSWORD")
    with pytest.raises(
        ValueError, match=f"ORACLE_DB_PASSWORD.*credential store.*{reason}"
    ):
        connector.read_config("dwhdb")


def test_what_a_failed_lookup_prints_is_not_taken_as_the_password(config, store_tool):
    store_tool("linux", "debug output", returncode=1)
    config("store:ORACLE_DB_PASSWORD")
    with pytest.raises(ValueError, match="ORACLE_DB_PASSWORD"):
        connector.read_config("dwhdb")
