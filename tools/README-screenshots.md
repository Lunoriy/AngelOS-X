# Screenshots

The screenshot workflow boots the AngelOS! live ISO in QEMU/OVMF and captures
real screenshots from the running system (no mockups).

Files:

- `.github/workflows/screenshots.yml` - GitHub Actions job (ubuntu-latest).
- `tools/screenshots.py` - CLI entry point.
- `tools/screenshots/` - small modules:
  - `main.py` - argument handling, ISO/ESP setup, QEMU start, summary file,
    second QEMU boot for the installer mode.
  - `scenes.py` - boot frames, desktop scenes (shell, glass terminal, control
    center, launcher, Angel Player, AngelOS VLC, AngelVD TUI, Yazi) and the
    installer boot scenes (boot splash, installer screen).
  - `session.py` - serial shell helpers, Hyprland detection, QEMU key and
    pointer events, headless fallback attempt.
  - `capture.py` - QMP `screendump` (PPM, HMP monitor fallback) converted to
    PNG with Pillow and checked for non-empty content.
  - `qmp.py` - minimal QMP client for screendumps, key events and pointer input.
  - `report.py` - scene status (PASS/FAIL/SKIP/WARN), `manifest.json` and
    Markdown summary.
  - `mapping.py` / `publish.py` - optional publisher for verified images.
- `tools/test-screenshots.py` - offline tests for the scene logic with fake
  guest/session/capture objects.
- `tools/qemu-smoke-resolve.sh` - shared ISO artifact lookup. The screenshot
  workflow sets `OUT_DIR`, `SUMMARY_TITLE` and `SKIP_LABEL`; the QEMU smoke
  workflow keeps the defaults.

## Reuse from the QEMU smoke test

The script imports `qemu_smoke.iso` (test ESP build, OVMF lookup, KVM check)
and `qemu_smoke.vm` (QEMU command, serial socket, monitor, serial `Guest`).
It does not duplicate the QEMU boot logic.

## Scenes

| Scene | How it is triggered | Artifact file |
| --- | --- | --- |
| boot display (splash/video frames) | normal boot (`angelos.boot=normal`): screendump frames every 5 s from the kernel start until the serial login prompt; captures the boot video | `boot-01.png` ... |
| desktop (top bar) | workspace 1 after serial login as `angel` | `desktop.png` |
| shell (kitty) | existing kitty window, or `hyprctl dispatch exec kitty` | `shell.png` |
| terminal (glass, kitty + blur) | workspace 5, `/tmp/angelos-glass-terminal.sh` runs `kitty --title GlassTerminal -e sh -c "angel status ..."`; verified via `hyprctl clients`; detail includes the kitty opacity config | `terminal-glass.png` |
| control center (bar dropdown) | QEMU pointer click on the top bar, verified with `hyprctl layers` (`angelos-control`) | `control-center.png` |
| app launcher (SUPER+Space) | QEMU key event `SUPER+Space`, fallback `hyprctl dispatch exec angel-launcher` | `app-launcher.png` |
| Angel Player (glass, angelvd) | QEMU key event `SUPER+Alt+V` (real keybind in `conf/keybinds.lua`), fallback `hyprctl dispatch exec angelvd` | `angelplayer.png` |
| AngelOS VLC (glass controller) | workspace 6, `/tmp/angelos-vlc-launch.sh` runs `angel vlc <clip>` or `angel vlc`; verified via `hyprctl clients` (`class: angel-vlc`, title `AngelOS VLC`); `L` toggles the playlist panel | `angel-vlc.png` |
| AngelVD TUI (angelVD) | `kitty --title AngelVD-TUI -e angelVD` on workspace 3 | `angelvd.png` |
| Yazi file manager | `kitty --title AngelOS-Files -e yazi` on workspace 4 | `yazi.png` |
| boot splash (static AngelBoot, angelos.boot=installer) | second QEMU boot with `angelos.boot=installer`; boot video is skipped in installer/recovery mode, so the static AngelBoot DRM splash stays; screendump after the userspace/splash marker on the serial console | `boot-splash.png` |
| installer screen (angelos.boot=installer, tty1) | same installer boot; wait for serial login, verify `/run/angelos/mode=installer` and `angel-boot-video --mode=splash`, wait until `angelbootd` exits, then screendump tty1 | `installer.png` |
| installer extra packages screen | skipped: the extra package picker needs keyboard input; only the first installer screen is captured | (none) |
| shutdown screen | skipped: AngelOS! has no separate shutdown screen; power actions are in the control center | (none) |

