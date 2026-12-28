# Heizungsregler

Eigene Home-Assistant-Integration für eine Gastherme mit Sperrkontakt (z. B. Remeha):
**Blockbetrieb mit Takt-Wächter** – die Therme läuft in langen Blöcken statt kurz zu takten.

## Was sie macht

- **Bedarf sammeln:** Die Therme wird erst freigegeben, wenn genug Räume Wärme brauchen
  (Thermostate melden `hvac_action: heating`) und es draußen kälter als die Heizgrenze ist.
- **Heizblock:** Mindestlaufzeit, danach Ende, sobald kein Raum mehr Wärme braucht.
- **Takt-Wächter:** Startet der Brenner im Block zu oft kurz neu, wird der Block beendet und die
  nächste Pause verlängert – das Haus dient als Speicher.
- **Ventile öffnen:** Im Block wird der Sollwert der Räume mit Bedarf angehoben, damit die Therme
  ihre Wärme loswird. Danach wird der ursprüngliche Sollwert zurückgestellt. Ändert ein Zeitplan
  oder ein offenes Fenster den Sollwert, wird nichts überschrieben.
- **Außentemperatur mit Ersatz:** 12-h-Mittel → Außenfühler → Wetter-Entität.
- **Sicherheit:** Fällt ein Fühler (z. B. Treppenhaus oben) unter einen Wert, heizt die Therme
  in jedem Modus.
- **Modi:** Auto, Eco, Komfort, Kaminofen (sperrt für eine einstellbare Zeit), Urlaub, Aus.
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
