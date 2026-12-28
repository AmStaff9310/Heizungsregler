"""Heizungsregler v2026.12.3 – gemeinsame Basis der Entitäten."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, VERSION, signal_update
from .regler import Heizungsregler


class HeizungsreglerEntity(Entity):
    """Basis: ein Gerät „Heizungsregler“, Aktualisierung per Dispatcher."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, regler: Heizungsregler, key: str) -> None:
        self.regler = regler
        self._attr_translation_key = key
        self._attr_unique_id = f"{regler.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, regler.entry.entry_id)},
            name=regler.entry.title,
            manufacturer="Eigenbau",
            model="Blockbetrieb mit Takt-Wächter",
            sw_version=VERSION,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_update(self.regler.entry.entry_id), self._aktualisiert
            )
        )

    @callback
    def _aktualisiert(self) -> None:
        self.async_write_ha_state()
