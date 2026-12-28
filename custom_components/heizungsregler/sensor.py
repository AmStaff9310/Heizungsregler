"""Heizungsregler v2026.12.3 – Sensoren."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HeizungsreglerEntry
from .const import STATUS_OPTIONEN, TAKT_OPTIONEN
from .entity import HeizungsreglerEntity
from .regler import Heizungsregler


@dataclass(frozen=True, kw_only=True)
class ReglerSensorBeschreibung(SensorEntityDescription):
    """Sensor mit Wert- und Attribut-Funktion."""

    wert: Callable[[Heizungsregler], Any]
    attribute: Callable[[Heizungsregler], dict[str, Any]] | None = None


SENSOREN: tuple[ReglerSensorBeschreibung, ...] = (
    ReglerSensorBeschreibung(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUS_OPTIONEN,
        icon="mdi:state-machine",
        wert=lambda r: r.status,
        attribute=lambda r: r.status_attribute(),
    ),
    ReglerSensorBeschreibung(
        key="grund",
        icon="mdi:comment-question-outline",
        wert=lambda r: r.grund[:255],
    ),
    ReglerSensorBeschreibung(
        key="aussentemperatur",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        wert=lambda r: r.aussen_temp,
        attribute=lambda r: {
            "quelle": r.aussen_quelle,
            "heizgrenze_wert": r.grenz_temp,
            "heizgrenze_quelle": r.grenz_quelle,
            "aussenfuehler_ausgefallen": r.aussen_ausgefallen,
        },
    ),
    ReglerSensorBeschreibung(
        key="raeume_bedarf",
        icon="mdi:home-thermometer",
        state_class=SensorStateClass.MEASUREMENT,
        wert=lambda r: len(r.raeume_mit_bedarf),
        attribute=lambda r: {"raeume": r.raeume_mit_bedarf, "details": r.raeume_info},
    ),
    ReglerSensorBeschreibung(
        key="starts_heute",
        icon="mdi:fire-circle",
        state_class=SensorStateClass.MEASUREMENT,
        wert=lambda r: r.starts_heute,
        attribute=lambda r: {"verlauf": r.verlauf},
    ),
    ReglerSensorBeschreibung(
        key="starts_gestern",
        icon="mdi:history",
        wert=lambda r: r.starts_gestern,
    ),
    ReglerSensorBeschreibung(
        key="starts_stunde",
        icon="mdi:timer-alert-outline",
        state_class=SensorStateClass.MEASUREMENT,
        wert=lambda r: r.starts_letzte_stunde,
    ),
    ReglerSensorBeschreibung(
        key="starts_im_block",
        icon="mdi:counter",
        wert=lambda r: r.starts_im_block,
    ),
    ReglerSensorBeschreibung(
        key="laufzeit_heute",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        wert=lambda r: r.laufzeit_heute_min,
    ),
    ReglerSensorBeschreibung(
        key="minuten_pro_start",
        icon="mdi:timer-outline",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=1,
        wert=lambda r: r.minuten_pro_start,
    ),
    ReglerSensorBeschreibung(
        key="takt_bewertung",
        device_class=SensorDeviceClass.ENUM,
        options=TAKT_OPTIONEN,
        icon="mdi:sine-wave",
        wert=lambda r: r.takt_bewertung,
    ),
    ReglerSensorBeschreibung(
        key="pause_bis",
        device_class=SensorDeviceClass.TIMESTAMP,
        wert=lambda r: r.pause_bis,
    ),
    ReglerSensorBeschreibung(
        key="block_ende",
        device_class=SensorDeviceClass.TIMESTAMP,
        wert=lambda r: r.block_ende_frueh,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HeizungsreglerEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    regler = entry.runtime_data
    async_add_entities(ReglerSensor(regler, b) for b in SENSOREN)


class ReglerSensor(HeizungsreglerEntity, SensorEntity):
    """Sensor des Reglers."""

    entity_description: ReglerSensorBeschreibung

    def __init__(self, regler: Heizungsregler, beschreibung: ReglerSensorBeschreibung) -> None:
        super().__init__(regler, beschreibung.key)
        self.entity_description = beschreibung

    @property
    def native_value(self) -> Any:
        return self.entity_description.wert(self.regler)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attribute is None:
            return None
        return self.entity_description.attribute(self.regler)
