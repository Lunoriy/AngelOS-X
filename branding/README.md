# Branding

All brand assets are derived from one file:

```
branding/boot-splash.png   2103 × 748, white on transparent
```

`make assets` (or `python3 tools/make-branding.py`) generates:

| File | Purpose |
| --- | --- |
| `branding/angelos-logo.png` | extracted emblem, 1024 × 1024 RGBA |
| `branding/angelos-wordmark.png` | extracted wordmark, RGBA |
| `branding/boot-splash-preview.png` | banner normalized to 1200 px width |
| `profile/airootfs/usr/share/angelos/splash/<theme>/banner.rgba` | banner for `angelbootd` (ANGR header) |
| `profile/airootfs/usr/share/angelos/splash/<theme>/logo.rgba` | emblem for `angelbootd` |

The tool splits the banner into emblem and wordmark at the first enclosed area
or the largest gap in the alpha channel and skips a thin divider between them.
The emblem is scaled to a square with a 6% margin at 1024 px. The splash themes
are `minimal`, `dark-angel` and `technical-hud`.

The banner needs Pillow. `make media` and `make assets` run as part of
`make iso`.

## Replacing the banner

Put the new image at `branding/boot-splash.png` and regenerate everything:

```bash
make assets
```

To replace only the boot banner and keep the extracted emblem:

```bash
make splash SPLASH=path/to/banner.png
# or for specific themes and opacity:
python3 tools/splash-import.py banner.png --themes dark-angel --opacity 0.85
```

`banner.rgba` takes precedence over `logo.rgba`. `angelbootd` scales the
banner to at most 42% of the screen width and centers it in the upper area.
See [architecture](../docs/architecture.md) for how the overlay is used.
