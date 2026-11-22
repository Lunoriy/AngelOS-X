# AngelOS! — Branding

All brand assets originate from **one** image file:

```
branding/boot-splash.png   2103 × 748, white on transparent
```

`make assets` (or `python3 tools/make-branding.py`) creates the following from
it:

| File | Purpose |
| --- | --- |
| `branding/angelos-logo.png` | extracted emblem, 1024 × 1024 RGBA |
| `branding/angelos-wordmark.png` | extracted wordmark, RGBA |
| `branding/boot-splash-preview.png` | banner normalized to 1200 px |
| `profile/.../splash/<theme>/banner.rgba` | banner for `angelbootd` (ANGR header) |
| `profile/.../splash/<theme>/logo.rgba` | emblem for `angelbootd` |

There are no separately drawn theme logos anymore. The emblem and wordmark are
separated at the first enclosed area or the largest gap in the alpha channel; a
thin divider between them is skipped. The emblem is scaled to a square with a
6% margin at 1024 px.

## Replacing the banner

```bash
# place the new file at branding/boot-splash.png, then:
make assets
```

Replace only the boot banner without extracting the emblem again:

```bash
make splash SPLASH=path/to/banner.png
# or with transparency and a specific theme:
python3 tools/splash-import.py banner.png --themes dark-angel --opacity 0.85
```

`banner.rgba` takes precedence over `logo.rgba`. `angelbootd` scales the banner
to at most 42% of the screen width and centers it in the upper area. The white
on a transparent background remains readable over the dark terminal.
