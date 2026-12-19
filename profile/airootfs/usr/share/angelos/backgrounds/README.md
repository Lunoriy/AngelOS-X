# Backgrounds

Included in `/usr/share/angelos/backgrounds/`:

| File | Format | Use |
| --- | --- | --- |
| `angelos-auriel.jpg` | JPEG 1920 × 1080 | static default (hyprpaper) |
| `angelos-auriel.mp4` | H.264, 1280 × 720, 12 s loop | animated (mpvpaper) |

`angelbg` chooses the backend from `BACKGROUND_MODE`:

- `jpeg` (default): hyprpaper with the first JPEG or PNG in the directory;
  `angelbg next` switches to a random image.
- `video`: mpvpaper with the first `.mp4` in the directory.

mpvpaper is an AUR package (`yay -S mpvpaper`) and is not part of the image. If
it is missing, `angelbg` falls back to a static background.

```bash
angel config set BACKGROUND_MODE video
angelbg start     # or sign in again
angelbg next
angelbg status
```

Terminal opacity is separate from the background: `angel transparency 0.85`.
