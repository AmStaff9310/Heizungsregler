"""Heizungsregler v2026.12.3 – Blockbetrieb mit Takt-Wächter für eine Gastherme."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN, ENTFALLENE_KEYS, PLATFORMS, SPEICHER_VERSION
from .regler import Heizungsregler

type HeizungsreglerEntry = ConfigEntry[Heizungsregler]


async def async_setup_entry(hass: HomeAssistant, entry: HeizungsreglerEntry) -> bool:
    """Regler anlegen, Entitäten laden, dann die erste Auswertung starten."""
    _entfallene_entitaeten_entfernen(hass, entry)
    regler = Heizungsregler(hass, entry)
    await regler.async_start()
    entry.runtime_data = regler
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_optionen_geaendert))
    await regler.async_erste_auswertung()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HeizungsreglerEntry) -> bool:
    """Entitäten entladen und Regler stoppen."""
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
    return ok


async def _optionen_geaendert(hass: HomeAssistant, entry: HeizungsreglerEntry) -> None:
    """Nach geänderten Optionen neu laden."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: HeizungsreglerEntry) -> None:
    """Gespeicherten Zustand löschen, wenn der Regler entfernt wird."""
    await Store(hass, SPEICHER_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()


def _entfallene_entitaeten_entfernen(hass: HomeAssistant, entry: HeizungsreglerEntry) -> None:
    """Entitäten älterer Versionen, die es nicht mehr gibt, aus dem Register nehmen."""
    register = er.async_get(hass)
    alte = {f"{entry.entry_id}_{key}" for key in ENTFALLENE_KEYS}
    for eintrag in er.async_entries_for_config_entry(register, entry.entry_id):
        if eintrag.unique_id in alte:
            register.async_remove(eintrag.entity_id)
