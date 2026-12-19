# AngelOS! Preset

The bundled preset is the default look of AngelOS!: black background, light
grayscale foreground, no colored surfaces. It consists of fastfetch, the btop
theme `angelos`, and the Zsh prompt with Nerd Font icons. The files are
installed under `/etc/skel/.config` and copied to new users; sources live in
`/usr/share/angelos/preset`.

## Active at first login

| Location | Content |
| --- | --- |
| `~/.config/fastfetch/` | text logo, image logo, and four configurations |
| `~/.config/btop/` | `angelos` theme, transparent background |
| `/usr/share/angelos/preset/zsh/` | reference prompt (the system prompt is built into AngelShell) |
| `/usr/share/angelos/preset/ICONS.md` | icon table and Nerd Font notes |

fastfetch runs in the first interactive shell (`SHLVL=1`). Disable it:

```bash
export ANGELOS_NO_FETCH=1          # current session only
angel config set PRESET_FETCH off  # permanently
```

Disable icons for terminals without a Nerd Font:

```bash
export ANGELOS_ICONS=0             # current session only
angel config set PRESET_ICONS 0    # permanently
```

## Repair or reset

```bash
angel preset status
angel preset install     # copy fastfetch and btop files to ~/.config again
```

`angel preset install` creates timestamped backups of existing fastfetch files
before overwriting them and sets the btop theme in `~/.config/btop/btop.conf`.
The shell itself is not overwritten; prompt and icons come from
`/usr/share/angelos/shell` and are controlled through `angel config`.

## Customizing

- Colors: light grayscale only (xterm 245 to 255), no background colors.
- fastfetch: `~/.config/fastfetch/config.jsonc` (text),
  `config-image.jsonc` (Kitty/Sixel/Chafa), or `config-plain.jsonc`.
- btop: `Esc` → Options → Color theme: `angelos`,
  `theme_background = False`.
- The system prompt reads `PRESET_ICONS` and `PRESET_FETCH` from
  `~/.config/angelos/settings.conf`.

## Files

```
preset/
├── README.md
├── ICONS.md
├── test-icons.sh
├── fastfetch/
│   ├── config.jsonc           text logo, with icons
│   ├── config-plain.jsonc     without icons
│   ├── config-image.jsonc     image logo
│   ├── config-system.jsonc    fallback with absolute path
│   ├── angelos.txt            logo 56×22
│   ├── angelos-ascii.txt      ASCII-only logo
│   └── angelos.png            transparent logo
├── btop/angelos.theme
└── zsh/
    ├── angelos.zsh
    └── icons.zsh
```
