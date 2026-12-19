# AngelOS! — Icon overview (Nerd Font)

All icons are Nerd Font glyphs (Private Use Area). They appear only when a Nerd Font is selected in the terminal (see below). Run `/usr/share/angelos/preset/test-icons.sh` or `icons` to test the current terminal.

## Distributions (prompt: icon before the username, automatically from `/etc/os-release`)

| Icon | Codepoint | Name | Detected by |
|:--:|:--|:--|:--|
|  | U+F303 | `nf-linux-archlinux` | `ID`/`ID_LIKE` = arch |
|  | U+F322 | `nf-linux-endeavour` | `ID`/`ID_LIKE` = endeavouros |
|  | U+F312 | `nf-linux-manjaro` | `ID`/`ID_LIKE` = manjaro |
|  | U+F306 | `nf-linux-debian` | `ID`/`ID_LIKE` = debian |
|  | U+F31B | `nf-linux-ubuntu` | `ID`/`ID_LIKE` = ubuntu |
|  | U+F30E | `nf-linux-linuxmint` | `ID`/`ID_LIKE` = linuxmint |
|  | U+F32A | `nf-linux-pop_os` | `ID`/`ID_LIKE` = pop |
|  | U+F309 | `nf-linux-elementary` | `ID`/`ID_LIKE` = elementary |
|  | U+F327 | `nf-linux-kali_linux` | `ID`/`ID_LIKE` = kali |
|  | U+F315 | `nf-linux-raspberry_pi` | `ID`/`ID_LIKE` = raspbian |
|  | U+F30A | `nf-linux-fedora` | `ID`/`ID_LIKE` = fedora |
|  | U+F316 | `nf-linux-redhat` | `ID`/`ID_LIKE` = rhel |
|  | U+F304 | `nf-linux-centos` | `ID`/`ID_LIKE` = centos |
|  | U+F314 | `nf-linux-opensuse` | `ID`/`ID_LIKE` = opensuse |
|  | U+F313 | `nf-linux-nixos` | `ID`/`ID_LIKE` = nixos |
|  | U+F300 | `nf-linux-alpine` | `ID`/`ID_LIKE` = alpine |
|  | U+F30D | `nf-linux-gentoo` | `ID`/`ID_LIKE` = gentoo |
|  | U+F32E | `nf-linux-void` | `ID`/`ID_LIKE` = void |
|  | U+F31A | `nf-linux-tux` | **AngelOS** and anything unknown (fallback) |

## Environment / UI

| Icon | Codepoint | Name | Use |
|:--:|:--|:--|:--|
|  | U+F07B | `nf-fa-folder` | Prompt: current path |
|  | U+F015 | `nf-fa-home` | free to use |
|  | U+F017 | `nf-fa-clock_o` | Prompt: time, command duration; fastfetch: uptime |
|  | U+F007 | `nf-fa-user` | free to use |
|  | U+F0E7 | `nf-fa-bolt` | Prompt: root shell |
|  | U+F233 | `nf-fa-server` | Prompt: SSH session |
|  | U+F013 | `nf-fa-cog` | Prompt: background jobs |
|  | U+F00D | `nf-fa-times` | Prompt: error block (exit code) |
|  | U+F00C | `nf-fa-check` | free to use |
|  | U+F071 | `nf-fa-warning` | free to use |
|  | U+F023 | `nf-fa-lock` | free to use |
|  | U+F084 | `nf-fa-key` | free to use |
|  | U+F019 | `nf-fa-download` | free to use |
|  | U+F093 | `nf-fa-upload` | free to use |
|  | U+F120 | `nf-fa-terminal` | fastfetch: shell |
|  | U+F108 | `nf-fa-desktop` | fastfetch: Host |
|  | U+F009 | `nf-fa-th_large` | fastfetch: desktop environment |
|  | U+F2D0 | `nf-fa-window_maximize` | fastfetch: window manager |
|  | U+E795 | `nf-dev-terminal` | fastfetch: Terminal |
|  | U+F031 | `nf-fa-font` | fastfetch: terminal font |
|  | U+F2DB | `nf-fa-microchip` | fastfetch: CPU |
|  | U+F0E4 | `nf-fa-tachometer` | fastfetch: GPU |
|  | U+F1C0 | `nf-fa-database` | fastfetch: RAM |
|  | U+F0EC | `nf-fa-exchange` | fastfetch: Swap |
|  | U+F0A0 | `nf-fa-hdd_o` | fastfetch: Disk |
|  | U+F26C | `nf-fa-television` | fastfetch: Display |
|  | U+F0AC | `nf-fa-globe` | fastfetch: local IP |
|  | U+F1EB | `nf-fa-wifi` | free to use |
|  | U+F240 | `nf-fa-battery_full` | fastfetch: battery |
|  | U+F03E | `nf-fa-picture_o` | fastfetch: wallpaper |
|  | U+F085 | `nf-fa-cogs` | fastfetch: kernel; prompt: Makefile |
|  | U+F1B2 | `nf-fa-cube` | fastfetch: packages |

## Languages / project types (the prompt detects them from filenames in the current directory)

