# Heizungsregler

Version 2026.12.3

Eigene Home-Assistant-Integration für eine Gastherme mit Sperrkontakt (z. B. Remeha):
**Blockbetrieb mit Takt-Wächter** – die Therme läuft in langen Blöcken statt kurz zu takten.

## Was sie macht

- **Bedarf sammeln:** Die Therme wird erst freigegeben, wenn genug Räume Wärme brauchen
  (Thermostate melden `hvac_action: heating`) und es draußen kälter als die Heizgrenze ist.
  Ein einzelner Raum reicht, wenn er deutlich unter seinem Sollwert liegt (einstellbar, Standard 1,5 K).
- **Heizblock:** Mindestlaufzeit, danach Ende, sobald kein Raum mehr Wärme braucht.
- **Takt-Wächter:** Startet der Brenner im Block zu oft kurz neu, wird der Block beendet und die
  nächste Pause verlängert – das Haus dient als Speicher.
- **Klare Aufgabenteilung:** Die Therme regelt ihre Vorlauftemperatur selbst (Heizkurve), die
  Thermostate regeln die Räume. Der Regler fasst weder Vorlauf noch Raum-Sollwerte an – er schaltet
  nur die Freigabe. (Die Sollwert-Anhebung früherer Versionen ist entfallen; übrig gebliebene
  Anhebungen werden beim ersten Start zurückgestellt.)
- **Keine Doppelsteuerung:** Die Freigabe schaltet nur der Regler. Schaltet sie eine Automation,
  ein Skript, ein Add-on (z. B. Node-RED) oder das Gerät selbst, wird das erkannt, gemeldet und
  zurückgenommen. Eine Person am Dashboard darf von Hand eingreifen. Automationen und Skripte, die
  die Freigabe ebenfalls schalten, erscheinen als Reparatur-Hinweis und im Binärsensor
  „Doppelsteuerung“.
- **Außentemperatur mit Ersatz:** 12-h-Mittel → Außenfühler → Wetter-Entität.
- **Sicherheit:** Fällt ein Fühler (z. B. Treppenhaus oben) unter einen Wert, heizt die Therme
  in jedem Modus.
- **Modi:** Auto, Eco, Komfort, Kaminofen (sperrt für eine einstellbare Zeit), Urlaub, Aus.
- **Frostschutz:** In Urlaub und Aus läuft die Therme nur, wenn einer der Frostschutz-Räume
  (z. B. Bad, Küche) unter die Frostgrenze fällt (Standard 5 °C).
- **Kennzahlen:** Brennerstarts heute/gestern/letzte Stunde, Laufzeit, Minuten pro Start,
  Verlauf der letzten 14 Tage, Takt-Bewertung.

## Installation

1. Im Marketplace (HACS) dieses Repository als benutzerdefiniertes Repository vom Typ
   **Integration** hinzufügen und herunterladen.
2. Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Heizungsregler.*

Pflicht sind der Freigabe-Schalter der Therme, das Flammensignal und die Thermostate der Räume.
Alle Einstellungen sind danach Entitäten des Geräts „Heizungsregler“ und lassen sich im
Dashboard ändern.

## Tests

```
pip install pytest-homeassistant-custom-component
pytest
```
