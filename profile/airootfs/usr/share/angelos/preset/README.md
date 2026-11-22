# AngelOS Preset – fest eingebaut

Das mitgelieferte Preset ist der Standard-Look von AngelOS!: **schwarz/weiß,
transparent, video-tauglich**. Es besteht aus fastfetch, dem btop-Theme und dem
Zsh-Prompt mit Nerd-Font-Icons. Alle Dateien liegen zusätzlich unter
`/usr/share/angelos/preset` und werden beim Anlegen eines Benutzers aus
`/etc/skel` übernommen.

## Was beim ersten Login aktiv ist

| Ort | Inhalt |
| --- | --- |
| `~/.config/fastfetch/` | Text-Logo, Bild-Logo, drei Konfigurationen |
| `~/.config/btop/` | Theme `angelos`, transparenter Hintergrund |
| `/usr/share/angelos/preset/zsh/` | Referenz-Prompt (der System-Prompt ist eingebaut) |
| `/usr/share/angelos/preset/ICONS.md` | vollständige Icon-Tabelle |

`fastfetch` erscheint automatisch in der ersten interaktiven Shell
(`SHLVL=1`). Abschalten:

```bash
export ANGELOS_NO_FETCH=1          # nur für diese Sitzung
angel config set PRESET_FETCH off  # dauerhaft
```

Icons abschalten (für Terminals ohne Nerd Font):

```bash
export ANGELOS_ICONS=0             # nur für diese Sitzung
angel config set PRESET_ICONS 0    # dauerhaft
```

## Reparieren oder zurücksetzen

```bash
angel preset status
angel preset install              # kopiert fastfetch/btop neu nach ~/.config
```

`angel preset install` legt vor dem Überschreiben Backups mit Zeitstempel an.
Die Shell selbst wird nicht überschrieben: Prompt und Icons kommen aus
`/usr/share/angelos/shell` und werden über `angel config` gesteuert.

## Anpassen

- Farbe: ausschließlich helle Graustufen (xterm 245–255), keine
  Hintergrundfarben. So bleibt das Video oder der transparente Hintergrund
  sichtbar.
- fastfetch: `~/.config/fastfetch/config.jsonc` (Text),
  `config-image.jsonc` (Kitty/Sixel/Chafa) oder `config-plain.jsonc`.
- btop: `Esc → Options → Color theme: angelos`, `theme_background = False`.
- Der System-Prompt liest `PRESET_ICONS` und `PRESET_FETCH` aus
  `~/.config/angelos/settings.conf`.

## Dateien

```
preset/
├── README.md
├── ICONS.md
├── test-icons.sh
├── fastfetch/
│   ├── config.jsonc           Text-Logo, mit Icons
│   ├── config-plain.jsonc     ohne Icons
│   ├── config-image.jsonc     Bild-Logo
│   ├── config-system.jsonc    Fallback mit absolutem Pfad
│   ├── angelos.txt            Logo 56×22
│   ├── angelos-ascii.txt      Logo nur ASCII
│   └── angelos.png            Logo transparent
├── btop/angelos.theme
└── zsh/
    ├── angelos.zsh
    └── icons.zsh
```
