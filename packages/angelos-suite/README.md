# angelos-suite

`angelos-suite` is the AngelOS! desktop suite as one package: shell, top bar,
launcher, terminal apps, players, desktop tools, installer, update client,
systemd units, desktop entries and their configuration. It replaces the loose
suite files that used to live in `profile/airootfs/`.

## Package fields

| Field | Value |
| --- | --- |
| `pkgname` | `angelos-suite` |
| `pkgver` | `ANGELOS_VERSION` from the repository file [`../../VERSION`](../../VERSION) (currently `1.0`); the build fails when `VERSION` cannot be read |
| `pkgrel` | `1` |
| `arch` | `any` (scripts, configuration, docs and media only) |
| `install` | `angelos-suite.install` |
| `source` | none; the complete tree is `rootfs/` next to the `PKGBUILD` |
| `backup` | configuration files (see below) |
| `options` | `!strip`, `!debug` |

`depends` declares the runtime stack the suite calls: base tools
(`bash`, `coreutils`, `util-linux`, `procps-ng`, `systemd`, `pacman`, `sudo`,
`polkit`, `python`, `gnupg`, `libpwquality`, `curl`, `git`, `xdg-utils`,
`xdg-user-dirs`), AngelShell and terminal tools (`zsh`,
`zsh-autosuggestions`, `zsh-syntax-highlighting`, `fzf`, `btop`, `fastfetch`,
`eza`), the file manager and preview helpers (`yazi`, `fd`, `ripgrep`, `7zip`,
`poppler`, `ffmpeg`, `wl-clipboard`), players (`vlc`, `libvlc`,
`vlc-plugins-base`, `vlc-plugins-extra`, `vlc-plugins-video-output`,
`vlc-plugin-pulse`, `mpv`, `sound-theme-freedesktop`), the GTK 3 glass UI
(`gtk3`, `python-gobject`, `python-cairo`, `gtk-layer-shell`), the Hyprland
session (`hyprland`, `hyprlock`, `hypridle`, `hyprpaper`,
`xdg-desktop-portal-hyprland`, `kitty`, `ttf-jetbrains-mono-nerd`), desktop
tools and bar helpers (`brightnessctl`, `libnotify`, `grim`, `slurp`,
`wf-recorder`, `cliphist`), and the network, Bluetooth and audio back ends
(`networkmanager`, `bluez`, `bluez-utils`, `pipewire`, `pipewire-pulse`,
`wireplumber`, `alsa-utils`, `alsa-ucm-conf`). Every name exists in
`profile/packages.x86_64`, in the installer list
`rootfs/usr/share/angelos/install/packages`, or is always installed by `base`.

`optdepends` lists optional extras: `power-profiles-daemon` (laptop power
profiles in the bar), `mpvpaper` (video wallpapers in `angelbg`, AUR),
`cava`, `firefox`, `discord`, `noto-fonts` and `noto-fonts-emoji`.

## Backup files

`backup=` covers the configuration files where a user edit must survive an
upgrade (pacman writes `.pacnew` on changes and keeps the edited file):

- all files under `/etc/angelos` (`boot.conf`, `boot-video.conf`, `channel`,
  `channels/*.conf`, `mai.conf`, `release`, `session-user`, `terminal.conf`)
- `/etc/pacman.d/angelos-repo.conf`
- `/etc/zsh/zshenv`, `/etc/zsh/zshrc` (`/etc/zsh/zprofile` belongs to the
  `zsh` package; the tty1 session start lives in `zshenv`)
- all suite defaults under `/etc/skel/.config/` (`angelos`, `angelvd`, `btop`,
  `fastfetch`, `hypr`, `kitty`, `yazi`)

Systemd units, the tmpfiles entry and the polkit rule are not in `backup=`.

## Install script

`angelos-suite.install` is deliberately minimal. It refreshes the desktop
database when `update-desktop-database` is present and prints a note. It does
not enable or start services, does not touch users, the pacman keyring or
PAM. The installer enables the units on the target system
(`angelos-update-check.timer`, `angelbootd.service`,
`angelos-boot-video.service`, `angelos-bootmode.service`,
`angelos-phase-*.service` and `angelos-user-setup.service` as listed in
`angelos-install-steps.sh`).

## File inventory

Source tree: every path below is relative to `rootfs/` and is installed to the
same absolute path.

| Group | Files |
| --- | --- |
| Commands | `usr/local/bin/angel*` (except `angelbootd`), `usr/local/bin/mai` |
| Mai | `Wings/Mai/**` |
| Suite data | `usr/share/angelos/**`: `angelvd/`, `angelvlc/`, `backgrounds/`, `bar/`, `boot/`, `firefox/`, `install/`, `launcher/`, `preset/`, `shell/`, `sounds/`, `themes/`, `tools/`, `tui/` |
| Desktop entries | `usr/share/applications/angel*.desktop` |
| Docs | `usr/share/doc/angelos/**` |
| Browser policy | `usr/lib/firefox/distribution/policies.json` |
| System config | `etc/angelos/**`, `etc/zsh/**`, `etc/pacman.d/angelos-repo.conf`, `etc/tmpfiles.d/angelos.conf`, `etc/polkit-1/rules.d/50-angelos-network-bluetooth.rules` |
| Skel configs | `etc/skel/.config/` for `angelos`, `angelvd`, `hypr`, `kitty`, `yazi`, `btop`, `fastfetch` |
| Systemd units | `etc/systemd/system/angelbootd.service`, `angelos-boot-video.service`, `angelos-bootmode.service`, `angelos-phase-filesystem.service`, `angelos-phase-hardware.service`, `angelos-phase-services.service`, `angelos-update-check.service`, `angelos-update-check.timer`, `angelos-user-setup.service`, `getty@tty1.service.d/boot-video.conf` |

