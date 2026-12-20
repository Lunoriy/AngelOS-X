# Boot video

Vendored clip: `angelos-orbital-loop.mp4` in this directory (the Orbital loop,
H.264, yuv420p, 818x512, 9 s, no audio).

| Property | Value |
| --- | --- |
| Path | `/usr/share/angelos/boot/angelos-orbital-loop.mp4` |
| Size | `227479` bytes |
| SHA-256 | `46791b26913455009aab7c09aaf152b6f01f5de496c00c5f195a27473fd02de0` |

The clip is committed here so the live boot and installed systems play it out
of the box. `build.sh` replaces it from
`build/boot-video/angelos-orbital-loop.mp4` when a local recording is present.
The clip is stored only once; the duplicate upload under `Wings/Orbital` was
removed.


AngelBoot uses one display path at a time. `angel-boot-video` is the single
selector:

- `video`: `BOOT_VIDEO=on`, the asset exists, `mpv` is installed, a DRM node is
  present, and the boot mode is not `installer` or `recovery`.
- `splash`: every other case (static `angelbootd` overlay).

`angelos-boot-video.service` uses `ExecCondition=angel-boot-video --selected`
and `angelbootd.service` uses `ExecCondition=angel-boot-video --splash`; both
units also declare `Conflicts=`, so never both services drive the display.
Installer and recovery modes always use the static splash.

Settings live in `/etc/angelos/boot-video.conf`:

- `BOOT_VIDEO=on|off`
- `BOOT_VIDEO_FILE=/usr/share/angelos/boot/angelos-orbital-loop.mp4`
- `BOOT_VIDEO_TIMEOUT=20`
- `BOOT_VIDEO_AUDIO=off|on` (off passes `--no-audio` to mpv)
- `BOOT_VIDEO_FALLBACK=on|off` (on keeps the static splash if playback fails)

Without a playable clip `angelos-boot-video.service` logs a note and exits 0;
the normal boot splash is unchanged. Test with:

```bash
angel-boot-video --status
angel-boot-video --mode
```
