"""Heizungsregler v2026.12.3 – Betriebsmodus."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import HeizungsreglerEntry
from .const import MODI
from .entity import HeizungsreglerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeizungsreglerEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([ModusAuswahl(entry.runtime_data)])


class ModusAuswahl(HeizungsreglerEntity, SelectEntity, RestoreEntity):
    """Auto, Eco, Komfort, Kaminofen, Urlaub, Aus."""

    _attr_options = MODI
    _attr_icon = "mdi:thermostat-auto"

    def __init__(self, regler) -> None:
        super().__init__(regler, "modus")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        letzter = await self.async_get_last_state()
        if letzter is not None and letzter.state in MODI:
            self.regler.setze_modus(letzter.state, auswerten=False)

    @property
    def current_option(self) -> str:
        return self.regler.modus

    @property
    def extra_state_attributes(self) -> dict:
        bis = self.regler.kaminofen_bis
        return {"kaminofen_bis": bis.isoformat() if bis else None}

    async def async_select_option(self, option: str) -> None:
        self.regler.setze_modus(option)
        self.async_write_ha_state()
