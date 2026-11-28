"""Config flow: log in with personnummer + PIN, like the ICA app."""
from __future__ import annotations

from collections.abc import Mapping
import hashlib
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import IcaApi, IcaApiError, IcaAuthError
from .const import CONF_AUTH_STATE, DOMAIN

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)


def _account_id(personnummer: str) -> str:
    """Stable unique id without storing the personnummer itself in it (YYMMDDNNNN, hashed)."""
    digits = re.sub(r"\D", "", personnummer)[-10:]
    return hashlib.sha256(digits.encode()).hexdigest()[:16]


class IcaConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _login(self, user_input: dict[str, Any]) -> tuple[dict | None, IcaApi | None, str | None]:
        data = {CONF_USERNAME: user_input[CONF_USERNAME].strip(), CONF_PASSWORD: user_input[CONF_PASSWORD].strip()}
        api = IcaApi(async_get_clientsession(self.hass), data[CONF_USERNAME], data[CONF_PASSWORD])
        try:
            await api.validate()
        except IcaAuthError:
            return None, None, "invalid_auth"
        except IcaApiError:
            return None, None, "cannot_connect"
        return {**data, CONF_AUTH_STATE: api.auth_state}, api, None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(_account_id(user_input[CONF_USERNAME]))
            self._abort_if_unique_id_configured()
            data, api, error = await self._login(user_input)
            if data and api:
                return self.async_create_entry(
                    title=f"ICA ({api.first_name})" if api.first_name else "ICA",
                    data=data,
                )
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA, {CONF_USERNAME: (user_input or {}).get(CONF_USERNAME, "")}
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            unique_id = _account_id(user_input[CONF_USERNAME])
            # Entries from the old cookie login have no personnummer yet, so any account is accepted for them.
            if CONF_USERNAME in entry.data and unique_id != entry.unique_id:
                return self.async_abort(reason="wrong_account")
            data, _, error = await self._login(user_input)
            if data:
                return self.async_update_reload_and_abort(entry, unique_id=unique_id, data=data)
            errors["base"] = error or "unknown"
        suggested = {CONF_USERNAME: (user_input or entry.data).get(CONF_USERNAME, "")}
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, suggested),
            errors=errors,
        )
