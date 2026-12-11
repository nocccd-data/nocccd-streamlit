"""Publish Hyper files to Tableau Cloud and download them back."""

import logging
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

import tableauserverclient as TSC
from tableauserverclient.server.endpoint.exceptions import ServerResponseError

# Tableau Cloud's "Internal Error" on a data source download
# (``400037: Bad Request ... LogicException``). On 2026-12-10 it hit about
# half of all downloads at random, and the same data source downloaded fine
# seconds later, so it is worth retrying. Every other error code (bad token,
# missing data source) fails at once.
TRANSIENT_DOWNLOAD_CODE = "400037"
_log = logging.getLogger(__name__)
_DOWNLOAD_ATTEMPTS = 3
_RETRY_DELAYS = (2, 4)  # seconds before the 2nd and 3rd attempts


def is_transient_download_error(exc: BaseException) -> bool:
    """True for the Tableau download error that a retry can fix."""
    return isinstance(exc, ServerResponseError) and exc.code == TRANSIENT_DOWNLOAD_CODE


def _download_with_retry(server, ds_id: str, filepath: str,
                         sleep: Callable[[float], object] = time.sleep) -> str:
    """Download a data source, retrying Tableau's transient Internal Error."""
    for attempt in range(_DOWNLOAD_ATTEMPTS):
        try:
            return server.datasources.download(ds_id, filepath=filepath)
        except ServerResponseError as exc:
            if not is_transient_download_error(exc):
                raise
            if attempt == _DOWNLOAD_ATTEMPTS - 1:
                # Logged so a lasting Tableau outage shows in the app logs;
                # the user sees only the short retry message.
                _log.error("Tableau download of %s failed %d times with %s; giving up",
                           ds_id, _DOWNLOAD_ATTEMPTS, TRANSIENT_DOWNLOAD_CODE)
                raise
            _log.warning("Tableau download of %s failed with %s (attempt %d of %d); "
                         "retrying in %ss", ds_id, TRANSIENT_DOWNLOAD_CODE,
                         attempt + 1, _DOWNLOAD_ATTEMPTS, _RETRY_DELAYS[attempt])
            sleep(_RETRY_DELAYS[attempt])
    raise AssertionError("unreachable")  # the loop always returns or raises


def _sign_in(server_url: str, site_name: str, pat_name: str, pat_value: str) -> tuple:
    """Create a Tableau Server client and sign-in context manager."""
    auth = TSC.PersonalAccessTokenAuth(pat_name, pat_value, site_id=site_name)
    server = TSC.Server(server_url, use_server_version=True)
    return server, auth


_TARGET_PROJECT = "Streamlit Data"


def _find_project(server: TSC.Server, project_name: str) -> str:
    """Return the project ID for the given project name."""
    for proj in TSC.Pager(server.projects):
        if proj.name == project_name:
            return proj.id
    raise ValueError(f"Project '{project_name}' not found on Tableau Cloud")


def publish_hyper(name: str, hyper_path: Path, server_url: str, site_name: str,
                  pat_name: str, pat_value: str) -> None:
    """Publish a .hyper file to the Streamlit Data project on Tableau Cloud."""
    server, auth = _sign_in(server_url, site_name, pat_name, pat_value)
    with server.auth.sign_in(auth):
        project_id = _find_project(server, _TARGET_PROJECT)
        ds = TSC.DatasourceItem(project_id, name=name)
        server.datasources.publish(ds, str(hyper_path), TSC.Server.PublishMode.Overwrite)
        print(f"  Published {name} to Tableau Cloud")


def download_hyper(name: str, dest_dir: Path, server_url: str, site_name: str,
                   pat_name: str, pat_value: str) -> Path:
    """Download a datasource from Tableau Cloud and extract the .hyper file."""
    server, auth = _sign_in(server_url, site_name, pat_name, pat_value)
    with server.auth.sign_in(auth):
        project_id = _find_project(server, _TARGET_PROJECT)

        # Find the datasource by name
        ds_item = None
        for ds in TSC.Pager(server.datasources):
            if ds.name == name and ds.project_id == project_id:
                ds_item = ds
                break
        if ds_item is None:
            raise FileNotFoundError(
                f"Datasource '{name}' not found in Tableau Cloud project '{_TARGET_PROJECT}'"
            )

        # Download returns a .tdsx file (ZIP containing .hyper)
        with tempfile.TemporaryDirectory() as tmp:
            tdsx_path = _download_with_retry(server, ds_item.id, tmp)
            tdsx_path = Path(tdsx_path)

            dest_dir.mkdir(parents=True, exist_ok=True)
            hyper_path = dest_dir / f"{name}.hyper"

            with zipfile.ZipFile(tdsx_path) as zf:
                for member in zf.namelist():
                    if member.endswith(".hyper"):
                        with zf.open(member) as src, open(hyper_path, "wb") as dst:
                            dst.write(src.read())
                        break
                else:
                    raise FileNotFoundError(f"No .hyper file found inside {tdsx_path.name}")

    print(f"  Downloaded {name}.hyper from Tableau Cloud")
    return hyper_path
