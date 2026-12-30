"""Shared Desktop OAuth flow for the Google smoke tests."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
import httpx
from oauthlib.oauth2 import OAuth2Error
from requests.exceptions import RequestException


def add_client_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--client", type=Path, default=os.environ.get("WORKDAY_GOOGLE_CLIENT_FILE"))


def require_client(parser: argparse.ArgumentParser, path: Path | None) -> Path:
    if path is None or not path.expanduser().is_file():
        parser.error("Provide the downloaded Desktop OAuth JSON via --client.")

    return path


def login_cache_path(client_id: str, scopes: list[str]) -> Path:
    cache_key = sha256(json.dumps([client_id, sorted(scopes)]).encode()).hexdigest()
    return Path.home() / "Library/Application Support/Personal Workday Assistant" / f"google-{cache_key}.json"


def save_refresh_token(path: Path, token: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            json.dump({"refresh_token": token}, temporary)
            temporary.flush()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def authorize(
    client_path: Path, scopes: list[str], service_name: str, reuse_login: bool, *, access: str = "read-only"
) -> Credentials:
    flow = InstalledAppFlow.from_client_secrets_file(
        str(client_path.expanduser()), scopes=scopes, autogenerate_code_verifier=True
    )
    if flow.client_type != "installed":
        raise ValueError("The OAuth client must be a Desktop app.")

    cache = login_cache_path(flow.client_config["client_id"], scopes) if reuse_login else None
    if cache is not None and cache.is_file():
        with os.fdopen(os.open(cache, os.O_RDONLY | os.O_NOFOLLOW)) as cached:
            if os.fstat(cached.fileno()).st_mode & 0o077:
                raise PermissionError("Google login cache must be private.")
            refresh_token = json.load(cached)["refresh_token"]
        credentials = Credentials(
            token=None, refresh_token=refresh_token, scopes=scopes,
            client_id=flow.client_config["client_id"],
            client_secret=flow.client_config["client_secret"],
            token_uri=flow.client_config["token_uri"],
        )
        try:
            credentials.refresh(Request())
        except RefreshError as error:
            details = error.args[1] if len(error.args) > 1 else None
            if not isinstance(details, dict) or details.get("error") != "invalid_grant":
                raise
            print("The saved Google grant expired or was revoked. Opening consent again.")
        else:
            if credentials.refresh_token and credentials.refresh_token != refresh_token:
                save_refresh_token(cache, credentials.refresh_token)
            print("Reused the saved Google login.")
            return credentials

    credentials = flow.run_local_server(
        host="127.0.0.1",
        port=0,
        timeout_seconds=180,
        browser="/usr/bin/open %s" if sys.platform == "darwin" else None,
        authorization_prompt_message=f"Approve {access} {service_name} access in your browser.",
        **({"prompt": "consent"} if cache is not None else {}),
    )
    if cache is not None:
        if credentials.refresh_token:
            save_refresh_token(cache, credentials.refresh_token)
        else:
            print("Google did not issue a refresh token. This login applies to this run only.")
    return credentials


def run_check(
    client_path: Path, scope: str | list[str], service_name: str, check, *,
    reuse_login: bool = False, access: str = "read-only",
) -> int:
    try:
        scopes = [scope] if isinstance(scope, str) else scope
        credentials = authorize(client_path, scopes, service_name, reuse_login, access=access)
        with httpx.Client(timeout=15.0, trust_env=False) as client:
            return check(client, credentials.token) or 0
    except KeyboardInterrupt:
        print(f"{service_name} consent was cancelled.", file=sys.stderr)
        return 130
    except httpx.HTTPStatusError as error:
        print(
            f"{service_name} check received HTTP {error.response.status_code} from "
            f"{error.request.url.host}.",
            file=sys.stderr,
        )
        return 1
    except httpx.RequestError as error:
        print(
            f"{service_name} could not reach {error.request.url.host} ({type(error).__name__}).",
            file=sys.stderr,
        )
        return 1
    except (
        OAuth2Error, RequestException, RefreshError, TransportError,
        OSError, ValueError, KeyError, AttributeError,
    ) as error:
        print(f"{service_name} check failed ({type(error).__name__}).", file=sys.stderr)
        return 1
