"""Minimal async client for ICA's (unofficial) app API.

Login works like the ICA app: personnummer + PIN against ICA's OAuth server (ims.icagruppen.se), giving an
access token plus a refresh token. The access token is refreshed automatically, and if the refresh token stops
working a new login is made with the stored personnummer + PIN, so the user is never logged out.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hashlib
import json as jsonlib
import logging
import os
import re
from typing import Any
from urllib.parse import unquote, urljoin
import uuid

import aiohttp

from .const import (
    ACR,
    API_BASE,
    DCR_CLIENT_ID,
    DCR_CLIENT_SECRET,
    DCR_SOFTWARE_ID,
    IMS_BASE,
    LISTS_PATH,
    REDIRECT_URI,
)

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=30)


class IcaAuthError(Exception):
    """Personnummer/PIN rejected (or the account cannot log in with a PIN)."""


class IcaApiError(Exception):
    """Any other API failure."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp() -> str:
    return _now().strftime("%Y-%m-%dT%H:%M:%SZ")


def _pkce() -> tuple[str, str]:
    verifier = re.sub("[^a-zA-Z0-9]+", "", base64.urlsafe_b64encode(os.urandom(40)).decode())
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return challenge, verifier


def _query_param(location: str, name: str) -> str | None:
    match = re.search(rf"[?&#]{name}=([^&#]+)", location)
    return unquote(match[1]) if match else None


def _hidden_input(html: str, name: str) -> str | None:
    for tag in re.findall(r"<input\b[^>]*>", html, re.IGNORECASE):
        if re.search(rf'name="{name}"', tag) and (value := re.search(r'value="([^"]*)"', tag)):
            return value[1]
    return None


def _jwt_claims(token: str | None) -> dict:
    """Read the claims of a JWT without verifying it (only used for the display name)."""
    try:
        payload = token.split(".")[1]  # type: ignore[union-attr]
        return jsonlib.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (AttributeError, IndexError, ValueError, binascii.Error):
        return {}


