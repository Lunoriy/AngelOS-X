# Mai - terminal pet

Mai is a monochrome terminal pet. `/usr/local/bin/mai` runs `/Wings/Mai/mai`.
Mai is a CLI only: there is no compositor surface, no GPU use and no network
access. It is hidden by default.

```sh
mai            # short status: [mai] hidden or [mai] visible
mai on         # show Mai and print the mono sprite
mai off        # hide Mai
mai status     # short status
mai hide       # alias for off
mai --help     # commands and exit codes
```

The state lives in `~/.config/angelos/mai.conf` (`MAI_VISIBLE=off` by
default). `/etc/angelos/mai.conf` provides the default paths. Exit codes:
0 ok, 1 unknown command, 2 HOME/config error, 3 sprite missing.

## Sprite atlases and build

The source atlases are static RGBA PNG files in `assets/`:

- `assets/mai.png` - 8 columns, 11 rows, 192x208 px cells (1536x2288 px)
- `assets/mai-extra.png` - 6 columns, 2 rows, 192x208 px cells (1152x416 px)

`build-sprites.py` runs offline. It validates both atlases and writes the
monochrome terminal sprite `assets/mai.mono`, which the `mai` script displays.
Pillow is required for this build script only; the live system does not need
Pillow. Run it from the repository root:

```sh
python3 packages/angelos-suite/rootfs/Wings/Mai/build-sprites.py
```

Optional straight ARGB frames (for the old kernel surface) can be written with
`--argb PATH`. The live system and the installer copy the complete
`/Wings/Mai` directory.
