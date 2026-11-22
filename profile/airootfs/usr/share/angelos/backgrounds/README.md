# AngelOS! – Hintergründe

Mitgeliefert:

| Datei | Format | Verwendung |
| --- | --- | --- |
| `angelos-auriel.jpg` | JPEG 1920 × 1080 | statischer Standard (hyprpaper) |
| `angelos-auriel.mp4` | H.264, 1280 × 720, 12 s, nahtloser Loop | animiert (mpvpaper) |

`angelbg` wählt automatisch nach `BACKGROUND_MODE`:

- `jpeg` (Standard): hyprpaper mit dem ersten JPEG/PNG im Ordner;
  `angelbg next` wechselt zufällig.
- `video`: mpvpaper mit der ersten `.mp4` im Ordner.

mpvpaper ist ein AUR-Paket (`yay -S mpvpaper`). Fehlt es, fällt `angelbg`
auf den statischen Hintergrund zurück.

Modus setzen:

```bash
angel config set BACKGROUND_MODE video
angelbg start     # bzw. neu anmelden
```

Die Medien lassen sich mit `make media` reproduzieren (benötigt ffmpeg,
numpy und Pillow). Die Deckkraft der Terminalfenster ist davon unabhängig:
`angel transparency 0.85`.