class IcaApi:
    """Talks to ICA. Auth state ({"client": ..., "token": ...}) can be persisted and passed back in."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        auth_state: dict | None = None,
        on_auth_update: Callable[[dict], None] | None = None,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._state: dict = dict(auth_state or {})
        self._on_auth_update = on_auth_update
        self._lock = asyncio.Lock()

    @property
    def auth_state(self) -> dict:
        return self._state

    @property
    def first_name(self) -> str | None:
        return _jwt_claims(self._state.get("token", {}).get("id_token")).get("given_name")

    # ------------------------------------------------------------------ auth

    async def _ims(
        self, session: aiohttp.ClientSession, method: str, path_or_url: str, **kwargs: Any
    ) -> tuple[int, str, dict]:
        """One request to ims.icagruppen.se. Returns (status, Location header, JSON or {"_text": html})."""
        url = path_or_url if path_or_url.startswith("http") else f"{IMS_BASE}/{path_or_url}"
        try:
            async with session.request(method, url, timeout=TIMEOUT, **kwargs) as resp:
                text = await resp.text()
                location = urljoin(str(resp.url), resp.headers.get("Location", "")) if "Location" in resp.headers else ""
                try:
                    body = jsonlib.loads(text) if text else {}
                except ValueError:
                    body = {"_text": text}
                if not isinstance(body, dict):
                    body = {"_text": text}
                if resp.status >= 400 and resp.status not in (400, 401):
                    raise IcaApiError(f"{method} {url.split('?')[0]} returned {resp.status}")
                return resp.status, location, body
        except aiohttp.ClientError as err:
            raise IcaApiError(str(err)) from err

    async def _register_client(self, session: aiohttp.ClientSession) -> dict:
        """Register an OAuth client for this installation, like the ICA app does on first start."""
        status, _, body = await self._ims(
            session,
            "POST",
            "oauth/v2/token",
            data={
                "client_id": DCR_CLIENT_ID,
                "client_secret": DCR_CLIENT_SECRET,
                "grant_type": "client_credentials",
                "scope": "dcr",
                "response_type": "token",
            },
        )
        if status != 200 or "access_token" not in body:
            raise IcaApiError(f"Client registration token returned {status}")
        status, _, client = await self._ims(
            session,
            "POST",
            "register",
            json={"software_id": DCR_SOFTWARE_ID},
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        if status not in (200, 201) or not client.get("client_id"):
            raise IcaApiError(f"Client registration returned {status}")
        return {k: client.get(k) for k in ("client_id", "client_secret", "scope")}

    async def login(self) -> None:
        """Full login with personnummer + PIN (OAuth authorization code + PKCE)."""
        # A separate session with its own cookie jar: the login form needs ims.icagruppen.se's cookies between steps.
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar()) as session:
            client = self._state.get("client") or await self._register_client(session)
            challenge, verifier = _pkce()

            status, location, _ = await self._ims(
                session,
                "GET",
                "oauth/v2/authorize",
                params={
                    "client_id": client["client_id"],
                    "scope": client["scope"],
                    "redirect_uri": REDIRECT_URI,
                    "response_type": "code",
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "prompt": "login",
                    "acr": ACR,
                },
                allow_redirects=False,
            )
            if status in (400, 401) and self._state.get("client"):
                # The stored client is no longer accepted: register a new one and start over.
                self._state.pop("client", None)
                return await self.login()
            state = _query_param(location, "state")
            if not location or not state:
                raise IcaApiError(f"Unexpected authorize response ({status})")
            await self._ims(session, "GET", location)

            status, _, body = await self._ims(
                session,
                "POST",
                "authn/authenticate/IcaCustomers",
                data={"userName": self._username, "password": self._password},
            )
            html = body.get("_text", "")
            token = _hidden_input(html, "token")
            if status in (400, 401) or not token:
                # The login form is shown again when personnummer/PIN are wrong.
                raise IcaAuthError
            state = _hidden_input(html, "state") or state

            status, location, _ = await self._ims(
                session,
                "POST",
                "oauth/v2/authorize",
                params={"client_id": client["client_id"], "forceAuthN": "true", "acr": ACR},
                data={"token": token, "state": state},
                allow_redirects=False,
            )
            code = _query_param(location, "code")
            if not code:
                raise IcaAuthError

            status, _, tokens = await self._ims(
                session,
                "POST",
                "oauth/v2/token",
                data={
                    "code": code,
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    "grant_type": "authorization_code",
                    "scope": client["scope"],
                    "response_type": "token",
                    "code_verifier": verifier,
                    "redirect_uri": REDIRECT_URI,
                },
            )
            if status != 200 or "access_token" not in tokens:
                raise IcaApiError(f"Token exchange returned {status}")

        _LOGGER.debug("Logged in to ICA with personnummer + PIN")
        self._set_token(client, tokens)

    async def _refresh(self) -> bool:
        """Get a new access token with the refresh token. False if ICA no longer accepts it."""
        client = self._state.get("client")
        refresh_token = self._state.get("token", {}).get("refresh_token")
        if not client or not refresh_token:
            return False
        basic = base64.b64encode(f"{client['client_id']}:{client['client_secret']}".encode()).decode()
        status, _, tokens = await self._ims(
            self._session,
            "POST",
            "oauth/v2/token",
            data={"grant_type": "refresh_token", "refresh_token": refresh_token},
            headers={"Authorization": f"Basic {basic}"},
        )
        if status != 200 or "access_token" not in tokens:
            _LOGGER.debug("ICA refresh token rejected (%s), logging in again", status)
            return False
        # Keep the old refresh/id token if ICA doesn't send new ones.
        self._set_token(client, {**self._state.get("token", {}), **tokens})
        return True

    def _set_token(self, client: dict, tokens: dict) -> None:
        expires_in = tokens.get("expires_in") or 900
        tokens = {**tokens, "expiry": (_now() + timedelta(seconds=int(expires_in))).isoformat()}
        self._state = {"client": client, "token": tokens}
        if self._on_auth_update:
            self._on_auth_update(self._state)

    def _token_valid(self) -> bool:
        token = self._state.get("token") or {}
        try:
            expiry = datetime.fromisoformat(token["expiry"])
        except (KeyError, TypeError, ValueError):
            return False
        return bool(token.get("access_token")) and _now() < expiry - timedelta(seconds=60)

    async def _access_token(self, force: bool = False) -> str:
        async with self._lock:
            if force or not self._token_valid():
                if not await self._refresh():
                    await self.login()
            return self._state["token"]["access_token"]

    # ------------------------------------------------------------------- API

    async def _request(self, method: str, path: str, json: Any = None, retry: bool = True) -> Any:
        token = await self._access_token()
        try:
            async with self._session.request(
                method,
                f"{API_BASE}/{path}",
                json=json,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=TIMEOUT,
            ) as resp:
                if resp.status == 401 and retry:
                    await self._access_token(force=True)
                    return await self._request(method, path, json, retry=False)
                if resp.status == 401:
                    raise IcaAuthError
                if resp.status == 451:
                    raise IcaApiError("ICA blocks requests from outside Sweden (HTTP 451)")
                if resp.status >= 300:
                    raise IcaApiError(f"{method} {path} returned {resp.status}: {(await resp.text())[:300]}")
                text = await resp.text()
                if not text:
                    return None
                try:
                    return jsonlib.loads(text)
                except ValueError:
                    return text
        except aiohttp.ClientError as err:
            raise IcaApiError(str(err)) from err

    async def validate(self) -> None:
        """Log in from scratch (config flow)."""
        await self.login()

    async def get_lists(self) -> list[dict]:
        data = await self._request("GET", LISTS_PATH)
        if isinstance(data, dict):
            return data.get("shoppingLists") or []
        return data or []

    async def _sync(self, list_id: str, payload: dict) -> None:
        await self._request("POST", f"{LISTS_PATH}/{list_id}/sync", payload)

    async def add_row(self, list_id: str, text: str) -> None:
        row = {
            "offlineId": str(uuid.uuid4()).upper(),
            "productName": text,
            "sourceId": -1,  # negative = free text, not an ICA article
            "isStrikedOver": False,
            "recipes": [],
            "latestChange": _timestamp(),
        }
        await self._sync(list_id, {"createdRows": [row]})

    async def update_row(self, list_id: str, row: dict, **changes: Any) -> None:
        await self._sync(list_id, {"changedRows": [{**row, **changes, "latestChange": _timestamp()}]})

    async def delete_rows(self, list_id: str, row_ids: list[str]) -> None:
        await self._sync(list_id, {"deletedRows": row_ids})
