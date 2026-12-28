"""Heizungsregler v2026.12.3 – die eigentliche Regelung.

Blockbetrieb mit Takt-Wächter:
  * Wärmebedarf der Räume sammeln, dann die Therme für einen Block freigeben.
  * Ein Block läuft mindestens die Mindestlaufzeit und endet, wenn kein Raum
    mehr Wärme braucht.
  * Startet der Brenner im Block zu oft neu (Takten), wird der Block beendet
    und die folgende Pause verlängert – das Haus dient als Speicher.

Klare Aufgabenteilung, keine Doppelsteuerung:
  * Die Therme regelt die Vorlauftemperatur selbst (Heizkurve mit ihrem
    Außenfühler), die Thermostate regeln die Räume. Der Regler fasst weder
    Vorlauf noch Raum-Sollwerte an – er schaltet nur die Freigabe.
  * Die Freigabe schaltet nur der Regler. Schaltet sie jemand anderes
    (Automation, Skript, Add-on, das Gerät selbst), wird das erkannt, gemeldet
    und zurückgenommen. Eine Person am Dashboard darf von Hand eingreifen.
  * Automationen und Skripte, die die Freigabe ebenfalls schalten, werden als
    Doppelsteuerung gemeldet (Reparatur-Hinweis und Binärsensor).
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.components.automation import automations_with_entity
from homeassistant.components.script import scripts_with_entity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    BEFEHL_SPERRZEIT_S,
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
    ECO_HEIZGRENZE_MINUS,
    ECO_RAEUME_PLUS,
    EINSTELLUNGEN,
    FREMD_MELDUNG_H,
    FROST_HYSTERESE,
    HAND_AN,
    ISSUE_DOPPEL,
    NOTIFY_FREMD,
    KURZER_BRAND_S,
    HAND_AUS,
    KOMFORT_HEIZGRENZE_PLUS,
    KOMFORT_RAEUME,
    MODI,
    MODI_FROSTSCHUTZ,
    MODI_GESPERRT,
    MODUS_AUTO,
    MODUS_AUS,
    MODUS_ECO,
    MODUS_KAMINOFEN,
    MODUS_KOMFORT,
    MODUS_URLAUB,
    PHASE_BLOCK,
    PHASE_RUHE,
    SCHALTER,
    SPEICHER_VERSION,
    STARTPHASE_S,
    ST_BEDARF,
    ST_BEREIT,
    ST_BLOCK,
    ST_FEHLER,
    ST_GESPERRT,
    ST_HAND_AN,
    ST_HAND_AUS,
    ST_KAMINOFEN,
    ST_PAUSE,
    ST_REGLER_AUS,
    ST_SOMMER,
    ST_URLAUB,
    TAKT_INTERVALL_S,
    VERLAUF_TAGE,
    signal_update,
)

_LOGGER = logging.getLogger(__name__)

_UNGUELTIG = (STATE_UNAVAILABLE, STATE_UNKNOWN, None, "")

# Herkunft einer Schaltung der Freigabe
ART_EIGEN = "eigen"          # vom Regler selbst
ART_NEUTRAL = "neutral"      # nicht beobachtet (z. B. Zustand nach dem Start)
ART_OFFEN = "offen"          # Herkunft wird gerade geprüft
ART_PERSON = "person"        # Person am Dashboard → wird übernommen
ART_UEBERNEHMEN = "uebernehmen"  # fremd, Rücknahme abgeschaltet → wird übernommen
ART_FREMD = "fremd"          # fremd → wird zurückgenommen
ART_WIEDER_DA = "wieder_da"  # Gerät war nicht erreichbar → Regler stellt seinen Zustand her


def _zahl(wert: Any) -> float | None:
    """Wert als Zahl oder None."""
    if wert in _UNGUELTIG:
        return None
    try:
        return float(wert)
    except (TypeError, ValueError):
        return None


def _fmt(wert: float | None, nachkomma: int = 1) -> str:
    """Zahl deutsch formatieren."""
    if wert is None:
        return "–"
    return f"{wert:.{nachkomma}f}".replace(".", ",")


def _iso(zeit: datetime | None) -> str | None:
    return zeit.isoformat() if zeit else None


def _von_iso(text: str | None) -> datetime | None:
    if not text:
        return None
    return dt_util.parse_datetime(text)


class Heizungsregler:
    """Regelt die Freigabe der Therme im Blockbetrieb."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.cfg: dict[str, Any] = dict(entry.options or entry.data)
        self._store: Store = Store(hass, SPEICHER_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._abmelden: list = []
        self._debouncer: Debouncer | None = None
        self._gestartet = False

        # Einstellungen, Schalter, Modus (werden von den Entitäten wiederhergestellt)
        self.werte: dict[str, float] = {e.key: e.standard for e in EINSTELLUNGEN}
        self.schalter: dict[str, bool] = {k: v[0] for k, v in SCHALTER.items()}
        self.modus: str = MODUS_AUTO

        # Zustand (wird gespeichert)
        self.phase: str = PHASE_RUHE
        self.block_start: datetime | None = None
        self.letztes_aus: datetime | None = None
        self.pause_extra_min: float = 0.0
        self.starts_im_block: int = 0
        self.kaminofen_bis: datetime | None = None
        self.anhebungen: dict[str, dict[str, Any]] = {}
        self.bedarf_seit: dict[str, datetime] = {}
        self.heizgrenze_frei: bool = False
        self.sicherheit_aktiv: bool = False
        self.frost_aktiv: bool = False
        self.frost_kalt: list[str] = []
        self.tag: str = dt_util.now().date().isoformat()
        self.starts_heute: int = 0
        self.brenn_s_heute: float = 0.0
        self.flamme_seit: datetime | None = None
        self.letzte_flamme_aus: datetime | None = None
        self.verlauf: list[dict[str, Any]] = []
        self.start_zeiten: deque[datetime] = deque()
        self.letzter_block: dict[str, Any] | None = None
        self.letzte_brenndauer_s: float | None = None
        # Fremdschaltungen der Freigabe und Doppelsteuerung
        self.fremdschaltung: dict[str, Any] | None = None
        self.fremd_quittiert: bool = True
        self.doppel_automationen: list[str] = []
        self.doppel_skripte: list[str] = []

        # Nur im Speicher
        self._gestartet_um: datetime | None = None
        self._letzter_befehl: datetime | None = None
        self._letzter_befehl_an: bool | None = None
        self._manuell_start = False
        self._manuell_ende = False
        self._eigene_kontexte: deque[str] = deque(maxlen=30)
        # Herkunft beobachteter Schaltungen: Kontext-ID → offen/person/fremd/uebernehmen
        self._kontext_art: dict[str, str] = {}
        self._issue_liste: tuple[str, ...] = ()

        # Ergebnis der letzten Auswertung (für die Entitäten)
        self.status: str = ST_BEREIT
        self.grund: str = "Regler startet …"
        self.aussen_temp: float | None = None
        self.aussen_quelle: str | None = None
        self.grenz_temp: float | None = None
        self.grenz_quelle: str | None = None
        self.aussen_ausgefallen: bool = False
        self.raeume_info: list[dict[str, Any]] = []
        self.heizgrenze_aktiv: float = self.werte["heizgrenze"]
        self.raeume_noetig_aktiv: int = int(self.werte["raeume_noetig"])
        self.pause_bis: datetime | None = None
        self.block_ende_frueh: datetime | None = None

    # ------------------------------------------------------------------ Start
    async def async_start(self) -> None:
        """Gespeicherten Zustand laden und Listener anmelden."""
        await self._laden()
        self._debouncer = Debouncer(
            self.hass,
            _LOGGER,
            cooldown=2.0,
            immediate=False,
            function=self._async_auswerten,
        )
        beobachtet = [
            self.cfg.get(CONF_AUSSEN),
            self.cfg.get(CONF_AUSSEN_MITTEL),
            self.cfg.get(CONF_WETTER),
            self.cfg.get(CONF_SICHERHEIT),
            self.cfg.get(CONF_HAND),
            self.cfg.get(CONF_KESSELSTATUS),
            self.cfg.get(CONF_VORLAUF),
            self.cfg.get(CONF_RUECKLAUF),
            *self.cfg.get(CONF_RAEUME, []),
        ]
        beobachtet = [e for e in beobachtet if e]
        self._abmelden.append(
            async_track_state_change_event(self.hass, beobachtet, self._bei_aenderung)
        )
        self._abmelden.append(
            async_track_state_change_event(
                self.hass, [self.cfg[CONF_FREIGABE]], self._bei_freigabe
            )
        )
        if self.cfg.get(CONF_FLAMME):
            self._abmelden.append(
                async_track_state_change_event(
                    self.hass, [self.cfg[CONF_FLAMME]], self._bei_flamme
                )
            )
        self._abmelden.append(
            async_track_time_interval(
                self.hass, self._bei_takt, timedelta(seconds=TAKT_INTERVALL_S)
            )
        )
        self._abmelden.append(
            async_track_time_change(
                self.hass, self._bei_mitternacht, hour=0, minute=0, second=5
            )
        )

    async def async_stop(self) -> None:
        """Listener abmelden und Zustand speichern."""
        for abmelden in self._abmelden:
            abmelden()
        self._abmelden.clear()
        if self._debouncer:
            self._debouncer.async_cancel()
        await self._store.async_save(self._daten())

    async def async_erste_auswertung(self) -> None:
        """Nach dem Anlegen der Entitäten einmal sofort auswerten."""
        self._gestartet = True
        self._gestartet_um = dt_util.utcnow()
        await self._async_auswerten()

    # ------------------------------------------------------------ Speicherung
    async def _laden(self) -> None:
        daten = await self._store.async_load()
        if not daten:
            return
        self.phase = daten.get("phase", PHASE_RUHE)
        self.block_start = _von_iso(daten.get("block_start"))
        self.letztes_aus = _von_iso(daten.get("letztes_aus"))
        self.pause_extra_min = float(daten.get("pause_extra_min", 0.0))
        self.starts_im_block = int(daten.get("starts_im_block", 0))
        self.kaminofen_bis = _von_iso(daten.get("kaminofen_bis"))
        self.anhebungen = dict(daten.get("anhebungen", {}))
        self.heizgrenze_frei = bool(daten.get("heizgrenze_frei", False))
        self.tag = daten.get("tag", self.tag)
        self.starts_heute = int(daten.get("starts_heute", 0))
        self.brenn_s_heute = float(daten.get("brenn_s_heute", 0.0))
        self.flamme_seit = _von_iso(daten.get("flamme_seit"))
        self.letzte_flamme_aus = _von_iso(daten.get("letzte_flamme_aus"))
        self.verlauf = list(daten.get("verlauf", []))[-VERLAUF_TAGE:]
        self.letzter_block = daten.get("letzter_block")
        self.fremdschaltung = daten.get("fremdschaltung")
        self.fremd_quittiert = bool(daten.get("fremd_quittiert", True))
        jetzt = dt_util.utcnow()
        for text in daten.get("start_zeiten", []):
            zeit = _von_iso(text)
            if zeit and jetzt - zeit < timedelta(hours=1):
                self.start_zeiten.append(zeit)
        for eid, text in daten.get("bedarf_seit", {}).items():
            zeit = _von_iso(text)
            if zeit:
                self.bedarf_seit[eid] = zeit

    def _daten(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "block_start": _iso(self.block_start),
            "letztes_aus": _iso(self.letztes_aus),
            "pause_extra_min": self.pause_extra_min,
            "starts_im_block": self.starts_im_block,
            "kaminofen_bis": _iso(self.kaminofen_bis),
            "anhebungen": self.anhebungen,
            "heizgrenze_frei": self.heizgrenze_frei,
            "tag": self.tag,
            "starts_heute": self.starts_heute,
            "brenn_s_heute": self.brenn_s_heute,
            "flamme_seit": _iso(self.flamme_seit),
            "letzte_flamme_aus": _iso(self.letzte_flamme_aus),
            "verlauf": self.verlauf,
            "letzter_block": self.letzter_block,
            "fremdschaltung": self.fremdschaltung,
            "fremd_quittiert": self.fremd_quittiert,
            "start_zeiten": [_iso(z) for z in self.start_zeiten],
            "bedarf_seit": {k: _iso(v) for k, v in self.bedarf_seit.items()},
        }

    @callback
    def _speichern(self) -> None:
        self._store.async_delay_save(self._daten, 10)

    # -------------------------------------------------- Werte von Entitäten
    @callback
    def setze_wert(self, key: str, wert: float, auswerten: bool = True) -> None:
        self.werte[key] = float(wert)
        if auswerten:
            self.anstossen()

    @callback
    def setze_schalter(self, key: str, an: bool, auswerten: bool = True) -> None:
        self.schalter[key] = bool(an)
        if auswerten:
            self.anstossen()

    @callback
    def setze_modus(self, modus: str, auswerten: bool = True) -> None:
        if modus not in MODI:
            return
        alt = self.modus
        self.modus = modus
        if auswerten and modus == MODUS_KAMINOFEN and alt != MODUS_KAMINOFEN:
            self.kaminofen_bis = dt_util.utcnow() + timedelta(
                hours=self.werte["kaminofen_dauer"]
            )
        if modus != MODUS_KAMINOFEN:
            self.kaminofen_bis = None
        if auswerten:
            self._speichern()
            self.anstossen()

    @callback
    def jetzt_heizen(self) -> None:
        self._manuell_start = True
        self._manuell_ende = False
        self.anstossen(sofort=True)

    @callback
    def block_beenden(self) -> None:
        self._manuell_ende = True
        self._manuell_start = False
        self.anstossen(sofort=True)

    @callback
    def fremd_quittieren(self) -> None:
        """Gemeldete Fremdschaltung als gesehen markieren."""
        self.fremd_quittiert = True
        persistent_notification.async_dismiss(self.hass, NOTIFY_FREMD)
        self._speichern()
        self._melden()

    @callback
    def anstossen(self, sofort: bool = False) -> None:
        """Auswertung (entprellt) anstoßen."""
        if not self._gestartet or self._debouncer is None:
            return
        if sofort:
            self.hass.async_create_task(self._async_auswerten())
        else:
            self.hass.async_create_task(self._debouncer.async_call())

    # ------------------------------------------------------------- Ereignisse
    @callback
    def _bei_aenderung(self, event: Event[EventStateChangedData]) -> None:
        self.anstossen()

    @callback
    def _bei_freigabe(self, event: Event[EventStateChangedData]) -> None:
        """Wer hat die Freigabe geschaltet – der Regler, eine Person oder Fremde?"""
        alt: State | None = event.data["old_state"]
        neu: State | None = event.data["new_state"]
        if neu is not None and alt is not None and alt.state in _UNGUELTIG:
            # Gerät meldet sich zurück – niemand hat geschaltet, der Regler gibt vor
            self._art_merken(neu.context.id, ART_WIEDER_DA)
        if (
            alt is None
            or neu is None
            or alt.state in _UNGUELTIG
            or neu.state in _UNGUELTIG
            or alt.state == neu.state
        ):
            self.anstossen()
            return
        ctx = neu.context
        eigener_kontext = ctx.id in self._eigene_kontexte or (
            ctx.parent_id is not None and ctx.parent_id in self._eigene_kontexte
        )
        # Meldet das Gerät erst spät zurück, trägt der Zustand einen neuen
        # Kontext – passt er zum eigenen Befehl der letzten Sekunden, ist er unserer.
        eigene_rueckmeldung = (
            self._letzter_befehl is not None
            and (dt_util.utcnow() - self._letzter_befehl).total_seconds() < BEFEHL_SPERRZEIT_S
            and self._letzter_befehl_an == (neu.state == STATE_ON)
            and ctx.user_id is None
            and ctx.parent_id is None
        )
        if eigener_kontext or eigene_rueckmeldung:
            self._eigene_kontexte.append(ctx.id)
            self.anstossen()
            return
        self._art_merken(ctx.id, ART_OFFEN)
        self.hass.async_create_task(self._fremd_pruefen(neu.state == STATE_ON, ctx))

    def _art_merken(self, kontext_id: str, art: str) -> None:
        self._kontext_art[kontext_id] = art
        while len(self._kontext_art) > 30:
            del self._kontext_art[next(iter(self._kontext_art))]

    async def _quelle(self, ctx: Context) -> tuple[str, bool]:
        """Quelle einer Schaltung bestimmen: (Beschreibung, ist eine Person)."""
        for zustand in self.hass.states.async_all(["automation", "script"]):
            if zustand.context.id in (ctx.id, ctx.parent_id):
                art = "Automation" if zustand.domain == "automation" else "Skript"
                name = zustand.attributes.get("friendly_name", zustand.entity_id)
                return f"{art} „{name}“", False
        if ctx.user_id:
            user = await self.hass.auth.async_get_user(ctx.user_id)
            if user is not None and not user.system_generated:
                return f"{user.name} (von Hand)", True
            name = user.name if user is not None else "unbekannter Dienst"
            return f"{name} (Add-on oder Dienst, z. B. Node-RED)", False
        if ctx.parent_id:
            return "Automation oder Skript", False
        return "das Gerät selbst (Taster, Hersteller-App, eigener Zeitplan)", False

    async def _fremd_pruefen(self, an: bool, ctx: Context) -> None:
        art = ART_FREMD
        try:
            quelle, person = await self._quelle(ctx)
            if person:
                art = ART_PERSON  # Person am Dashboard: wird übernommen
            elif not self.schalter["fremd_zuruecknehmen"] or not self.schalter["regler_aktiv"]:
                art = ART_UEBERNEHMEN
                self._fremd_merken(an, quelle, zurueck=False)
            else:
                # zurück auf den Zustand, den Regler bzw. Handbetrieb vorgeben
                self._fremd_merken(an, quelle, zurueck=True)
        finally:
            if ctx.id in self._kontext_art:
                self._kontext_art[ctx.id] = art
            self.anstossen(sofort=True)

    def _schalter_art(self, zustand: State) -> str:
        """Herkunft des aktuellen Schalterzustands."""
        ctx = zustand.context
        if ctx.id in self._eigene_kontexte or (
            ctx.parent_id is not None and ctx.parent_id in self._eigene_kontexte
        ):
            return ART_EIGEN
        alter_s = (dt_util.utcnow() - zustand.last_changed).total_seconds()
        if ctx.id in self._kontext_art:
            art = self._kontext_art[ctx.id]
            # eine Prüfung, die nicht fertig wird, darf die Regelung nicht aufhalten
            return ART_NEUTRAL if art == ART_OFFEN and alter_s > 60 else art
        if (
            self._letzter_befehl is not None
            and abs((zustand.last_changed - self._letzter_befehl).total_seconds()) < BEFEHL_SPERRZEIT_S
            and self._letzter_befehl_an == (zustand.state == STATE_ON)
            and ctx.user_id is None
            and ctx.parent_id is None
        ):
            return ART_EIGEN  # späte Rückmeldung des Geräts auf unseren Befehl
        if (
            self._gestartet_um is not None
            and zustand.last_changed > self._gestartet_um
            and alter_s <= 60
        ):
            # gerade geschaltet, die Herkunft ist noch nicht geprüft
            return ART_OFFEN
        return ART_NEUTRAL

    def _fremd_merken(self, an: bool, quelle: str, zurueck: bool) -> None:
        jetzt = dt_util.utcnow()
        self.fremdschaltung = {
            "zeit": _iso(jetzt),
            "von": quelle,
            "aktion": "eingeschaltet" if an else "ausgeschaltet",
            "zurueckgenommen": zurueck,
        }
        self.fremd_quittiert = False
        uhr = dt_util.as_local(jetzt).strftime("%H:%M")
        text = (
            f"Die Freigabe der Therme wurde um {uhr} Uhr von {quelle} "
            f"{'eingeschaltet' if an else 'ausgeschaltet'}."
        )
        text += (
            " Der Heizungsregler hat das zurückgenommen – die Freigabe schaltet nur er."
            if zurueck
            else " Der Heizungsregler hat die Schaltung übernommen."
        )
        _LOGGER.warning("Fremdschaltung der Freigabe: %s", text)
        persistent_notification.async_create(
            self.hass, text, title="Heizungsregler: Fremdschaltung", notification_id=NOTIFY_FREMD
        )
        self._speichern()

    @property
    def fremd_aktiv(self) -> bool:
        """Eine nicht quittierte Fremdschaltung der letzten 24 Stunden."""
        if self.fremd_quittiert or not self.fremdschaltung:
            return False
        zeit = _von_iso(self.fremdschaltung.get("zeit"))
        return zeit is not None and dt_util.utcnow() - zeit < timedelta(hours=FREMD_MELDUNG_H)

    @property
    def doppelsteuerung(self) -> bool:
        return bool(self.doppel_automationen or self.doppel_skripte or self.fremd_aktiv)

    def _doppel_pruefen(self) -> None:
        """Automationen und Skripte suchen, die die Freigabe ebenfalls schalten."""
        eid = self.cfg[CONF_FREIGABE]

        def name(e: str) -> str:
            zustand = self._zustand(e)
            return zustand.attributes.get("friendly_name", e) if zustand else e

        autos = sorted(
            name(e) for e in automations_with_entity(self.hass, eid)
            if self.hass.states.is_state(e, STATE_ON)
        )
        skripte = sorted(name(e) for e in scripts_with_entity(self.hass, eid))
        self.doppel_automationen, self.doppel_skripte = autos, skripte
        liste = tuple([f"Automation „{n}“" for n in autos] + [f"Skript „{n}“" for n in skripte])
        if liste == self._issue_liste:
            return
        self._issue_liste = liste
        if liste:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_DOPPEL,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_DOPPEL,
                translation_placeholders={
                    "schalter": eid,
                    "liste": ", ".join(liste),
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_DOPPEL)

    @callback
    def _bei_takt(self, _jetzt: datetime) -> None:
        if self._gestartet:
            self.hass.async_create_task(self._async_auswerten())

    @callback
    def _bei_mitternacht(self, _jetzt: datetime) -> None:
        self._tageswechsel(dt_util.utcnow())
        self._melden()

    @callback
    def _bei_flamme(self, event: Event[EventStateChangedData]) -> None:
        alt: State | None = event.data["old_state"]
        neu: State | None = event.data["new_state"]
        if neu is None:
            return
        jetzt = dt_util.utcnow()
        self._tageswechsel(jetzt)
        if neu.state == STATE_ON and alt is not None and alt.state == "off":
            self.starts_heute += 1
            self.start_zeiten.append(jetzt)
            self.flamme_seit = jetzt
            ww = self.cfg.get(CONF_WW_VENTIL)
            warmwasser = bool(ww) and self.hass.states.is_state(ww, STATE_ON)
            if self.phase == PHASE_BLOCK and not warmwasser:
                self.starts_im_block += 1
        elif neu.state == "off" and alt is not None and alt.state == STATE_ON:
            self._brand_beenden(jetzt)
        self._speichern()
        self.anstossen()

    def _brand_beenden(self, jetzt: datetime) -> None:
        """Brennerlauf abschließen (Laufzeit und Dauer des letzten Brands)."""
        if self.flamme_seit:
            dauer = max(0.0, (jetzt - self.flamme_seit).total_seconds())
            self.brenn_s_heute += dauer
            self.letzte_brenndauer_s = dauer
            self.letzte_flamme_aus = jetzt
        self.flamme_seit = None

    def _flamme_abgleichen(self, jetzt: datetime) -> None:
        """Flammenzustand mit der Buchhaltung abgleichen.

        Der Zustand steht schon im Zustandsspeicher, bevor der Listener läuft –
        so sieht die Auswertung nie einen beendeten Brand mit alter Dauer.
        """
        flamme = self._zustand(self.cfg.get(CONF_FLAMME))
        if flamme is None:
            return
        if flamme.state == "off" and self.flamme_seit:
            self._brand_beenden(jetzt)

    def _tageswechsel(self, jetzt: datetime) -> None:
        heute = dt_util.as_local(jetzt).date().isoformat()
        if heute == self.tag:
            return
        brenn = self.brenn_s_heute
        if self.flamme_seit:
            mitternacht = dt_util.start_of_local_day(dt_util.as_local(jetzt))
            mitternacht_utc = dt_util.as_utc(mitternacht)
            if self.flamme_seit < mitternacht_utc:
                brenn += (mitternacht_utc - self.flamme_seit).total_seconds()
                self.flamme_seit = mitternacht_utc
        self.verlauf.append(
            {
                "datum": self.tag,
                "starts": self.starts_heute,
                "laufzeit_min": round(brenn / 60, 1),
            }
        )
        self.verlauf = self.verlauf[-VERLAUF_TAGE:]
        self.tag = heute
        self.starts_heute = 0
        self.brenn_s_heute = 0.0
        self._speichern()

    # --------------------------------------------------------------- Messwerte
    def _zustand(self, eid: str | None) -> State | None:
        if not eid:
            return None
        return self.hass.states.get(eid)

    def _messwert(self, eid: str | None) -> float | None:
        zustand = self._zustand(eid)
        return _zahl(zustand.state) if zustand else None

    def _wetter_temp(self) -> float | None:
        zustand = self._zustand(self.cfg.get(CONF_WETTER))
        if zustand is None or zustand.state in _UNGUELTIG:
            return None
        return _zahl(zustand.attributes.get("temperature"))

    def _aussen(self) -> None:
        """Außentemperatur für Heizgrenze (Mittel) und aktuell bestimmen."""
        mittel = self._messwert(self.cfg.get(CONF_AUSSEN_MITTEL))
        aktuell = self._messwert(self.cfg.get(CONF_AUSSEN))
        wetter = self._wetter_temp() if self.schalter["aussen_ersatz"] else None
        self.aussen_ausgefallen = bool(self.cfg.get(CONF_AUSSEN)) and aktuell is None

        if mittel is not None:
            self.grenz_temp, self.grenz_quelle = mittel, "Mittel 12 h"
        elif aktuell is not None:
            self.grenz_temp, self.grenz_quelle = aktuell, "Außenfühler"
        elif wetter is not None:
            self.grenz_temp, self.grenz_quelle = wetter, "Wetter (Ersatz)"
        else:
            self.grenz_temp, self.grenz_quelle = None, None

        if aktuell is not None:
            self.aussen_temp, self.aussen_quelle = aktuell, "Außenfühler"
        elif wetter is not None:
            self.aussen_temp, self.aussen_quelle = wetter, "Wetter (Ersatz)"
        elif mittel is not None:
            self.aussen_temp, self.aussen_quelle = mittel, "Mittel 12 h"
        else:
            self.aussen_temp, self.aussen_quelle = None, None

    def _raeume(self, jetzt: datetime) -> list[dict[str, Any]]:
        """Wärmebedarf je Raum."""
        nicht_allein = set(self.cfg.get(CONF_NICHT_ALLEIN, []))
        frost = set(self.cfg.get(CONF_FROSTRAEUME) or self.cfg.get(CONF_RAEUME, []))
        ergebnis = []
        for eid in self.cfg.get(CONF_RAEUME, []):
            zustand = self._zustand(eid)
            name = eid
            modus = None
            ist = soll = None
            aktion = None
            if zustand is not None:
                name = zustand.attributes.get("friendly_name", eid)
                modus = zustand.state
                ist = _zahl(zustand.attributes.get("current_temperature"))
                soll = _zahl(zustand.attributes.get("temperature"))
                aktion = zustand.attributes.get("hvac_action")
            anhebung = self.anhebungen.get(eid)
            soll_eigen = anhebung["orig"] if anhebung else soll
            bedarf = False
            if modus in _UNGUELTIG:
                # Thermostat gerade nicht erreichbar (z. B. nach Neustart):
                # letzten bekannten Bedarf behalten statt ihn zu verwerfen
                bedarf = eid in self.bedarf_seit
            elif modus != "off":
                if anhebung:
                    bedarf = ist is not None and soll_eigen is not None and ist < soll_eigen
                elif aktion is not None:
                    bedarf = aktion == "heating"
                else:
                    bedarf = ist is not None and soll is not None and ist < soll - 0.3
            if bedarf:
                self.bedarf_seit.setdefault(eid, jetzt)
            else:
                self.bedarf_seit.pop(eid, None)
            ergebnis.append(
                {
                    "entity_id": eid,
                    "name": name,
                    "ist": ist,
                    "soll": soll_eigen,
                    "modus": modus,
                    "bedarf": bedarf,
                    "seit": _iso(self.bedarf_seit.get(eid)),
                    "wohnraum": eid not in nicht_allein,
                    "abweichung": (
                        round(soll_eigen - ist, 1)
                        if soll_eigen is not None and ist is not None
                        else None
                    ),
                    "frostraum": eid in frost,
                }
            )
        return ergebnis

    # ----------------------------------------------------------- Befehle
    async def _schalte(self, an: bool) -> None:
        eid = self.cfg[CONF_FREIGABE]
        zustand = self._zustand(eid)
        if zustand is None or zustand.state in _UNGUELTIG:
            return
        if (zustand.state == STATE_ON) == an:
            return
        self._letzter_befehl = dt_util.utcnow()
        self._letzter_befehl_an = an
        ctx = Context()
        self._eigene_kontexte.append(ctx.id)
        await self.hass.services.async_call(
            eid.split(".")[0],
            "turn_on" if an else "turn_off",
            {"entity_id": eid},
            blocking=False,
            context=ctx,
        )

    async def _setze_soll(self, eid: str, temperatur: float) -> None:
        await self.hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": eid, "temperature": round(temperatur, 1)},
            blocking=False,
        )

    def _block_start(self, jetzt: datetime, grund: str) -> None:
        self.phase = PHASE_BLOCK
        self.block_start = jetzt
        self.starts_im_block = 0
        _LOGGER.info("Heizblock startet: %s", grund)

    def _block_ende(self, jetzt: datetime, getaktet: bool, grund: str) -> None:
        dauer_min = (jetzt - self.block_start).total_seconds() / 60 if self.block_start else 0
        self.letzter_block = {
            "start": _iso(self.block_start),
            "ende": _iso(jetzt),
            "dauer_min": round(dauer_min, 1),
            "brennerstarts": self.starts_im_block,
            "grund": grund,
        }
        plus = self.werte["pause_plus"]
        grenze = max(0.0, self.werte["pause_max"] - self.werte["mindestpause"])
        if getaktet and self.schalter["pause_verlaengern"]:
            self.pause_extra_min = min(grenze, self.pause_extra_min + plus)
        elif self.starts_im_block <= 2:
            self.pause_extra_min = max(0.0, self.pause_extra_min - plus)
        if not self.schalter["pause_verlaengern"]:
            self.pause_extra_min = 0.0
        self.phase = PHASE_RUHE
        self.letztes_aus = jetzt
        self.block_start = None
        _LOGGER.info("Heizblock endet: %s", grund)

    async def _alte_anhebungen_zuruecknehmen(self) -> None:
        """Sollwert-Anhebungen aus Version 2026.12.2 und älter zurückstellen.

        Der Regler fasst Raum-Sollwerte nicht mehr an. Steht ein Thermostat noch
        auf dem angehobenen Wert, bekommt er seinen alten Sollwert zurück; wurde
        der Sollwert inzwischen geändert, bleibt er, wie er ist.
        """
        if not self.anhebungen:
            return
        for eid in list(self.anhebungen):
            eintrag = self.anhebungen[eid]
            zustand = self._zustand(eid)
            if zustand is None or zustand.state in _UNGUELTIG or zustand.state == "off":
                continue  # später noch einmal versuchen
            soll = _zahl(zustand.attributes.get("temperature"))
            if soll is None:
                continue
            if abs(soll - eintrag["boost"]) < 0.05:
                await self._setze_soll(eid, eintrag["orig"])
            del self.anhebungen[eid]
        self._speichern()

    # ---------------------------------------------------------- Auswertung
    async def _async_auswerten(self) -> None:
        try:
            await self._auswerten()
        except Exception:  # noqa: BLE001 – Regelung darf nie stehen bleiben
            _LOGGER.exception("Fehler in der Heizungsregelung")
        self._melden()

    async def _auswerten(self) -> None:
        jetzt = dt_util.utcnow()
        self._tageswechsel(jetzt)
        while self.start_zeiten and jetzt - self.start_zeiten[0] > timedelta(hours=1):
            self.start_zeiten.popleft()

        self._flamme_abgleichen(jetzt)
        self._aussen()
        self.raeume_info = self._raeume(jetzt)
        self._doppel_pruefen()
        await self._alte_anhebungen_zuruecknehmen()
        w = self.werte

        # Modus: Kaminofen läuft ab
        if (
            self.modus == MODUS_KAMINOFEN
            and self.kaminofen_bis
            and jetzt >= self.kaminofen_bis
            and self.schalter["kaminofen_zurueck"]
        ):
            self.modus = MODUS_AUTO
            self.kaminofen_bis = None
            async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))

        heizgrenze = w["heizgrenze"]
        noetig = int(w["raeume_noetig"])
        if self.modus == MODUS_ECO:
            heizgrenze -= ECO_HEIZGRENZE_MINUS
            noetig += ECO_RAEUME_PLUS
        elif self.modus == MODUS_KOMFORT:
            heizgrenze += KOMFORT_HEIZGRENZE_PLUS
            noetig = KOMFORT_RAEUME
        self.heizgrenze_aktiv = heizgrenze
        self.raeume_noetig_aktiv = noetig

        # Heizgrenze mit Hysterese
        if self.grenz_temp is None:
            self.heizgrenze_frei = True
        elif self.heizgrenze_frei:
            self.heizgrenze_frei = self.grenz_temp <= heizgrenze + w["hysterese"]
        else:
            self.heizgrenze_frei = self.grenz_temp < heizgrenze

        # Sicherheit (Frostschutz Haus)
        sicher_temp = self._messwert(self.cfg.get(CONF_SICHERHEIT))
        if sicher_temp is None:
            self.sicherheit_aktiv = False
        elif self.sicherheit_aktiv:
            self.sicherheit_aktiv = sicher_temp < w["sicherheit_temp"] + 0.3
        else:
            self.sicherheit_aktiv = sicher_temp < w["sicherheit_temp"]

        # Frostschutz (nur in Urlaub und Aus): ausgewählte Räume unter Frostgrenze
        frost_grenze = w["frostschutz_temp"] + (FROST_HYSTERESE if self.frost_aktiv else 0.0)
        kalt_raeume = [
            r for r in self.raeume_info
            if r["frostraum"] and r["ist"] is not None and r["ist"] < frost_grenze
        ]
        self.frost_aktiv = bool(kalt_raeume)
        self.frost_kalt = [r["name"] for r in kalt_raeume]

        # Raumbedarf
        verzoegerung = timedelta(minutes=w["bedarf_verzoegerung"])
        lang = [
            r for r in self.raeume_info
            if r["bedarf"] and jetzt - self.bedarf_seit.get(r["entity_id"], jetzt) >= verzoegerung
        ]
        anzahl = len(lang)
        wohn = len([r for r in lang if r["wohnraum"]])
        allein = self.schalter["allein_starten"]
        kalt = self.aussen_temp is not None and self.aussen_temp < w["kaelteregel"]
        wohn_ok = wohn >= 1 or (allein and anzahl >= 1)
        einzel_grenze = w["einzelraum_abweichung"]
        einzel = [
            r for r in lang
            if einzel_grenze > 0
            and r["abweichung"] is not None
            and r["abweichung"] >= einzel_grenze
            and (r["wohnraum"] or allein)
        ]
        bedarf_ok = wohn_ok and (anzahl >= noetig or (kalt and wohn >= 1) or bool(einzel))
        irgendein_bedarf = any(r["bedarf"] for r in self.raeume_info)
        namen = [r["name"] for r in self.raeume_info if r["bedarf"]]

        # Freigabe-Schalter
        frei_zustand = self._zustand(self.cfg[CONF_FREIGABE])
        schalter_an = frei_zustand is not None and frei_zustand.state == STATE_ON
        schalter_ok = frei_zustand is not None and frei_zustand.state not in _UNGUELTIG
        art = self._schalter_art(frei_zustand) if frei_zustand is not None else ART_NEUTRAL
        befehl_frisch = (
            self._letzter_befehl is not None
            and (jetzt - self._letzter_befehl).total_seconds() < BEFEHL_SPERRZEIT_S
        )

        # Regler aus
        if not self.schalter["regler_aktiv"]:
            self.status = ST_REGLER_AUS
            self.grund = "Regler ausgeschaltet – die Therme wird nicht geschaltet"
            self.phase = PHASE_RUHE
            self._manuell_start = self._manuell_ende = False
            self._zeiten(jetzt)
            self._speichern()
            return

        if not schalter_ok:
            self.status = ST_FEHLER
            self.grund = "Freigabe-Schalter der Therme nicht erreichbar"
            self._zeiten(jetzt)
            return

        # Handbetrieb über den bisherigen Umschalter
        hand = self._zustand(self.cfg.get(CONF_HAND))
        if hand is not None and hand.state in (HAND_AN, HAND_AUS):
            an = hand.state == HAND_AN
            self.status = ST_HAND_AN if an else ST_HAND_AUS
            self.grund = "Handbetrieb: Therme dauerhaft " + ("frei" if an else "gesperrt")
            self.phase = PHASE_RUHE
            self._manuell_start = self._manuell_ende = False
            if art != ART_OFFEN:
                await self._schalte(an)
            self._zeiten(jetzt)
            self._speichern()
            return

        gesperrt = self.modus in MODI_GESPERRT
        frostmodus = self.modus in MODI_FROSTSCHUTZ
        # Schutz: in Urlaub/Aus nur Frostschutz, sonst Sicherheitsfühler
        schutz = self.frost_aktiv if frostmodus else self.sicherheit_aktiv
        start_gewuenscht = schutz or (
            not gesperrt and self.heizgrenze_frei and bedarf_ok
        )
        weiter_gewuenscht = schutz or (
            not gesperrt and self.heizgrenze_frei and irgendein_bedarf
        )

        # Abgleich mit dem echten Schalter (Bedienung von Hand am Dashboard).
        # Fremdschaltungen werden nicht übernommen, sondern zurückgenommen.
        if art not in (ART_FREMD, ART_OFFEN, ART_WIEDER_DA) and not befehl_frisch:
            if self.phase == PHASE_BLOCK and not schalter_an:
                self._block_ende(jetzt, False, "Therme von Hand gesperrt")
            elif self.phase != PHASE_BLOCK and schalter_an:
                self._block_start(jetzt, "Therme von Hand freigegeben")

        pause_bis = None
        if self.letztes_aus:
            pause_bis = self.letztes_aus + timedelta(
                minutes=w["mindestpause"] + self.pause_extra_min
            )

        if self.phase == PHASE_BLOCK:
            laufzeit = jetzt - self.block_start if self.block_start else timedelta(0)
            mindest = timedelta(minutes=w["mindestlaufzeit"])
            flamme = self._zustand(self.cfg.get(CONF_FLAMME))
            flamme_aus = flamme is not None and flamme.state == "off"
            kurz = (
                self.letzte_brenndauer_s is not None
                and self.letzte_brenndauer_s < KURZER_BRAND_S
            )
            getaktet = (
                self.starts_im_block >= w["max_starts_block"] and flamme_aus and kurz
            )
            if self._manuell_ende:
                self._block_ende(jetzt, False, "von Hand beendet")
            elif gesperrt and not schutz:
                self._block_ende(jetzt, False, f"Modus {self.modus}")
            elif getaktet and not schutz:
                self._block_ende(
                    jetzt, True, f"Takt-Wächter: {self.starts_im_block} Brennerstarts im Block"
                )
            elif (
                laufzeit >= mindest
                and not weiter_gewuenscht
                and not self._in_startphase(jetzt)
            ):
                self._block_ende(jetzt, False, "kein Raum braucht mehr Wärme")
        else:
            if self._manuell_start:
                self._block_start(jetzt, "Jetzt heizen (von Hand)")
            elif start_gewuenscht and (
                pause_bis is None or jetzt >= pause_bis or schutz
            ):
                self._block_start(
                    jetzt,
                    ("Frostschutz" if frostmodus else "Sicherheit")
                    if schutz
                    else (
                        f"{einzel[0]['name']} {einzel[0]['abweichung']} K unter Soll"
                        if einzel and anzahl < noetig
                        else f"{anzahl} Räume mit Bedarf"
                    ),
                )
        self._manuell_start = self._manuell_ende = False

        im_block = self.phase == PHASE_BLOCK
        if art != ART_OFFEN:
            await self._schalte(im_block)

        # Status und Begründung
        if self.letztes_aus:
            pause_bis = self.letztes_aus + timedelta(
                minutes=w["mindestpause"] + self.pause_extra_min
            )
        aussen_txt = (
            f"außen {_fmt(self.grenz_temp)} °C ({self.grenz_quelle})"
            if self.grenz_temp is not None
            else "keine Außentemperatur"
        )
        if im_block:
            self.status = ST_BLOCK
            if frostmodus and self.frost_aktiv:
                self.grund = (
                    f"Frostschutz: {', '.join(self.frost_kalt)} unter "
                    f"{_fmt(w['frostschutz_temp'])} °C"
                )
            elif self.sicherheit_aktiv:
                self.grund = (
                    f"Sicherheit: {_fmt(sicher_temp)} °C liegt unter {_fmt(w['sicherheit_temp'])} °C"
                )
            elif einzel and len(namen) < noetig:
                self.grund = (
                    f"{einzel[0]['name']} ist {_fmt(einzel[0]['abweichung'])} K zu kalt · {aussen_txt}"
                )
            elif namen:
                self.grund = f"{len(namen)} Räume brauchen Wärme · {aussen_txt}"
            else:
                self.grund = "Mindestlaufzeit des Blocks läuft"
        elif gesperrt:
            self.status = {
                MODUS_KAMINOFEN: ST_KAMINOFEN,
                MODUS_URLAUB: ST_URLAUB,
                MODUS_AUS: ST_GESPERRT,
            }[self.modus]
            if self.modus == MODUS_KAMINOFEN and self.kaminofen_bis:
                bis = dt_util.as_local(self.kaminofen_bis).strftime("%H:%M")
                self.grund = f"Kaminofen-Modus bis {bis} Uhr – Therme gesperrt"
            else:
                frost_namen = [
                    r["name"] for r in self.raeume_info if r["frostraum"]
                ]
                self.grund = (
                    f"Modus {self.modus} – Therme aus, nur Frostschutz unter "
                    f"{_fmt(w['frostschutz_temp'])} °C ({', '.join(frost_namen)})"
                )
        elif not self.heizgrenze_frei:
            self.status = ST_SOMMER
            self.grund = f"Über der Heizgrenze: {aussen_txt}, Grenze {_fmt(heizgrenze)} °C"
        elif start_gewuenscht and pause_bis and jetzt < pause_bis:
            self.status = ST_PAUSE
            bis = dt_util.as_local(pause_bis).strftime("%H:%M")
            self.grund = f"Pause bis {bis} Uhr, dann Freigabe ({anzahl} Räume mit Bedarf)"
        elif irgendein_bedarf:
            self.status = ST_BEDARF
            wartend = [
                self.bedarf_seit[r["entity_id"]] + verzoegerung
                for r in self.raeume_info
                if r["bedarf"] and r["entity_id"] in self.bedarf_seit
                and jetzt - self.bedarf_seit[r["entity_id"]] < verzoegerung
            ]
            raum_txt = "1 Raum braucht" if len(namen) == 1 else f"{len(namen)} Räume brauchen"
            if anzahl and not wohn_ok:
                self.grund = f"{raum_txt} Wärme – das Bad allein startet die Therme nicht"
            elif wartend and len(namen) >= noetig:
                frei_ab = min(wartend)
                if pause_bis and pause_bis > frei_ab:
                    frei_ab = pause_bis
                ab = dt_util.as_local(frei_ab).strftime("%H:%M")
                self.grund = (
                    f"{raum_txt} Wärme – Freigabe ab {ab} Uhr "
                    f"(Bedarf muss {int(w['bedarf_verzoegerung'])} min anstehen)"
                )
            else:
                self.grund = f"{raum_txt} Wärme – warte auf {noetig} Räume oder einen deutlich zu kalten"

        else:
            self.status = ST_BEREIT
            self.grund = f"Kein Raum braucht Wärme · {aussen_txt}"
        self._zeiten(jetzt)
        self._speichern()

    def _in_startphase(self, jetzt: datetime) -> bool:
        """Kurz nach dem Start sind noch nicht alle Thermostate gemeldet."""
        return (
            self._gestartet_um is not None
            and (jetzt - self._gestartet_um).total_seconds() < STARTPHASE_S
        )

    def _zeiten(self, jetzt: datetime) -> None:
        w = self.werte
        self.pause_bis = None
        if self.letztes_aus and self.phase != PHASE_BLOCK:
            bis = self.letztes_aus + timedelta(minutes=w["mindestpause"] + self.pause_extra_min)
            self.pause_bis = bis if bis > jetzt else None
        self.block_ende_frueh = None
        if self.phase == PHASE_BLOCK and self.block_start:
            self.block_ende_frueh = self.block_start + timedelta(minutes=w["mindestlaufzeit"])

    @callback
    def _melden(self) -> None:
        async_dispatcher_send(self.hass, signal_update(self.entry.entry_id))

    # ------------------------------------------------------------ Kennzahlen
    @property
    def laufzeit_heute_min(self) -> float:
        brenn = self.brenn_s_heute
        if self.flamme_seit:
            brenn += max(0.0, (dt_util.utcnow() - self.flamme_seit).total_seconds())
        return round(brenn / 60, 1)

    @property
    def minuten_pro_start(self) -> float | None:
        if self.starts_heute == 0:
            return None
        return round(self.laufzeit_heute_min / self.starts_heute, 1)

    @property
    def starts_gestern(self) -> int | None:
        return self.verlauf[-1]["starts"] if self.verlauf else None

    @property
    def starts_letzte_stunde(self) -> int:
        jetzt = dt_util.utcnow()
        return len([z for z in self.start_zeiten if jetzt - z <= timedelta(hours=1)])

    @property
    def takt_bewertung(self) -> str:
        if self.starts_heute >= 3 and self.minuten_pro_start is not None:
            minuten = self.minuten_pro_start
        elif self.verlauf and self.verlauf[-1]["starts"]:
            letzter = self.verlauf[-1]
            minuten = letzter["laufzeit_min"] / letzter["starts"]
        else:
            return "unbekannt"
        if minuten >= 10:
            return "gut"
        if minuten >= 5:
            return "mittel"
        return "schlecht"

    @property
    def takt_ziel_verfehlt(self) -> bool:
        if len(self.verlauf) < 2:
            return False
        ziel = self.werte["ziel_starts_tag"]
        return all(tag["starts"] > ziel for tag in self.verlauf[-2:])

    @property
    def raeume_mit_bedarf(self) -> list[str]:
        return [r["name"] for r in self.raeume_info if r["bedarf"]]

    def status_attribute(self) -> dict[str, Any]:
        return {
            "grund": self.grund,
            "modus": self.modus,
            "phase": self.phase,
            "block_start": _iso(self.block_start),
            "block_ende_fruehestens": _iso(self.block_ende_frueh),
            "pause_bis": _iso(self.pause_bis),
            "pause_verlaengerung_min": self.pause_extra_min,
            "starts_im_block": self.starts_im_block,
            "max_starts_block": int(self.werte["max_starts_block"]),
            "raeume_mit_bedarf": self.raeume_mit_bedarf,
            "raeume_noetig": self.raeume_noetig_aktiv,
            "heizgrenze": self.heizgrenze_aktiv,
            "aussentemperatur": self.grenz_temp,
            "aussen_quelle": self.grenz_quelle,
            "sicherheit_aktiv": self.sicherheit_aktiv,
            "frostschutz_aktiv": self.frost_aktiv,
            "frostschutz_kalt": self.frost_kalt,
            "frostschutz_raeume": [r["name"] for r in self.raeume_info if r["frostraum"]],
            "kaminofen_bis": _iso(self.kaminofen_bis),
            "letzter_block": self.letzter_block,
            "doppelsteuerung": self.doppelsteuerung,
            "fremdschaltung": self.fremdschaltung,
        }

    def doppel_attribute(self) -> dict[str, Any]:
        return {
            "automationen": self.doppel_automationen,
            "skripte": self.doppel_skripte,
            "letzte_fremdschaltung": self.fremdschaltung,
            "fremdschaltung_offen": self.fremd_aktiv,
        }
