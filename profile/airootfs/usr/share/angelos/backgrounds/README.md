# AngelOS! — Backgrounds

Included:

| File | Format | Use |
| --- | --- | --- |
| `angelos-auriel.jpg` | JPEG 1920 × 1080 | static default (hyprpaper) |
| `angelos-auriel.mp4` | H.264, 1280 × 720, 12 s, seamless loop | animated (mpvpaper) |

`angelbg` selects automatically according to `BACKGROUND_MODE`:

- `jpeg` (default): hyprpaper with the first JPEG/PNG in the directory;
  `angelbg next` switches randomly.
- `video`: mpvpaper with the first `.mp4` in the directory.

mpvpaper is an AUR package (`yay -S mpvpaper`). If it is missing, `angelbg`
falls back to the static background.

Set the mode:

```bash
angel config set BACKGROUND_MODE video
angelbg start     # or sign in again
```

The media can be reproduced with `make media` (requires ffmpeg, numpy, and
Pillow). Terminal window opacity is independent of this:
`angel transparency 0.85`.