Every desktop scene is verified in the guest (`hyprctl clients`/`layers`).
A scene that does not start is reported as FAIL, not replaced by a fake.
The AngelOS VLC controller scene plays a real clip when one is found in the
live profile (`/usr/share/angelos/**`, `/home/angel/Videos`,
`/home/angel/Music`; for example `backgrounds/angelos-auriel.mp4` or
`boot/angelos-orbital-loop.mp4`). If no clip exists, it starts `angel vlc` with an
empty playlist and says so in the report.

The installer screen is captured without installing: the second boot only
shows the offline installer on tty1 and never writes to a disk. The extra
package picker is still reported as SKIP because it needs typed input. The
installer boot also runs when the normal desktop scene path fell back to
headless, as long as the live ISO booted.

If Hyprland does not start on the QEMU display, the workflow tries the same
headless fallback as the QEMU smoke test (`WLR_BACKENDS=headless
WLR_RENDERER=pixman`) and reports whether it stays running. The headless
fallback has no display output, so desktop scenes are then SKIP.

## README image mapping

`README.md` currently embeds only `docs/images/banner.png`; it has no
screenshot image links yet. The workflow does not commit images. After a real
run creates the `angelos-x-screenshots` artifact, choose the files below and
commit them to `docs/images/` (or `docs/images/screenshots/`); do not add
README image links before the real screenshots exist.

| README image | Scene | Artifact file |
| --- | --- | --- |
| `docs/images/boot-splash.png` | boot splash (static AngelBoot, angelos.boot=installer) | `boot-splash.png` |
| `docs/images/desktop.png` | desktop (top bar) | `desktop.png` |
| `docs/images/shell.png` | shell (kitty) | `shell.png` |
| `docs/images/terminal-glass.png` | terminal (glass, kitty + blur) | `terminal-glass.png` |
| `docs/images/control-center.png` | control center (bar dropdown) | `control-center.png` |
| `docs/images/app-launcher.png` | app launcher (SUPER+Space) | `app-launcher.png` |
| `docs/images/angelplayer.png` | Angel Player (glass, angelvd) | `angelplayer.png` |
| `docs/images/angel-vlc.png` | AngelOS VLC (glass controller) | `angel-vlc.png` |
| `docs/images/angelvd.png` | AngelVD TUI (angelVD) | `angelvd.png` |
| `docs/images/yazi.png` | Yazi file manager | `yazi.png` |
| `docs/images/installer.png` | installer screen (angelos.boot=installer, tty1) | `installer.png` |
| `docs/images/installer-extra-packages.png` | installer extra packages screen | not produced (scene is SKIP) |

`boot-01.png` ... are intermediate frames from the normal boot video. They are
not a direct README image; inspect them when the boot video frame should be
documented instead of the static splash.

## Triggers

- `workflow_run` when `iso-build` or `ISO build` completes.
- `workflow_dispatch` inputs: `run_id` (ISO build run), `iso_artifact`
  (default `angelos-x-iso`), `iso_url` (direct link), `boot_timeout`.
- pull requests to `main`.

## Run locally

    python3 tools/screenshots.py --dry-run
    python3 tools/screenshots.py --iso out/angelos-*.iso --out screenshots-out
    python3 tools/test-screenshots.py

Host packages for a real run: `qemu-system-x86`, `qemu-utils`, `ovmf`,
`mtools`, `dosfstools`, `xorriso`, `python3-pil`.

## Outputs

- Artifact `angelos-x-screenshots` (root PNG files plus `manifest.json` from
  `screenshots-out/`, 5 days). Without an ISO no PNG exists, so the upload is
  skipped and only the SKIP summary is reported.
- Artifact `screenshots-serial-log` (serial log, 5 days).
- Job summary with the scene table, file-to-scene list and the serial excerpt.
- Exit codes: 0 = PASS, PARTIAL or SKIP; 1 = FAIL (for example boot or login
  failed). Without an ISO artifact the job writes a SKIP summary and exits 0.

The workflow never pushes to `main`. To publish the images, download the
artifact, copy the chosen files to `docs/images/` (or
`docs/images/screenshots/`), commit them and open a pull request.
