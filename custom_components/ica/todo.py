"""One to-do entity per ICA shopping list."""
from __future__ import annotations

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IcaConfigEntry
from .api import IcaApiError, IcaAuthError
from .const import DOMAIN
from .coordinator import IcaCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: IcaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    # Lists that no longer exist, including the entities from the old cookie login (other ids), are removed
    # so the new entities get the original entity ids.
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.domain == "todo" and reg_entry.unique_id not in coordinator.data:
            registry.async_remove(reg_entry.entity_id)
    device_registry = dr.async_get(hass)
    device_id = (DOMAIN, entry.unique_id or "ica")
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        if device_id not in device.identifiers:
            device_registry.async_update_device(device.id, remove_config_entry_id=entry.entry_id)

    @callback
    def _add_new() -> None:
        new = [lid for lid in coordinator.data if lid not in known]
        known.update(new)
        if new:
            async_add_entities(IcaTodoList(coordinator, lid) for lid in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


def _quantity(row: dict) -> str | None:
    """'2 st', '500 g' etc. when the row has a quantity (set in the ICA app)."""
    quantity, unit = row.get("quantity"), row.get("unit")
    if quantity is None and not unit:
        return None
    if isinstance(quantity, float) and quantity.is_integer():
        quantity = int(quantity)
    return " ".join(str(part) for part in (quantity, unit) if part not in (None, ""))


class IcaTodoList(CoordinatorEntity[IcaCoordinator], TodoListEntity):
    _attr_has_entity_name = True
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator: IcaCoordinator, list_id: str) -> None:
        super().__init__(coordinator)
        self._list_id = list_id
        self._attr_unique_id = list_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.config_entry.unique_id or "ica")},
            name="ICA",
            manufacturer="ICA",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _list(self) -> dict | None:
        return self.coordinator.data.get(self._list_id)

    @property
    def available(self) -> bool:
        return super().available and self._list is not None

    @property
    def name(self) -> str:
        return (self._list or {}).get("title") or "Shopping list"

    def _rows(self) -> dict[str, dict]:
        return {r["offlineId"]: r for r in (self._list or {}).get("rows", []) if r.get("offlineId")}

    @property
    def todo_items(self) -> list[TodoItem] | None:
        if self._list is None:
            return None
        return [
            TodoItem(
                uid=r["offlineId"],
                summary=r.get("productName") or "",
                status=TodoItemStatus.COMPLETED if r.get("isStrikedOver") else TodoItemStatus.NEEDS_ACTION,
                description=_quantity(r),
            )
            for r in self._list.get("rows", [])
            if r.get("offlineId")
        ]

    async def _call(self, coro) -> None:
        try:
            await coro
        except IcaAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError("ICA login failed, re-authenticate the integration") from err
        except IcaApiError as err:
            raise HomeAssistantError(f"ICA request failed: {err}") from err
        finally:
            await self.coordinator.async_refresh()

    async def async_create_todo_item(self, item: TodoItem) -> None:
        await self._call(self.coordinator.api.add_row(self._list_id, item.summary or ""))

    async def async_update_todo_item(self, item: TodoItem) -> None:
        row = self._rows().get(item.uid)
        if row is None:
            raise HomeAssistantError(f"Item {item.uid} not found in ICA list")
        await self._call(
            self.coordinator.api.update_row(
                self._list_id,
                row,
                productName=item.summary if item.summary is not None else row.get("productName"),
                isStrikedOver=item.status == TodoItemStatus.COMPLETED,
            )
        )

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        await self._call(self.coordinator.api.delete_rows(self._list_id, uids))
