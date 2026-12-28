"""Heizungsregler v2026.12.3 – Einstellungen als Zahlen."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HeizungsreglerEntry
from .const import EINSTELLUNGEN, Einstellung
from .entity import HeizungsreglerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeizungsreglerEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    regler = entry.runtime_data
    async_add_entities(EinstellungsZahl(regler, e) for e in EINSTELLUNGEN)


class EinstellungsZahl(HeizungsreglerEntity, RestoreNumber):
    """Eine Einstellung des Reglers, bleibt über Neustarts erhalten."""

    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, regler, einstellung: Einstellung) -> None:
        super().__init__(regler, einstellung.key)
        self._e = einstellung
        self._attr_native_min_value = einstellung.minimum
        self._attr_native_max_value = einstellung.maximum
        self._attr_native_step = einstellung.schritt
        self._attr_native_unit_of_measurement = einstellung.einheit
        self._attr_icon = einstellung.icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        letzte = await self.async_get_last_number_data()
        if letzte is not None and letzte.native_value is not None:
            wert = min(max(letzte.native_value, self._e.minimum), self._e.maximum)
            self.regler.setze_wert(self._e.key, wert, auswerten=False)

    @property
    def native_value(self) -> float:
        return self.regler.werte[self._e.key]

    async def async_set_native_value(self, value: float) -> None:
        self.regler.setze_wert(self._e.key, value)
        self.async_write_ha_state()
