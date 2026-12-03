"""Who is signed in: one FlexreportClient per browser session, held in server memory.

The browser's Flask session cookie only carries a random id (sid). The credentials stay
here, inside the client: an email and password (renews its own token), or for Google
sign-in the Flexreport token the backend issued. Memory is per process, so this needs
the single gunicorn worker; a restart signs everyone out.
"""

import base64
import json
import secrets
import threading
import time

import flask
import httpx
from flexreportfinance import FlexreportClient
from flexreportfinance._client import BASE_URL

CLIENTS: dict[str, FlexreportClient] = {}  # sid -> client
_lock = threading.Lock()  # gunicorn runs callbacks on 8 threads


class GoogleClient(FlexreportClient):
    """A client for a Google sign-in. There's no password to fetch tokens with, so it holds
    the token from /auth/google/exchange; once that expires, the user signs in again."""

    def __init__(self, token: str):
        super().__init__(username="", password="")
        self._token = token
        self.expires_at = _claims(token).get("exp")

    def _fetch_token(self) -> str:
        return self._token

    @property
    def expired(self) -> bool:
        return isinstance(self.expires_at, (int, float)) and time.time() >= self.expires_at - 60


def _claims(token: str) -> dict:
    """The token's JWT payload, read for display and expiry only (not a security check:
    the token came straight from the backend over HTTPS). {} if it isn't a JWT."""
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        return {}


def _start_session(client: FlexreportClient, email: str):
    sign_out()  # drop this browser's previous client, if any
    sid = secrets.token_urlsafe(32)
    with _lock:
        CLIENTS[sid] = client
    flask.session["sid"] = sid
    flask.session["email"] = email


def sign_in(email: str, password: str):
    """Raises httpx.HTTPStatusError (401) on wrong credentials."""
    client = FlexreportClient(email, password)
    try:
        client._fetch_token()  # the client is lazy: check the credentials now
    except Exception:
        client.close()
        raise
    _start_session(client, email)


def sign_in_with_google(code: str):
    """Trades the backend's one-time code (?fr_auth=…) for a Flexreport token.
    Raises httpx.HTTPStatusError if the code is invalid, expired or already used."""
    response = httpx.post(f"{BASE_URL}/auth/google/exchange", json={"code": code}, timeout=30)
    response.raise_for_status()
    body = response.json()
    token = body["access_token"]
    claims = _claims(token)
    email = body.get("email") or claims.get("email") or claims.get("sub") or "Google account"
    _start_session(GoogleClient(token), email)


def sign_out():
    with _lock:
        client = CLIENTS.pop(flask.session.get("sid"), None)
    if client is not None:
        client.close()
    flask.session.clear()


def current_client() -> FlexreportClient | None:
    """This browser's client, or None when signed out, when a Google session's token has
    expired, or outside a request."""
    if not flask.has_request_context():
        return None
    sid = flask.session.get("sid")
    client = CLIENTS.get(sid)
    if isinstance(client, GoogleClient) and client.expired:
        with _lock:
            CLIENTS.pop(sid, None)
        client.close()
        return None
    return client


def current_email() -> str | None:
    return flask.session.get("email") if current_client() else None
