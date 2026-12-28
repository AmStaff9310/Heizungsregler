"""Heizungsregler v2026.12.3 – Knöpfe."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HeizungsreglerEntry
from .entity import HeizungsreglerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeizungsreglerEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    regler = entry.runtime_data
    async_add_entities([JetztHeizen(regler), BlockBeenden(regler), DoppelQuittieren(regler)])


class JetztHeizen(HeizungsreglerEntity, ButtonEntity):
    """Sofort einen Heizblock starten (Pause und Bedarf werden übergangen)."""

    _attr_icon = "mdi:fire"

    def __init__(self, regler) -> None:
        super().__init__(regler, "jetzt_heizen")

    async def async_press(self) -> None:
        self.regler.jetzt_heizen()


class BlockBeenden(HeizungsreglerEntity, ButtonEntity):
    """Laufenden Heizblock sofort beenden."""

    _attr_icon = "mdi:fire-off"

    def __init__(self, regler) -> None:
        super().__init__(regler, "block_beenden")

    async def async_press(self) -> None:
        self.regler.block_beenden()


class DoppelQuittieren(HeizungsreglerEntity, ButtonEntity):
    """Gemeldete Fremdschaltung der Freigabe quittieren."""

    _attr_icon = "mdi:check-decagram"

    def __init__(self, regler) -> None:
        super().__init__(regler, "doppelsteuerung_quittieren")

    async def async_press(self) -> None:
        self.regler.fremd_quittieren()
