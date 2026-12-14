"""A Tableau token given in the environment comes before secrets.toml's.

A scheduler can give the command-line runs a token as an environment value (cats-eye gives
``TABLEAU_PAT_VALUE`` from its stored secret), with the token's name beside it as
``TABLEAU_PAT_NAME``. When the value given is secrets.toml's own ``PAT_VALUE`` (a scheduler that
fell back to this file), the file's own ``PAT_NAME`` goes with it, never a name meant for
another token. ``SERVER`` and ``SITE_NAME`` always come from secrets.toml. Not ``PAT_VALUE``:
the account can hold another tool's token under that name.

The pages that read ``st.secrets`` (the data provider) are not changed. The Mail Admin tab runs
campaigns through ``mail_config``, so it follows this rule too when its process has the
variables, which it normally does not.
"""

import os
from collections.abc import Mapping
from typing import Any

ENV_PAT_VALUE = "TABLEAU_PAT_VALUE"
ENV_PAT_NAME = "TABLEAU_PAT_NAME"


class MissingTokenName(ValueError):
    """A token value was given in the environment without its name."""


def with_environment_token(
    secrets: Mapping[str, Any], environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """A copy of ``secrets`` with ``PAT_NAME`` and ``PAT_VALUE`` from the environment when
    ``TABLEAU_PAT_VALUE`` is set, not empty and not the file's own ``PAT_VALUE``; otherwise the
    copy is unchanged.

    Raises ``MissingTokenName`` when the value is given without ``TABLEAU_PAT_NAME``: a value is
    never paired with the file's name. The message names the variables, never a value.
    """
    environ = os.environ if environ is None else environ
    merged = dict(secrets)
    given = environ.get(ENV_PAT_VALUE, "").strip()
    if not given or given == secrets.get("PAT_VALUE"):
        return merged
    name = environ.get(ENV_PAT_NAME, "").strip()
    if not name:
        raise MissingTokenName(
            f"{ENV_PAT_VALUE} is set but {ENV_PAT_NAME} is not; give the token's name beside "
            "it, or neither to use the token in .streamlit/secrets.toml"
        )
    merged["PAT_NAME"] = name
    merged["PAT_VALUE"] = given
    return merged
