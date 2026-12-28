"""Tests für den Heizungsregler gegen ein echtes Home Assistant."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.heizungsregler.const import DOMAIN

FREIGABE = "input_boolean.therme_frei"
FLAMME = "binary_sensor.flamme"
AUSSEN = "sensor.aussen"
MITTEL = "sensor.aussen_mittel"
WETTER = "weather.visbek"
SICHER = "sensor.treppe_oben"
HAND = "input_select.hand"
BAD = "climate.bad"
WOHN = "climate.wohnzimmer"
KUECHE = "climate.kueche"

DATEN = {
    "freigabe_schalter": FREIGABE,
    "flamme": FLAMME,
    "raeume": [BAD, WOHN, KUECHE],
    "nicht_allein": [BAD],
    "frostschutz_raeume": [BAD, KUECHE],
    "sicherheit_sensor": SICHER,
    "aussen_sensor": AUSSEN,
    "aussen_mittel": MITTEL,
    "wetter": WETTER,
    "hand_umschalter": HAND,
}


def raum(hass, eid, ist, soll, aktion="idle", modus="heat"):
    hass.states.async_set(
        eid,
        modus,
        {
            "current_temperature": ist,
            "temperature": soll,
            "hvac_action": aktion,
            "friendly_name": eid.split(".")[1].capitalize(),
        },
    )


@pytest.fixture
async def anlage(hass: HomeAssistant):
    """Simulierte Therme, Fühler und Thermostate."""
    befehle: list[tuple[str, str, dict]] = []

    async def schalter(call: ServiceCall):
        befehle.append(("switch", call.service, dict(call.data)))
        for eid in call.data["entity_id"] if isinstance(call.data["entity_id"], list) else [call.data["entity_id"]]:
            hass.states.async_set(eid, "on" if call.service == "turn_on" else "off")

    async def soll(call: ServiceCall):
        befehle.append(("climate", call.service, dict(call.data)))
        eids = call.data["entity_id"]
        for eid in eids if isinstance(eids, list) else [eids]:
            alt = hass.states.get(eid)
            attr = dict(alt.attributes)
            attr["temperature"] = call.data["temperature"]
            hass.states.async_set(eid, alt.state, attr)

    await hass.config.async_set_time_zone("Europe/Berlin")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"therme_frei": {}}})
    hass.services.async_register("climate", "set_temperature", soll)

    hass.states.async_set(FLAMME, "off")
    hass.states.async_set(AUSSEN, "9.0")
    hass.states.async_set(MITTEL, "9.5")
    hass.states.async_set(WETTER, "cloudy", {"temperature": 8.0})
    hass.states.async_set(SICHER, "19.5")
    hass.states.async_set(HAND, "Auto")
    raum(hass, BAD, 20.0, 22.0)
    raum(hass, WOHN, 20.5, 21.0)
    raum(hass, KUECHE, 20.6, 21.0)
    return befehle


async def einrichten(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=DATEN, title="Heizungsregler")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def weiter(hass: HomeAssistant, freezer, minuten: float) -> None:
    """Zeit vorspulen und Regler laufen lassen."""
    schritte = max(1, int(minuten * 2))
    for _ in range(schritte):
        freezer.tick(timedelta(minutes=minuten / schritte))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()


def zustand(hass, eid):
    return hass.states.get(eid).state


async def test_config_flow(hass: HomeAssistant, anlage) -> None:
    ergebnis = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert ergebnis["type"] == "form"
    ergebnis = await hass.config_entries.flow.async_configure(ergebnis["flow_id"], DATEN)
    assert ergebnis["type"] == "create_entry"
    assert ergebnis["data"]["raeume"] == [BAD, WOHN, KUECHE]
    await hass.async_block_till_done()
    # zweites Mal mit demselben Schalter wird abgelehnt
    ergebnis = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    ergebnis = await hass.config_entries.flow.async_configure(ergebnis["flow_id"], DATEN)
    assert ergebnis["type"] == "abort"


async def test_entitaeten(hass: HomeAssistant, anlage) -> None:
    await einrichten(hass)
    ids = sorted(hass.states.async_entity_ids())
    eigene = [i for i in ids if "heizungsregler" in i]
    print("\n".join(eigene))
    assert "select.heizungsregler_modus" in eigene
    assert "sensor.heizungsregler_status" in eigene
    assert "number.heizungsregler_heizgrenze" in eigene
    assert zustand(hass, "sensor.heizungsregler_status") == "bereit"
    assert zustand(hass, "number.heizungsregler_heizgrenze") == "15.0"


async def test_block_ablauf(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    # nur Bad braucht Wärme → startet nicht
    raum(hass, BAD, 20.0, 22.0, "heating")
    await weiter(hass, freezer, 15)
    assert zustand(hass, FREIGABE) == "off"
    assert zustand(hass, "sensor.heizungsregler_status") == "bedarf_sammeln"
    # Wohnzimmer kommt dazu → nach 10 min Bedarf Block
    raum(hass, WOHN, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 5)
    assert zustand(hass, FREIGABE) == "off"
    await weiter(hass, freezer, 6)
    assert zustand(hass, FREIGABE) == "on"
    assert zustand(hass, "sensor.heizungsregler_status") == "heizblock"
    assert zustand(hass, "binary_sensor.heizungsregler_heizblock") == "on"
    # Raum-Sollwerte fasst der Regler nicht an
    assert hass.states.get(BAD).attributes["temperature"] == 22.0
    assert hass.states.get(WOHN).attributes["temperature"] == 21.0
    assert not [b for b in anlage if b[0] == "climate"]
    # Brenner läuft lange durch
    hass.states.async_set(FLAMME, "on")
    await weiter(hass, freezer, 25)
    # Räume warm → Block endet nach Mindestlaufzeit
    raum(hass, BAD, 22.1, 22.0, "idle")
    raum(hass, WOHN, 21.2, 21.0, "idle")
    hass.states.async_set(FLAMME, "off")
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "off"
    assert zustand(hass, "sensor.heizungsregler_status") == "bereit"
    assert zustand(hass, "sensor.heizungsregler_brennerstarts_heute") == "1"
    assert float(zustand(hass, "sensor.heizungsregler_brennerlaufzeit_heute")) >= 25


async def test_takt_waechter(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 11)
    assert zustand(hass, FREIGABE) == "on"
    for _ in range(3):
        hass.states.async_set(FLAMME, "on")
        await weiter(hass, freezer, 2)
        hass.states.async_set(FLAMME, "off")
        await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "off"
    status = hass.states.get("sensor.heizungsregler_status")
    assert status.attributes["pause_verlaengerung_min"] == 10
    assert "Takt-Wächter" in status.attributes["letzter_block"]["grund"]
    # Pause 15 + 10 min: nach 20 min noch Pause
    await weiter(hass, freezer, 20)
    assert zustand(hass, FREIGABE) == "off"
    assert zustand(hass, "sensor.heizungsregler_status") == "pause"
    await weiter(hass, freezer, 6)
    assert zustand(hass, FREIGABE) == "on"


async def test_aussen_ersatz_und_heizgrenze(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    hass.states.async_set(AUSSEN, "unavailable")
    hass.states.async_set(MITTEL, "unavailable")
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 11)
    assert zustand(hass, FREIGABE) == "on"
    st = hass.states.get("sensor.heizungsregler_status")
    assert st.attributes["aussen_quelle"] == "Wetter (Ersatz)"
    assert zustand(hass, "binary_sensor.heizungsregler_aussenfuhler_ausgefallen") == "on"
    # warm draußen → nach Mindestlaufzeit aus und Sommer
    hass.states.async_set(WETTER, "sunny", {"temperature": 17.0})
    await weiter(hass, freezer, 21)
    assert zustand(hass, FREIGABE) == "off"
    assert zustand(hass, "sensor.heizungsregler_status") == "sommer"


async def test_sicherheit_und_modus(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    # Auto: Sicherheit Treppenhaus greift
    hass.states.async_set(SICHER, "18.0")
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    hass.states.async_set(SICHER, "19.5")
    await weiter(hass, freezer, 21)
    assert zustand(hass, FREIGABE) == "off"
    # Aus: Treppenhaus kalt reicht NICHT, Räume mit Bedarf auch nicht
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.heizungsregler_modus", "option": "Aus"}, blocking=True,
    )
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    hass.states.async_set(SICHER, "16.0")
    await weiter(hass, freezer, 30)
    assert zustand(hass, FREIGABE) == "off"
    st = hass.states.get("sensor.heizungsregler_status")
    assert st.state == "gesperrt"
    assert "Frostschutz" in st.attributes["grund"]


async def test_frostschutz_urlaub(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.heizungsregler_modus", "option": "Urlaub"}, blocking=True,
    )
    raum(hass, WOHN, 4.0, 21.0, "heating")  # kein Frostraum
    raum(hass, KUECHE, 8.0, 7.0, "idle")
    raum(hass, BAD, 8.0, 7.0, "idle")
    await weiter(hass, freezer, 30)
    assert zustand(hass, FREIGABE) == "off"
    assert zustand(hass, "sensor.heizungsregler_status") == "urlaub"
    # Bad unter 5 °C → Frostschutz-Block
    raum(hass, BAD, 4.6, 7.0, "heating")
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    st = hass.states.get("sensor.heizungsregler_status")
    assert "Frostschutz" in st.attributes["grund"]
    # Wohnzimmer (kein Frostraum) wird nicht angehoben
    assert hass.states.get(WOHN).attributes["temperature"] == 21.0
    # Bad 6 °C: noch in der Hysterese (5 + 2) → weiter
    raum(hass, BAD, 6.0, 7.0, "heating")
    await weiter(hass, freezer, 2)
    assert zustand(hass, FREIGABE) == "on"
    # Bad 7,2 °C → Block endet
    raum(hass, BAD, 7.2, 7.0, "idle")
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "off"


async def test_ein_raum_deutlich_zu_kalt(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    # nur ein Raum, 0,5 K unter Soll → wartet
    raum(hass, KUECHE, 20.5, 21.0, "heating")
    await weiter(hass, freezer, 15)
    assert zustand(hass, FREIGABE) == "off"
    assert zustand(hass, "sensor.heizungsregler_status") == "bedarf_sammeln"
    # 2 K unter Soll → startet allein
    raum(hass, KUECHE, 19.0, 21.0, "heating")
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    assert "zu kalt" in hass.states.get("sensor.heizungsregler_status").attributes["grund"]


async def test_bad_allein_auch_kalt_nicht(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    raum(hass, BAD, 19.0, 22.0, "heating")
    await weiter(hass, freezer, 15)
    assert zustand(hass, FREIGABE) == "off"


async def test_kaminofen_zurueck(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.heizungsregler_kaminofen_dauer", "value": 1}, blocking=True,
    )
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.heizungsregler_modus", "option": "Kaminofen"}, blocking=True,
    )
    await weiter(hass, freezer, 1)
    assert zustand(hass, "sensor.heizungsregler_status") == "kaminofen"
    await weiter(hass, freezer, 61)
    assert zustand(hass, "select.heizungsregler_modus") == "Auto"


async def test_hand_und_von_hand(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    hass.states.async_set(HAND, "Hand On")
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    assert zustand(hass, "sensor.heizungsregler_status") == "hand_an"
    hass.states.async_set(HAND, "Auto")
    await weiter(hass, freezer, 1)
    # Schalter war an → wird als Block übernommen, kein Bedarf → nach Mindestlaufzeit aus
    assert zustand(hass, FREIGABE) == "on"
    await weiter(hass, freezer, 21)
    assert zustand(hass, FREIGABE) == "off"
    # Knopf "Jetzt heizen"
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.heizungsregler_jetzt_heizen"}, blocking=True
    )
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.heizungsregler_block_beenden"}, blocking=True
    )
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "off"


async def test_alte_anhebungen_werden_zurueckgestellt(hass: HomeAssistant, anlage, freezer, hass_storage) -> None:
    """Aus 2026.12.2 übrig gebliebene Sollwert-Anhebungen werden aufgeräumt."""
    entry = MockConfigEntry(domain=DOMAIN, data=DATEN, title="Heizungsregler", entry_id="alt123")
    key = f"{DOMAIN}.alt123"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {
            "anhebungen": {
                WOHN: {"orig": 21.0, "boost": 24.0, "zeit": "2026-12-28T07:00:00+00:00"},
                KUECHE: {"orig": 21.0, "boost": 24.0, "zeit": "2026-12-28T07:00:00+00:00"},
            }
        },
    }
    raum(hass, WOHN, 20.0, 24.0, "heating")   # steht noch auf dem angehobenen Wert
    raum(hass, KUECHE, 20.0, 19.0, "idle")    # Zeitplan hat inzwischen umgestellt
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await weiter(hass, freezer, 1)
    assert hass.states.get(WOHN).attributes["temperature"] == 21.0
    assert hass.states.get(KUECHE).attributes["temperature"] == 19.0
    # danach keine weiteren Sollwert-Befehle
    anzahl = len([b for b in anlage if b[0] == "climate"])
    await weiter(hass, freezer, 30)
    assert len([b for b in anlage if b[0] == "climate"]) == anzahl


async def test_fremdschaltung_durch_automation(hass: HomeAssistant, anlage, freezer) -> None:
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "alias": "Alte Heizung",
                    "id": "alt1",
                    "triggers": [{"trigger": "event", "event_type": "test_alt"}],
                    "actions": [
                        {"action": "input_boolean.turn_on", "target": {"entity_id": FREIGABE}}
                    ],
                }
            ]
        },
    )
    await einrichten(hass)
    await weiter(hass, freezer, 1)
    doppel = hass.states.get("binary_sensor.heizungsregler_doppelsteuerung")
    assert doppel.state == "on"
    assert doppel.attributes["automationen"] == ["Alte Heizung"]
    # Automation schaltet die Therme frei → wird erkannt und zurückgenommen
    hass.bus.async_fire("test_alt")
    await hass.async_block_till_done()
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "off"
    doppel = hass.states.get("binary_sensor.heizungsregler_doppelsteuerung")
    fremd = doppel.attributes["letzte_fremdschaltung"]
    assert fremd["von"] == "Automation „Alte Heizung“"
    assert fremd["zurueckgenommen"] is True
    assert zustand(hass, "sensor.heizungsregler_status") == "bereit"
    # Automation abschalten und Meldung quittieren → keine Doppelsteuerung mehr
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "automation.alte_heizung"}, blocking=True
    )
    await weiter(hass, freezer, 1)
    assert zustand(hass, "binary_sensor.heizungsregler_doppelsteuerung") == "on"
    await hass.services.async_call(
        "button", "press",
        {"entity_id": "button.heizungsregler_doppelsteuerung_quittieren"}, blocking=True,
    )
    await weiter(hass, freezer, 1)
    assert zustand(hass, "binary_sensor.heizungsregler_doppelsteuerung") == "off"


async def test_geraet_selbst_und_person(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    await weiter(hass, freezer, 1)
    # Gerät schaltet von selbst ein (Taster, App, eigener Zeitplan) → zurück
    hass.states.async_set(FREIGABE, "on")
    await hass.async_block_till_done()
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "off"
    doppel = hass.states.get("binary_sensor.heizungsregler_doppelsteuerung")
    assert doppel.state == "on"
    assert "Gerät selbst" in doppel.attributes["letzte_fremdschaltung"]["von"]
    await hass.services.async_call(
        "button", "press",
        {"entity_id": "button.heizungsregler_doppelsteuerung_quittieren"}, blocking=True,
    )
    await weiter(hass, freezer, 25)
    # Person am Dashboard schaltet frei → wird als Block übernommen
    person = await hass.auth.async_create_user("Steffen")
    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": FREIGABE},
        blocking=True, context=Context(user_id=person.id),
    )
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    assert zustand(hass, "sensor.heizungsregler_status") == "heizblock"
    assert zustand(hass, "binary_sensor.heizungsregler_doppelsteuerung") == "off"


async def test_ruecknahme_abschaltbar(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    await hass.services.async_call(
        "switch", "turn_off",
        {"entity_id": "switch.heizungsregler_fremdschaltungen_zurucknehmen"}, blocking=True,
    )
    await weiter(hass, freezer, 1)
    hass.states.async_set(FREIGABE, "on")
    await hass.async_block_till_done()
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    doppel = hass.states.get("binary_sensor.heizungsregler_doppelsteuerung")
    assert doppel.attributes["letzte_fremdschaltung"]["zurueckgenommen"] is False


async def test_neustart_behaelt_zustand(hass: HomeAssistant, anlage, freezer) -> None:
    entry = await einrichten(hass)
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.heizungsregler_mindestlaufzeit", "value": 30}, blocking=True,
    )
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 11)
    assert zustand(hass, FREIGABE) == "on"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert zustand(hass, "number.heizungsregler_mindestlaufzeit") == "30.0"
    assert zustand(hass, "sensor.heizungsregler_status") == "heizblock"
    assert zustand(hass, FREIGABE) == "on"


async def test_tageswechsel(hass: HomeAssistant, anlage, freezer) -> None:
    freezer.move_to("2026-12-28 22:00:00+01:00")
    await einrichten(hass)
    for _ in range(5):
        hass.states.async_set(FLAMME, "on")
        await weiter(hass, freezer, 3)
        hass.states.async_set(FLAMME, "off")
        await weiter(hass, freezer, 3)
    assert zustand(hass, "sensor.heizungsregler_brennerstarts_heute") == "5"
    await weiter(hass, freezer, 125)
    assert zustand(hass, "sensor.heizungsregler_brennerstarts_heute") == "0"
    assert zustand(hass, "sensor.heizungsregler_brennerstarts_gestern") == "5"
    verlauf = hass.states.get("sensor.heizungsregler_brennerstarts_heute").attributes["verlauf"]
    assert verlauf[-1]["datum"] == "2026-12-28"
    assert verlauf[-1]["laufzeit_min"] == pytest.approx(15, abs=0.6)


async def test_langer_brand_kein_takt_und_pause_sinkt(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 11)
    # zwei kurze Starts, dann ein langer → kein Takt-Ende
    for dauer in (2, 2, 15):
        hass.states.async_set(FLAMME, "on")
        await weiter(hass, freezer, dauer)
        hass.states.async_set(FLAMME, "off")
        await weiter(hass, freezer, 1)
    st = hass.states.get("sensor.heizungsregler_status")
    assert zustand(hass, FREIGABE) == "on"
    assert st.attributes["starts_im_block"] == 3


async def test_warmwasser_starts_zaehlen_nicht(hass: HomeAssistant, anlage, freezer) -> None:
    daten = {**DATEN, "warmwasser_ventil": "binary_sensor.ww"}
    hass.states.async_set("binary_sensor.ww", "off")
    entry = MockConfigEntry(domain=DOMAIN, data=daten, title="Heizungsregler")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 11)
    hass.states.async_set("binary_sensor.ww", "on")
    for _ in range(4):
        hass.states.async_set(FLAMME, "on")
        await weiter(hass, freezer, 1)
        hass.states.async_set(FLAMME, "off")
        await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    assert zustand(hass, "sensor.heizungsregler_brennerstarts_heute") == "4"
    assert hass.states.get("sensor.heizungsregler_status").attributes["starts_im_block"] == 0


async def test_optionen_aendern(hass: HomeAssistant, anlage) -> None:
    entry = await einrichten(hass)
    ergebnis = await hass.config_entries.options.async_init(entry.entry_id)
    assert ergebnis["type"] == "form"
    neu = {k: v for k, v in DATEN.items() if k != "hand_umschalter"}
    ergebnis = await hass.config_entries.options.async_configure(ergebnis["flow_id"], neu)
    assert ergebnis["type"] == "create_entry"
    await hass.async_block_till_done()
    assert "hand_umschalter" not in entry.runtime_data.cfg
    assert zustand(hass, "sensor.heizungsregler_status") == "bereit"


async def test_entfernen_loescht_speicher(hass: HomeAssistant, anlage, hass_storage) -> None:
    entry = await einrichten(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{entry.entry_id}" in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


async def test_neustart_mit_fehlenden_thermostaten_beendet_block_nicht(hass: HomeAssistant, anlage, freezer) -> None:
    entry = await einrichten(hass)
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 30)
    assert zustand(hass, FREIGABE) == "on"
    # Thermostate nach Neustart kurz nicht erreichbar
    hass.states.async_set(WOHN, "unavailable")
    hass.states.async_set(KUECHE, "unavailable")
    hass.states.async_set(BAD, "unavailable")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await weiter(hass, freezer, 1)
    assert zustand(hass, FREIGABE) == "on"
    raum(hass, WOHN, 20.2, 24.0, "heating")
    raum(hass, KUECHE, 20.2, 24.0, "heating")
    raum(hass, BAD, 20.0, 22.0, "idle")
    await weiter(hass, freezer, 2)
    assert zustand(hass, FREIGABE) == "on"


async def test_wartetext_mit_uhrzeit(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.6, 21.0, "heating")
    await weiter(hass, freezer, 2)
    grund = hass.states.get("sensor.heizungsregler_status").attributes["grund"]
    assert "Freigabe ab" in grund and "10 min" in grund


async def test_geraet_wieder_erreichbar_ist_keine_fremdschaltung(hass: HomeAssistant, anlage, freezer) -> None:
    await einrichten(hass)
    raum(hass, WOHN, 20.0, 21.0, "heating")
    raum(hass, KUECHE, 20.0, 21.0, "heating")
    await weiter(hass, freezer, 11)
    assert zustand(hass, FREIGABE) == "on"
    # Shelly kurz weg, kommt nach Stromausfall mit "aus" zurück
    hass.states.async_set(FREIGABE, "unavailable")
    await weiter(hass, freezer, 1)
    hass.states.async_set(FREIGABE, "off")
    await hass.async_block_till_done()
    await weiter(hass, freezer, 1)
    # Regler stellt den Block wieder her, keine Meldung
    assert zustand(hass, FREIGABE) == "on"
    assert zustand(hass, "sensor.heizungsregler_status") == "heizblock"
    assert zustand(hass, "binary_sensor.heizungsregler_doppelsteuerung") == "off"
