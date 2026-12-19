# Mai – desktop pet

Mai is the AngelOS terminal desktop pet. `/usr/local/bin/mai` runs
`/Wings/Mai/mai`, which reads the sprite paths from `/etc/angelos/mai.conf`
or `~/.config/angelos/mai.conf`.

## Sprite atlases

The animation pack ships two static RGBA PNG atlases:

- `assets/mai.png` – 8 columns, 11 rows, 192x208 px cells (1536x2288 px)
- `assets/mai-extra.png` – 6 columns, 2 rows, 192x208 px cells (1152x416 px)

Together they hold 85 frames: 73 base frames and 12 supplemental frames for
the bow and cheer gestures. `build-sprites.py` validates the grid, alpha
channel, unused cells and sprite edges, then converts both atlases to straight
ARGB frames at 96x104 px:

```sh
python3 build-sprites.py assets/mai.png assets/mai-extra.png frames/mai.argb
```

Pillow is required. The live image and the installer copy the complete
`/Wings/Mai` directory, including both PNG files.
