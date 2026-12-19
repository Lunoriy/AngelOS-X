# Boot video

Vendored clip: `angelos-boot.mp4` in this directory (H.264, yuv420p, 818x512,
9 s, no audio, SHA-256
`46791b26913455009aab7c09aaf152b6f01f5de496c00c5f195a27473fd02de0`).

The clip is the Orbital boot animation from the old AngelOS repo
(`scripts/boot-video.sh` -> `build/boot-video/angelos-boot.mp4`). It is
committed here so the live boot and installed systems play it out of the box.
`build.sh` replaces it from `build/boot-video/angelos-boot.mp4` when a local
recording is present.

Without the clip `angelos-boot-video.service` logs a note and exits 0; the
normal boot splash is unchanged. Test with `angel-boot-video --status`.
