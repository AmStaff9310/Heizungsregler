"""Heizungsregler v2026.12.3 – Schalter."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF, STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HeizungsreglerEntry
from .const import SCHALTER
from .entity import HeizungsreglerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeizungsreglerEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    regler = entry.runtime_data
    async_add_entities(ReglerSchalter(regler, key) for key in SCHALTER)


class ReglerSchalter(HeizungsreglerEntity, SwitchEntity, RestoreEntity):
    """Ein Schalter des Reglers, bleibt über Neustarts erhalten."""

    def __init__(self, regler, key: str) -> None:
        super().__init__(regler, key)
        self._key = key
        self._attr_icon = SCHALTER[key][1]
        if key != "regler_aktiv":
            self._attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        letzter = await self.async_get_last_state()
        if letzter is not None and letzter.state in (STATE_ON, STATE_OFF):
            self.regler.setze_schalter(self._key, letzter.state == STATE_ON, auswerten=False)

    @property
    def is_on(self) -> bool:
        return self.regler.schalter[self._key]

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.regler.setze_schalter(self._key, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.regler.setze_schalter(self._key, False)
        self.async_write_ha_state()
