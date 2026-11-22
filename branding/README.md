# AngelOS! – Branding

Alle Markenassets entstehen aus **einer** Bilddatei:

```
branding/boot-splash.png   2103 × 748, weiß auf transparent
```

`make assets` (bzw. `python3 tools/make-branding.py`) erzeugt daraus:

| Datei | Zweck |
| --- | --- |
| `branding/angelos-logo.png` | freigestelltes Emblem, 1024 × 1024 RGBA |
| `branding/angelos-wordmark.png` | freigestellte Wortmarke, RGBA |
| `branding/boot-splash-preview.png` | auf 1200 px normalisiertes Banner |
| `profile/.../splash/<theme>/banner.rgba` | Banner für `angelbootd` (ANGR-Header) |
| `profile/.../splash/<theme>/logo.rgba` | Emblem für `angelbootd` |

Es gibt keine separat gezeichneten Theme-Logos mehr. Emblem und Wortmarke
werden am ersten geschlossenen Bereich bzw. am größten Abstand im Alpha-Kanal
getrennt; ein dünner Trennstrich zwischen beiden wird übersprungen. Das Emblem
wird quadratisch mit 6 % Rand auf 1024 px skaliert.

## Banner austauschen

```bash
# neue Datei als branding/boot-splash.png ablegen, dann:
make assets
```

Nur das Boot-Banner ersetzen, ohne das Emblem neu zu schneiden:

```bash
make splash SPLASH=pfad/zum/banner.png
# oder mit Transparenz und einem Theme:
python3 tools/splash-import.py banner.png --themes dark-angel --opacity 0.85
```

`banner.rgba` hat Vorrang vor `logo.rgba`. `angelbootd` skaliert das Banner auf
höchstens 42 % der Bildschirmbreite und setzt es mittig in den oberen Bereich.
Das Weiß auf transparentem Grund bleibt auf dem dunklen Terminal lesbar.
