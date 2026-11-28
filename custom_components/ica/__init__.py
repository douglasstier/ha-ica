"""ICA Shopping Lists: each ICA list becomes a native to-do list."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import IcaApi
from .const import CONF_AUTH_STATE
from .coordinator import IcaCoordinator

PLATFORMS = [Platform.TODO]

type IcaConfigEntry = ConfigEntry[IcaCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: IcaConfigEntry) -> bool:
    if CONF_USERNAME not in entry.data:
        # Set up with the old thSessionId cookie: ask for personnummer + PIN instead.
        raise ConfigEntryAuthFailed("Log in with personnummer and PIN")

    @callback
    def _save_auth_state(state: dict) -> None:
        # Persist the OAuth client and tokens so a restart doesn't need a new login.
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_AUTH_STATE: state})

    api = IcaApi(
        async_get_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        entry.data.get(CONF_AUTH_STATE),
        _save_auth_state,
    )
    coordinator = IcaCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: IcaConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
