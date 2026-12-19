# Screenshots

The screenshot workflow boots the AngelOS! live ISO in QEMU/OVMF and captures
real screenshots from the running system (no mockups).

Files:

- `.github/workflows/screenshots.yml` - GitHub Actions job (ubuntu-latest).
- `tools/screenshots.py` - CLI entry point.
- `tools/screenshots/` - small modules:
  - `main.py` - argument handling, ISO/ESP setup, QEMU start, summary file.
  - `scenes.py` - boot frames and desktop scenes (shell, control center,
    launcher, Angel Player, AngelVD TUI, Yazi).
  - `session.py` - serial shell helpers, Hyprland detection, QEMU key and
    pointer events, headless fallback attempt.
  - `capture.py` - QEMU monitor `screendump` (PPM) converted to PNG with Pillow.
  - `report.py` - scene status (PASS/FAIL/SKIP/WARN) and Markdown summary.
- `tools/qemu-smoke-resolve.sh` - shared ISO artifact lookup. The screenshot
  workflow sets `OUT_DIR`, `SUMMARY_TITLE` and `SKIP_LABEL`; the QEMU smoke
  workflow keeps the defaults.

## Reuse from the QEMU smoke test

The script imports `qemu_smoke.iso` (test ESP build, OVMF lookup, KVM check)
and `qemu_smoke.vm` (QEMU command, serial socket, monitor, serial `Guest`).
It does not duplicate the QEMU boot logic.

## Scenes

| Scene | How it is triggered | File |
| --- | --- | --- |
| boot display (splash/video frames) | screendump frames every 5 s from the kernel start until the serial login prompt | `boot-01.png` ... |
| desktop (top bar) | workspace 1 after serial login as `angel` | `desktop.png` |
| shell (kitty) | existing kitty window, or `hyprctl dispatch exec kitty` | `shell.png` |
| control center (bar dropdown) | QEMU pointer click on the top bar, verified with `hyprctl layers` (`angelos-control`) | `control-center.png` |
| app launcher (SUPER+Space) | QEMU key event `SUPER+Space`, fallback `hyprctl dispatch exec angel-launcher` | `app-launcher.png` |
| Angel Player (glass, angelvd) | QEMU key event `SUPER+Alt+V`, fallback `hyprctl dispatch exec angelvd` | `angelplayer.png` |
| AngelVD TUI (angelVD) | `kitty --title AngelVD-TUI -e angelVD` on workspace 3 | `angelvd.png` |
| Yazi file manager | `kitty --title AngelOS-Files -e yazi` on workspace 4 | `yazi.png` |

Every desktop scene is verified in the guest (`hyprctl clients`/`layers`).
A scene that does not start is reported as FAIL, not replaced by a fake.
The installer and shutdown screens are reported as SKIP: the interactive
installer needs a target disk and input, and AngelOS! has no separate
shutdown screen (power actions live in the control center).

If Hyprland does not start on the QEMU display, the workflow tries the same
headless fallback as the QEMU smoke test (`WLR_BACKENDS=headless
WLR_RENDERER=pixman`) and reports whether it stays running. The headless
fallback has no display output, so desktop scenes are then SKIP.

## Triggers

- `workflow_run` when `iso-build` or `ISO build` completes.
- `workflow_dispatch` inputs: `run_id` (ISO build run), `iso_artifact`
  (default `angelos-x-iso`), `iso_url` (direct link), `boot_timeout`.
- push to `feat/screenshot-ci`, pull requests to `main`.

## Run locally

    python3 tools/screenshots.py --dry-run
    python3 tools/screenshots.py --iso out/angelos-*.iso --out screenshots-out

Host packages for a real run: `qemu-system-x86`, `qemu-utils`, `ovmf`,
`mtools`, `dosfstools`, `xorriso`, `python3-pil`.

## Outputs

- Artifact `angelos-x-screenshots` (PNG files, 5 days).
- Artifact `screenshots-serial-log` (serial log, 5 days).
- Job summary with the scene table, file-to-scene list and the serial excerpt.
- Exit codes: 0 = PASS, PARTIAL or SKIP; 1 = FAIL (for example boot or login
  failed). Without an ISO artifact the job writes a SKIP summary and exits 0.

The workflow never pushes to `main`. To publish the images, download the
artifact, copy the chosen files to `docs/images/` (or
`docs/images/screenshots/`), commit them and open a pull request.
