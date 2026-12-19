# AngelOS! Preset — built in

The bundled preset is the default look of AngelOS!. It follows the system
color mode: **Color/Dawn** (default, sky-blue/cream accents) or **Mono**
(black/gray/white, hue-free). It is transparent and video-friendly and consists
of fastfetch, the btop theme, and the Zsh prompt with Nerd Font icons. All files
are also available under `/usr/share/angelos/preset` and are copied from
`/etc/skel` when a user is created. Switch with `angel color set mono` or
`angel color set color`.

## What is active at first login

| Location | Content |
| --- | --- |
| `~/.config/fastfetch/` | text logo, image logo, Dawn and Mono (+ plain/image/system) configurations |
| `~/.config/btop/` | `angelos` (Dawn) and `angelos-mono` themes, transparent background |
| `/usr/share/angelos/preset/zsh/` | reference prompt (the system prompt is built in) |
| `/usr/share/angelos/preset/ICONS.md` | complete icon table |

`fastfetch` appears automatically in the first interactive shell
(`SHLVL=1`). Disable it:

```bash
export ANGELOS_NO_FETCH=1          # current session only
angel config set PRESET_FETCH off  # permanently
```

Disable icons (for terminals without a Nerd Font):

```bash
export ANGELOS_ICONS=0             # current session only
angel config set PRESET_ICONS 0    # permanently
```

## Repair or reset

```bash
angel preset status
angel preset install              # copies fastfetch/btop to ~/.config again
```

`angel preset install` creates timestamped backups of existing fastfetch files
before overwriting them. The shell
itself is not overwritten: the prompt and icons come from
`/usr/share/angelos/shell` and are controlled through `angel config`.

## Customizing

- Color: `angel color set color|mono` writes `COLOR_MODE` once; prompt, ls/tree,
  Wingline, kitty, hyprlock, btop, fastfetch, Firefox, TUI and boot tools all
  read it. No background colors, so the video or transparent background stays
  visible. Unknown modes fall back to Mono, a missing config to Dawn.
- fastfetch: `~/.config/fastfetch/config.jsonc` (text),
  `config-image.jsonc` (Kitty/Sixel/Chafa), or `config-plain.jsonc`; Mono
  variants use the `-mono` suffix. `angel color` selects the matching file.
- btop: `Esc → Options → Color theme: angelos` (Dawn) or `angelos-mono`,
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
│   ├── config.jsonc           text logo, with icons (Dawn)
│   ├── config-plain.jsonc     without icons (Dawn)
│   ├── config-image.jsonc     image logo (Dawn)
│   ├── config-system.jsonc    fallback with absolute path (Dawn)
│   ├── config-*-mono.jsonc    Mono variants
│   ├── angelos.txt            logo 56×22
│   ├── angelos-ascii.txt      ASCII-only logo
│   └── angelos.png            transparent logo
├── btop/angelos.theme         Dawn
├── btop/angelos-mono.theme    Mono
└── zsh/
    ├── angelos.zsh
    └── icons.zsh
```
