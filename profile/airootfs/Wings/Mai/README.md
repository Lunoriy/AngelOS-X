# Mai – expected assets

The old Rust AngelOS kernel embeds two private sprite atlases
(`assets/pets/mai.png`, `assets/pets/mai-extra.png`). They are not in that
repository, so they must be supplied here:

- `assets/mai.png` (8 columns, 11 rows, 192x208 cells)
- `assets/mai-extra.png` (6 columns, 2 rows, 192x208 cells)

Then run `python3 build-sprites.py assets/mai.png assets/mai-extra.png frames/mai.argb`
(Pillow required). `mai` reads the paths from `/etc/angelos/mai.conf` or
`~/.config/angelos/mai.conf`.
