"""A Tableau token given in the environment comes before secrets.toml's."""

import pytest

from src.pipeline import run as run_mod
from src.pipeline.mail import mail_config
from src.pipeline.tableau_token import MissingTokenName, with_environment_token

FILE = {
    "SERVER": "https://x.example",
    "SITE_NAME": "s",
    "PAT_NAME": "file-name",
    "PAT_VALUE": "file-value",
    "email": {"smtp_server": "smtp.example"},
}


def test_without_a_token_in_the_environment_the_files_are_used():
    assert with_environment_token(FILE, {}) == FILE


def test_a_token_in_the_environment_comes_before_the_files():
    got = with_environment_token(
        FILE, {"TABLEAU_PAT_VALUE": "env-value", "TABLEAU_PAT_NAME": "env-name"}
    )
    assert (got["SERVER"], got["SITE_NAME"]) == ("https://x.example", "s")
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("env-name", "env-value")
    assert got["email"] == FILE["email"]
    assert FILE["PAT_VALUE"] == "file-value"  # the file's own mapping is left as it was


def test_a_token_value_without_its_name_is_refused_naming_only_the_variable():
    with pytest.raises(MissingTokenName) as e:
        with_environment_token(FILE, {"TABLEAU_PAT_VALUE": "env-value"})
    message = str(e.value)
    assert "TABLEAU_PAT_NAME" in message
    assert "env-value" not in message and "file-value" not in message


@pytest.mark.parametrize("given", ["", "   "])
def test_an_empty_token_in_the_environment_falls_back_to_the_file(given):
    got = with_environment_token(
        FILE, {"TABLEAU_PAT_VALUE": given, "TABLEAU_PAT_NAME": "env-name"}
    )
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("file-name", "file-value")


def test_the_accounts_own_pat_value_is_not_read():
    """Another tool's token can sit in the account as PAT_VALUE; only TABLEAU_PAT_VALUE counts."""
    got = with_environment_token(FILE, {"PAT_VALUE": "other", "PAT_NAME": "other-name"})
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("file-name", "file-value")


def test_the_pipeline_reads_the_environment_first(monkeypatch):
    monkeypatch.setattr(run_mod, "_read_secrets_file", lambda: dict(FILE))
    monkeypatch.setenv("TABLEAU_PAT_VALUE", "env-value")
    monkeypatch.setenv("TABLEAU_PAT_NAME", "env-name")
    got = run_mod._load_secrets()
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("env-name", "env-value")


def test_the_pipeline_stops_before_any_work_when_the_name_is_missing(
    monkeypatch, capsys
):
    monkeypatch.setattr(run_mod, "_read_secrets_file", lambda: dict(FILE))
    monkeypatch.setenv("TABLEAU_PAT_VALUE", "env-value")
    monkeypatch.setattr(
        run_mod,
        "_preflight",
        lambda sections: pytest.fail("no database work may start"),
    )
    monkeypatch.setattr("sys.argv", ["run", "--timeout", "0"])
    assert run_mod.main() == run_mod.EXIT_BAD_ARGS
    err = capsys.readouterr().err
    assert "TABLEAU_PAT_NAME" in err and "env-value" not in err


def test_the_mail_tool_reads_the_environment_first(monkeypatch):
    monkeypatch.setattr(mail_config, "_read_secrets_file", lambda: dict(FILE))
    monkeypatch.setenv("TABLEAU_PAT_VALUE", "env-value")
    monkeypatch.setenv("TABLEAU_PAT_NAME", "env-name")
    got = mail_config._load_tableau_secrets()
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("env-name", "env-value")


def test_the_files_own_token_given_back_keeps_the_files_own_name():
    """A scheduler that fell back to secrets.toml gives its PAT_VALUE: the name meant for
    another token must not be paired with it."""
    got = with_environment_token(
        FILE,
        {"TABLEAU_PAT_VALUE": "file-value", "TABLEAU_PAT_NAME": "cats-eye-token-name"},
    )
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("file-name", "file-value")


def test_the_files_own_token_given_back_needs_no_name():
    got = with_environment_token(FILE, {"TABLEAU_PAT_VALUE": "file-value"})
    assert (got["PAT_NAME"], got["PAT_VALUE"]) == ("file-name", "file-value")


def test_the_mail_tool_stops_before_any_report_when_the_name_is_missing(
    monkeypatch, capsys
):
    from src.pipeline.mail import run as mail_run

    campaign = next(iter(mail_run.CAMPAIGNS))
    monkeypatch.setattr(mail_run, "_load_secrets", lambda: dict(FILE))
    monkeypatch.setattr(
        mail_run,
        "run_campaign",
        lambda *a, **k: pytest.fail("no report may be fetched"),
    )
    monkeypatch.setenv("TABLEAU_PAT_VALUE", "env-value")
    monkeypatch.setattr("sys.argv", ["mail", campaign, "--dry-run"])
    assert mail_run.main() == 2
    err = capsys.readouterr().err
    assert "TABLEAU_PAT_NAME" in err and "env-value" not in err
