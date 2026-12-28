"""Heizungsregler v2026.12.3 – Binärsensoren."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HeizungsreglerEntry
from .const import PHASE_BLOCK
from .entity import HeizungsreglerEntity
from .regler import Heizungsregler


@dataclass(frozen=True, kw_only=True)
class ReglerBinaerBeschreibung(BinarySensorEntityDescription):
    """Binärsensor mit Wert-Funktion."""

    wert: Callable[[Heizungsregler], bool]
    attribute: Callable[[Heizungsregler], dict[str, Any]] | None = None


BINAERSENSOREN: tuple[ReglerBinaerBeschreibung, ...] = (
    ReglerBinaerBeschreibung(
        key="heizblock",
        device_class=BinarySensorDeviceClass.HEAT,
        icon="mdi:fire",
        wert=lambda r: r.phase == PHASE_BLOCK,
    ),
    ReglerBinaerBeschreibung(
        key="heizgrenze_frei",
        icon="mdi:thermometer-check",
        wert=lambda r: r.heizgrenze_frei,
    ),
    ReglerBinaerBeschreibung(
        key="aussenfuehler_ausgefallen",
        device_class=BinarySensorDeviceClass.PROBLEM,
        wert=lambda r: r.aussen_ausgefallen,
    ),
    ReglerBinaerBeschreibung(
        key="takt_ziel_verfehlt",
        device_class=BinarySensorDeviceClass.PROBLEM,
        wert=lambda r: r.takt_ziel_verfehlt,
    ),
    ReglerBinaerBeschreibung(
        key="doppelsteuerung",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:call-split",
        wert=lambda r: r.doppelsteuerung,
        attribute=lambda r: r.doppel_attribute(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HeizungsreglerEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    regler = entry.runtime_data
    async_add_entities(ReglerBinaer(regler, b) for b in BINAERSENSOREN)


class ReglerBinaer(HeizungsreglerEntity, BinarySensorEntity):
    """Binärsensor des Reglers."""

    entity_description: ReglerBinaerBeschreibung

    def __init__(self, regler: Heizungsregler, beschreibung: ReglerBinaerBeschreibung) -> None:
        super().__init__(regler, beschreibung.key)
        self.entity_description = beschreibung

    @property
    def is_on(self) -> bool:
        return self.entity_description.wert(self.regler)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attribute is None:
            return None
        return self.entity_description.attribute(self.regler)
