"""Heizungsregler v2026.12.3 – Konstanten."""

from __future__ import annotations

from dataclasses import dataclass

DOMAIN = "heizungsregler"
VERSION = "2026.12.3"

PLATFORMS = ["binary_sensor", "button", "number", "select", "sensor", "switch"]

# --- Konfiguration (Config-Flow) ---------------------------------------------
CONF_FREIGABE = "freigabe_schalter"
CONF_FLAMME = "flamme"
CONF_WW_VENTIL = "warmwasser_ventil"
CONF_KESSELSTATUS = "kesselstatus"
CONF_VORLAUF = "vorlauf"
CONF_RUECKLAUF = "ruecklauf"
CONF_AUSSEN = "aussen_sensor"
CONF_AUSSEN_MITTEL = "aussen_mittel"
CONF_WETTER = "wetter"
CONF_SICHERHEIT = "sicherheit_sensor"
CONF_RAEUME = "raeume"
CONF_NICHT_ALLEIN = "nicht_allein"
CONF_HAND = "hand_umschalter"
CONF_FROSTRAEUME = "frostschutz_raeume"

HAND_AN = "Hand On"
HAND_AUS = "Hand Off"

# --- Modi --------------------------------------------------------------------
MODUS_AUTO = "Auto"
MODUS_ECO = "Eco"
MODUS_KOMFORT = "Komfort"
MODUS_KAMINOFEN = "Kaminofen"
MODUS_URLAUB = "Urlaub"
MODUS_AUS = "Aus"
MODI = [MODUS_AUTO, MODUS_ECO, MODUS_KOMFORT, MODUS_KAMINOFEN, MODUS_URLAUB, MODUS_AUS]
MODI_GESPERRT = (MODUS_KAMINOFEN, MODUS_URLAUB, MODUS_AUS)
MODI_FROSTSCHUTZ = (MODUS_URLAUB, MODUS_AUS)
FROST_HYSTERESE = 2.0

ECO_HEIZGRENZE_MINUS = 2.0
ECO_RAEUME_PLUS = 1
KOMFORT_HEIZGRENZE_PLUS = 1.0
KOMFORT_RAEUME = 1

# --- Status ------------------------------------------------------------------
ST_REGLER_AUS = "regler_aus"
ST_HAND_AN = "hand_an"
ST_HAND_AUS = "hand_aus"
ST_FEHLER = "fehler"
ST_SOMMER = "sommer"
ST_BEREIT = "bereit"
ST_BEDARF = "bedarf_sammeln"
ST_BLOCK = "heizblock"
ST_PAUSE = "pause"
ST_GESPERRT = "gesperrt"
ST_KAMINOFEN = "kaminofen"
ST_URLAUB = "urlaub"
STATUS_OPTIONEN = [
    ST_REGLER_AUS,
    ST_HAND_AN,
    ST_HAND_AUS,
    ST_FEHLER,
    ST_SOMMER,
    ST_BEREIT,
    ST_BEDARF,
    ST_BLOCK,
    ST_PAUSE,
    ST_GESPERRT,
    ST_KAMINOFEN,
    ST_URLAUB,
]

TAKT_OPTIONEN = ["gut", "mittel", "schlecht", "unbekannt"]

PHASE_RUHE = "ruhe"
PHASE_BLOCK = "block"


# --- Einstellungen (Number-Entitäten) ----------------------------------------
@dataclass(frozen=True)
class Einstellung:
    """Beschreibt eine einstellbare Zahl."""

    key: str
    minimum: float
    maximum: float
    schritt: float
    standard: float
    einheit: str | None
    icon: str


EINSTELLUNGEN: tuple[Einstellung, ...] = (
    Einstellung("heizgrenze", 8, 22, 0.5, 15.0, "°C", "mdi:thermometer-chevron-down"),
    Einstellung("hysterese", 0, 3, 0.1, 0.5, "K", "mdi:arrow-expand-vertical"),
    Einstellung("raeume_noetig", 1, 6, 1, 2, None, "mdi:home-group"),
    Einstellung("bedarf_verzoegerung", 0, 30, 1, 10, "min", "mdi:timer-sand"),
    Einstellung("kaelteregel", -10, 10, 0.5, 3.0, "°C", "mdi:snowflake-thermometer"),
    Einstellung("einzelraum_abweichung", 0, 5, 0.5, 1.5, "K", "mdi:thermometer-alert"),
    Einstellung("sicherheit_temp", 12, 21, 0.5, 18.5, "°C", "mdi:shield-home"),
    Einstellung("frostschutz_temp", 3, 12, 0.5, 5.0, "°C", "mdi:snowflake-alert"),
    Einstellung("mindestlaufzeit", 5, 90, 1, 20, "min", "mdi:timer-play-outline"),
    Einstellung("mindestpause", 5, 120, 1, 15, "min", "mdi:timer-pause-outline"),
    Einstellung("max_starts_block", 1, 10, 1, 3, None, "mdi:counter"),
    Einstellung("pause_plus", 0, 30, 1, 10, "min", "mdi:timer-plus-outline"),
    Einstellung("pause_max", 15, 240, 5, 60, "min", "mdi:timer-lock-outline"),
    Einstellung("ziel_starts_tag", 10, 300, 5, 60, None, "mdi:target"),
    Einstellung("kaminofen_dauer", 0.5, 12, 0.5, 4.0, "h", "mdi:fireplace"),
)
EINSTELLUNG_NACH_KEY = {e.key: e for e in EINSTELLUNGEN}

# --- Schalter (Switch-Entitäten) ---------------------------------------------
SCHALTER: dict[str, tuple[bool, str]] = {
    "regler_aktiv": (True, "mdi:robot"),
    "pause_verlaengern": (True, "mdi:timer-plus"),
    "aussen_ersatz": (True, "mdi:weather-partly-cloudy"),
    "allein_starten": (False, "mdi:shower-head"),
    "kaminofen_zurueck": (True, "mdi:backup-restore"),
    "fremd_zuruecknehmen": (True, "mdi:shield-lock"),
}

# Entitäten früherer Versionen, die es nicht mehr gibt (werden beim Start entfernt)
ENTFALLENE_KEYS = ("ventile_oeffnen", "ventil_anhebung", "ventil_max")

# --- Laufzeit ----------------------------------------------------------------
TAKT_INTERVALL_S = 30
BEFEHL_SPERRZEIT_S = 20
KURZER_BRAND_S = 600
STARTPHASE_S = 180
VERLAUF_TAGE = 14
FREMD_MELDUNG_H = 24
ISSUE_DOPPEL = "doppelsteuerung"
NOTIFY_FREMD = "heizungsregler_fremdschaltung"
SPEICHER_VERSION = 1


def signal_update(entry_id: str) -> str:
    """Dispatcher-Signal für Entitäts-Aktualisierungen."""
    return f"{DOMAIN}_{entry_id}_update"