### Not in this package

| Owner | Files | Reason |
| --- | --- | --- |
| `linux-angel` / `linux-angel-headers` | `/boot/vmlinuz-linux-angel*`, `/usr/lib/modules/**`, `/etc/mkinitcpio.d/linux-angel.preset`, `/usr/share/angelos/kernel/**`, `/usr/share/angelos/VERSION` | built by `kernel/PKGBUILD` |
| `angelos-keyring` | `/usr/share/pacman/keyrings/angelos-repo.asc` | built by `keyring/PKGBUILD` |
| ISO profile only | `profile/airootfs/etc/sudoers.d/angel` (live user without password), `getty@tty1.service.d/autologin.conf` (live autologin), `etc/security/pwquality.conf`, `etc/pam.d/system-auth`, `etc/hostname`, `etc/hosts`, `etc/vconsole.conf`, `etc/os-release`, `etc/mkinitcpio.conf`, `etc/modprobe.d/angelos.conf`, `etc/sysctl.d/90-angelos.conf`, `etc/systemd/journald.conf.d/angelos.conf`, empty skel/directory layout `.gitkeep` files | live-only files; the installer writes the target versions or copies the listed non-suite files |
| Build artifacts (untracked) | `/usr/local/bin/angelbootd` (compiled x86_64 binary from `src/angelbootd/`), `/usr/share/angelos/keys/angelos-repo.asc`, `/usr/share/angelos/repo/` (offline repository), `/usr/share/angelos/splash/*` (rendered from `branding/`) | generated by `make angelbootd`, `build.sh`, `make iso-repo`, `make assets` |

No suite file is kept loose in `profile/airootfs/` at the same time; the test
`tools/test-suite-package.py` fails if a suite path appears in both trees.

## Build

```bash
make suite       # makepkg -f --noconfirm --nodeps in packages/angelos-suite,
                 # then copy the package to profile/repo and update its database
make iso-repo    # depends on suite and kernel; adds angelos-suite + linux-angel
                 # and all dependencies to the offline repository
make iso         # assets, media, angelbootd, iso-repo, mkarchiso
```

`profile/packages.x86_64` includes `angelos-suite`, so `mkarchiso` installs the
suite into the live system from the offline repository (`[angelos]` ->
`profile/repo`). `angelos-install` appends `angelos-suite` to its `pacstrap`
package list and no longer copies suite files; it copies only
`/etc/security/pwquality.conf`, `/etc/systemd/journald.conf.d/angelos.conf`,
`/usr/local/bin/angelbootd`, `/usr/share/angelos/keys/angelos-repo.asc` and
`/usr/share/angelos/splash`.

Run `make suite` on Arch Linux (or in an Arch container) with `base-devel` and
`pacman-contrib` (`repo-add`); it reuses the same `makepkg` call style as
`make kernel`.

## Checks and limits

Offline checks (no Arch needed):

```bash
python3 tools/test-suite-package.py   # PKGBUILD fields, VERSION, inventory, backup, depends, installer, ISO wiring
bash -n packages/angelos-suite/PKGBUILD packages/angelos-suite/angelos-suite.install
python3 tools/ci-static-check.py
```

On Arch, `tools/test-suite-package.py` additionally runs
`makepkg --printsrcinfo` and checks `pkgbase` and `pkgver`.
`tools/verify-arch.sh` runs the same `--printsrcinfo` check for every PKGBUILD.

Only a real Arch run can verify these points:

- `makepkg` really builds `angelos-suite-<version>-1-any.pkg.tar.zst` and the
  `package()` step (copy of `rootfs/`, modes) works inside `makepkg`'s
  fakeroot environment.
- `tools/make-iso-repo.sh` resolves every dependency of `angelos-suite` against
  a real pacman database and downloads them offline.
- `mkarchiso` installs `angelos-suite` into the live system from the offline
  repository without file conflicts (the profile no longer carries suite
  files).
- `pacstrap` installs the suite into the target system with the offline
  `[angelos-local]` repository, and the installer's copy and verify steps pass
  on a real installation.
- On an existing installation created before this package, the suite files are
  owned by no package; `pacman -Syu` will then refuse the new package with
  "exists in filesystem". Install it once with
  `pacman -S --overwrite '/usr/local/bin/*' --overwrite '/usr/share/angelos/*' --overwrite '/etc/angelos/*' --overwrite '/etc/zsh/*' --overwrite '/etc/skel/.config/*' --overwrite '/etc/systemd/system/angel*' angelos-suite`
  or choose the overwrite option for the conflicting files. New ISO installs do
  not have this problem.