| Icon | Codepoint | Name | Use |
|:--:|:--|:--|:--|
|  | U+E73C | `nf-dev-python` | pyproject.toml / requirements.txt / active venv |
|  | U+E718 | `nf-dev-nodejs_small` | package.json |
|  | U+E74E | `nf-dev-javascript_badge` | free to use |
|  | U+E628 | `nf-seti-typescript` | free to use |
|  | U+E7A8 | `nf-dev-rust` | Cargo.toml |
|  | U+E724 | `nf-dev-go` | go.mod |
|  | U+E738 | `nf-dev-java` | pom.xml / build.gradle |
|  | U+E739 | `nf-dev-ruby` | Gemfile |
|  | U+E73D | `nf-dev-php` | composer.json |
|  | U+E61E | `nf-custom-c` | free to use |
|  | U+E61D | `nf-custom-cpp` | CMakeLists.txt |
|  | U+E620 | `nf-seti-lua` | free to use |
|  | U+E777 | `nf-dev-haskell` | free to use |
|  | U+E755 | `nf-dev-swift` | free to use |
|  | U+E737 | `nf-dev-scala` | free to use |
|  | U+E769 | `nf-dev-perl` | free to use |
|  | U+E736 | `nf-dev-html5` | free to use |
|  | U+E749 | `nf-dev-css3` | free to use |
|  | U+E74B | `nf-dev-sass` | free to use |
|  | U+E7BA | `nf-dev-react` | free to use |
|  | U+E73E | `nf-dev-markdown` | free to use |
|  | U+E60B | `nf-seti-json` | free to use |
|  | U+E7C5 | `nf-dev-vim` | free to use |

## Tools / DevOps / databases

| Icon | Codepoint | Name | Use |
|:--:|:--|:--|:--|
|  | U+E702 | `nf-dev-git` | free to use |
|  | U+E725 | `nf-dev-git_branch` | Prompt: Git branch |
|  | U+F09B | `nf-fa-github` | free to use |
|  | U+F296 | `nf-fa-gitlab` | free to use |
|  | U+E7B0 | `nf-dev-docker` | Dockerfile / compose.yaml |
|  | U+E71E | `nf-dev-npm` | free to use |
|  | U+F085 | `nf-fa-cogs` | Makefile |
|  | U+F313 | `nf-linux-nixos` | flake.nix / shell.nix |
|  | U+F0C2 | `nf-fa-cloud` | free to use |
|  | U+E7AD | `nf-dev-aws` | free to use |
|  | U+F1C0 | `nf-fa-database` | free to use |
|  | U+E76E | `nf-dev-postgresql` | free to use |
|  | U+E704 | `nf-dev-mysql` | free to use |
|  | U+E7A4 | `nf-dev-mongodb` | free to use |
|  | U+E76D | `nf-dev-redis` | free to use |
|  | U+F121 | `nf-fa-code` | free to use |
|  | U+F188 | `nf-fa-bug` | free to use |

## Installing a Nerd Font
1. Choose a Nerd Font, e.g. **JetBrainsMono Nerd Font**, **FiraCode Nerd Font**, or **Hack Nerd Font** (nerdfonts.com/font-downloads).
2. Install it:
   - Arch-based: `sudo pacman -S ttf-jetbrains-mono-nerd`
   - General: copy the `.ttf` files to `~/.local/share/fonts/`, then run `fc-cache -fv`
3. Check: `fc-list | grep -i "nerd"`
4. Select it as the terminal font (preferably the **“Mono” variant**, e.g. “JetBrainsMono Nerd Font Mono” — icons then occupy exactly one cell).
5. Test: `/usr/share/angelos/preset/test-icons.sh` or `icons` — if boxes or “?” appear instead of icons, the Nerd Font is missing or not selected.

Without a Nerd Font, switch to text labels: `export ANGELOS_ICONS=0` for the current session or `angel config set PRESET_ICONS 0` permanently. The latter also switches fastfetch to `config-plain.jsonc`.

> btop does not draw font icons (only box-drawing and Braille glyphs) — there is nothing to configure there.

## Terminal apps (in addition to the preset)

These icons are used by the shared TUI (`/usr/share/angelos/tui`) and the
system prompt. Without a Nerd Font, the text labels from `ui.py` and
`icons.zsh` are shown.

| Icon | Codepoint | Name | Use |
|:--:|:--|:--|:--|
|  | U+F001 | `nf-fa-music` | AngelPlayer / audio stream |
|  | U+F04B | `nf-fa-play` | playback |
|  | U+F04C | `nf-fa-pause` | pause |
|  | U+F04D | `nf-fa-stop` | stop |
|  | U+F028 | `nf-fa-volume_up` | volume |
|  | U+F026 | `nf-fa-volume_off` | muted |
|  | U+F293 | `nf-fa-bluetooth_b` | Bluetooth |
|  | U+F1EB | `nf-fa-wifi` | Wi-Fi |
|  | U+F0E8 | `nf-fa-sitemap` | LAN |
|  | U+F130 | `nf-fa-microphone` | audio input |
|  | U+F013 | `nf-fa-cog` | settings |
|  | U+F025 | `nf-fa-headphones` | headset |
|  | U+F11C | `nf-fa-keyboard_o` | keyboard |
|  | U+F245 | `nf-fa-mouse_pointer` | mouse |
|  | U+F10B | `nf-fa-mobile` | phone |
|  | U+F109 | `nf-fa-laptop` | computer |
|  | U+F002 | `nf-fa-search` | search |
|  | U+F021 | `nf-fa-refresh` | refresh |
|  | U+F1F8 | `nf-fa-trash_o` | remove |
