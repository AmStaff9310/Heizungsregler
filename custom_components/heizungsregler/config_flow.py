"""Heizungsregler v2026.12.2 – Einrichtung über die Oberfläche."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AUSSEN,
    CONF_AUSSEN_MITTEL,
    CONF_FLAMME,
    CONF_FREIGABE,
    CONF_FROSTRAEUME,
    CONF_HAND,
    CONF_KESSELSTATUS,
    CONF_NICHT_ALLEIN,
    CONF_RAEUME,
    CONF_RUECKLAUF,
    CONF_SICHERHEIT,
    CONF_VORLAUF,
    CONF_WETTER,
    CONF_WW_VENTIL,
    DOMAIN,
)

_OPTIONAL = (
    CONF_WW_VENTIL,
    CONF_KESSELSTATUS,
    CONF_VORLAUF,
    CONF_RUECKLAUF,
    CONF_AUSSEN,
    CONF_AUSSEN_MITTEL,
    CONF_WETTER,
    CONF_SICHERHEIT,
    CONF_HAND,
)


def _schema(werte: dict[str, Any]) -> vol.Schema:
    def ent(domain: str | list[str], multiple: bool = False) -> selector.EntitySelector:
        return selector.EntitySelector(
            selector.EntitySelectorConfig(domain=domain, multiple=multiple)
        )

    def opt(key: str) -> vol.Optional:
        wert = werte.get(key)
        return vol.Optional(key, description={"suggested_value": wert} if wert else None)

    return vol.Schema(
        {
            vol.Required(CONF_FREIGABE, default=werte.get(CONF_FREIGABE, vol.UNDEFINED)): ent(
                ["switch", "input_boolean"]
            ),
            vol.Required(CONF_FLAMME, default=werte.get(CONF_FLAMME, vol.UNDEFINED)): ent(
                "binary_sensor"
            ),
            vol.Required(CONF_RAEUME, default=werte.get(CONF_RAEUME, [])): ent(
                "climate", multiple=True
            ),
            vol.Optional(CONF_NICHT_ALLEIN, default=werte.get(CONF_NICHT_ALLEIN, [])): ent(
                "climate", multiple=True
            ),
            vol.Optional(CONF_FROSTRAEUME, default=werte.get(CONF_FROSTRAEUME, [])): ent(
                "climate", multiple=True
            ),
            opt(CONF_SICHERHEIT): ent("sensor"),
            opt(CONF_AUSSEN): ent("sensor"),
            opt(CONF_AUSSEN_MITTEL): ent("sensor"),
            opt(CONF_WETTER): ent("weather"),
            opt(CONF_WW_VENTIL): ent("binary_sensor"),
            opt(CONF_KESSELSTATUS): ent("sensor"),
            opt(CONF_VORLAUF): ent("sensor"),
            opt(CONF_RUECKLAUF): ent("sensor"),
            opt(CONF_HAND): ent(["input_select", "select"]),
        }
    )


def _bereinigen(eingabe: dict[str, Any]) -> dict[str, Any]:
    daten = dict(eingabe)
    for key in _OPTIONAL:
        if not daten.get(key):
            daten.pop(key, None)
    return daten


class HeizungsreglerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung des Heizungsreglers."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fehler: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_RAEUME):
                fehler[CONF_RAEUME] = "keine_raeume"
            else:
                await self.async_set_unique_id(user_input[CONF_FREIGABE])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Heizungsregler", data=_bereinigen(user_input)
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=fehler
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HeizungsreglerOptionsFlow()


class HeizungsreglerOptionsFlow(OptionsFlow):
    """Entitäten nachträglich ändern."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fehler: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_RAEUME):
                fehler[CONF_RAEUME] = "keine_raeume"
            else:
                return self.async_create_entry(data=_bereinigen(user_input))
        aktuell = dict(self.config_entry.options or self.config_entry.data)
        return self.async_show_form(
            step_id="init", data_schema=_schema(user_input or aktuell), errors=fehler
        )
