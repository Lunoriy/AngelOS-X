# Boot video

Expected clip: `angelos-boot.mp4` in this directory, H.264 / yuv420p.

It comes from the old AngelOS repo: `scripts/boot-video.sh` records the boot in
QEMU and writes `build/boot-video/angelos-boot.mp4`. The clip is a build
artifact and is not committed there. `build.sh` installs it from
`build/boot-video/angelos-boot.mp4` when present.

Without the clip `angelos-boot-video.service` logs a note and exits 0; the
normal boot splash is unchanged. Test with `angel-boot-video --status`.
