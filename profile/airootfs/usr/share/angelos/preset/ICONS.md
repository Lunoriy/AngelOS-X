# AngelOS – Icon-Übersicht (Nerd Font)

Alle Icons sind Nerd-Font-Glyphen (Private Use Area). Sie erscheinen nur, wenn im Terminal eine **Nerd Font** eingestellt ist (siehe unten). Anzeige-Test: `/usr/share/angelos/preset/test-icons.sh` oder `icons`

## Distros (Prompt: Icon vor dem Usernamen, automatisch aus `/etc/os-release`)

| Icon | Codepoint | Name | Erkannt an |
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
|  | U+F31A | `nf-linux-tux` | **AngelOS** und alles Unbekannte (Fallback) |

## Umgebung / UI

| Icon | Codepoint | Name | Verwendung |
|:--:|:--|:--|:--|
|  | U+F07B | `nf-fa-folder` | Prompt: aktueller Pfad |
|  | U+F015 | `nf-fa-home` | frei verwendbar |
|  | U+F017 | `nf-fa-clock_o` | Prompt: Uhrzeit, Befehlsdauer; fastfetch: Uptime |
|  | U+F007 | `nf-fa-user` | frei verwendbar |
|  | U+F0E7 | `nf-fa-bolt` | Prompt: root-Shell |
|  | U+F233 | `nf-fa-server` | Prompt: SSH-Sitzung |
|  | U+F013 | `nf-fa-cog` | Prompt: Hintergrundjobs |
|  | U+F00D | `nf-fa-times` | Prompt: Fehler-Block (Exit-Code) |
|  | U+F00C | `nf-fa-check` | frei verwendbar |
|  | U+F071 | `nf-fa-warning` | frei verwendbar |
|  | U+F023 | `nf-fa-lock` | frei verwendbar |
|  | U+F084 | `nf-fa-key` | frei verwendbar |
|  | U+F019 | `nf-fa-download` | frei verwendbar |
|  | U+F093 | `nf-fa-upload` | frei verwendbar |
|  | U+F120 | `nf-fa-terminal` | fastfetch: Shell |
|  | U+F108 | `nf-fa-desktop` | fastfetch: Host |
|  | U+F009 | `nf-fa-th_large` | fastfetch: Desktop-Umgebung |
|  | U+F2D0 | `nf-fa-window_maximize` | fastfetch: Window-Manager |
|  | U+E795 | `nf-dev-terminal` | fastfetch: Terminal |
|  | U+F031 | `nf-fa-font` | fastfetch: Terminal-Schrift |
|  | U+F2DB | `nf-fa-microchip` | fastfetch: CPU |
|  | U+F0E4 | `nf-fa-tachometer` | fastfetch: GPU |
|  | U+F1C0 | `nf-fa-database` | fastfetch: RAM |
|  | U+F0EC | `nf-fa-exchange` | fastfetch: Swap |
|  | U+F0A0 | `nf-fa-hdd_o` | fastfetch: Disk |
|  | U+F26C | `nf-fa-television` | fastfetch: Display |
|  | U+F0AC | `nf-fa-globe` | fastfetch: lokale IP |
|  | U+F1EB | `nf-fa-wifi` | frei verwendbar |
|  | U+F240 | `nf-fa-battery_full` | fastfetch: Akku |
|  | U+F03E | `nf-fa-picture_o` | fastfetch: Wallpaper |
|  | U+F085 | `nf-fa-cogs` | fastfetch: Kernel; Prompt: Makefile |
|  | U+F1B2 | `nf-fa-cube` | fastfetch: Pakete |

## Sprachen / Projekt-Typen (Prompt erkennt sie am Dateinamen im aktuellen Ordner)

| Icon | Codepoint | Name | Verwendung |
|:--:|:--|:--|:--|
|  | U+E73C | `nf-dev-python` | pyproject.toml / requirements.txt / aktives venv |
|  | U+E718 | `nf-dev-nodejs_small` | package.json |
|  | U+E74E | `nf-dev-javascript_badge` | frei verwendbar |
|  | U+E628 | `nf-seti-typescript` | frei verwendbar |
|  | U+E7A8 | `nf-dev-rust` | Cargo.toml |
|  | U+E724 | `nf-dev-go` | go.mod |
|  | U+E738 | `nf-dev-java` | pom.xml / build.gradle |
|  | U+E739 | `nf-dev-ruby` | Gemfile |
|  | U+E73D | `nf-dev-php` | composer.json |
|  | U+E61E | `nf-custom-c` | frei verwendbar |
|  | U+E61D | `nf-custom-cpp` | CMakeLists.txt |
|  | U+E620 | `nf-seti-lua` | frei verwendbar |
|  | U+E777 | `nf-dev-haskell` | frei verwendbar |
|  | U+E755 | `nf-dev-swift` | frei verwendbar |
|  | U+E737 | `nf-dev-scala` | frei verwendbar |
|  | U+E769 | `nf-dev-perl` | frei verwendbar |
|  | U+E736 | `nf-dev-html5` | frei verwendbar |
|  | U+E749 | `nf-dev-css3` | frei verwendbar |
|  | U+E74B | `nf-dev-sass` | frei verwendbar |
|  | U+E7BA | `nf-dev-react` | frei verwendbar |
|  | U+E73E | `nf-dev-markdown` | frei verwendbar |
|  | U+E60B | `nf-seti-json` | frei verwendbar |
|  | U+E7C5 | `nf-dev-vim` | frei verwendbar |

## Tools / DevOps / Datenbanken

| Icon | Codepoint | Name | Verwendung |
|:--:|:--|:--|:--|
|  | U+E702 | `nf-dev-git` | frei verwendbar |
|  | U+E725 | `nf-dev-git_branch` | Prompt: Git-Branch |
|  | U+F09B | `nf-fa-github` | frei verwendbar |
|  | U+F296 | `nf-fa-gitlab` | frei verwendbar |
|  | U+E7B0 | `nf-dev-docker` | Dockerfile / compose.yaml |
|  | U+E71E | `nf-dev-npm` | frei verwendbar |
|  | U+F085 | `nf-fa-cogs` | Makefile |
|  | U+F313 | `nf-linux-nixos` | flake.nix / shell.nix |
|  | U+F0C2 | `nf-fa-cloud` | frei verwendbar |
|  | U+E7AD | `nf-dev-aws` | frei verwendbar |
|  | U+F1C0 | `nf-fa-database` | frei verwendbar |
|  | U+E76E | `nf-dev-postgresql` | frei verwendbar |
|  | U+E704 | `nf-dev-mysql` | frei verwendbar |
|  | U+E7A4 | `nf-dev-mongodb` | frei verwendbar |
|  | U+E76D | `nf-dev-redis` | frei verwendbar |
|  | U+F121 | `nf-fa-code` | frei verwendbar |
|  | U+F188 | `nf-fa-bug` | frei verwendbar |

## Nerd Font installieren
1. Eine Nerd Font wählen, z. B. **JetBrainsMono Nerd Font**, **FiraCode Nerd Font** oder **Hack Nerd Font** (nerdfonts.com/font-downloads).
2. Installieren:
   - Arch-basiert: `sudo pacman -S ttf-jetbrains-mono-nerd`
   - Allgemein: `.ttf`-Dateien nach `~/.local/share/fonts/` kopieren, dann `fc-cache -fv`
3. Prüfen: `fc-list | grep -i "nerd"`
4. Im Terminal als Schrift einstellen (am besten die **„Mono“-Variante**, z. B. „JetBrainsMono Nerd Font Mono“ – Icons haben dann exakt eine Zellenbreite).
5. Test: `/usr/share/angelos/preset/test-icons.sh` oder `icons` – erscheinen Kästchen oder „?“ statt Icons, fehlt die Nerd Font oder sie ist nicht ausgewählt.

Ohne Nerd Font: `export ANGELOS_ICONS=0` in der `.zshrc` (vor der `source`-Zeile) und `./install.sh --plain` für fastfetch.

> btop zeichnet keine Font-Icons (nur Box-Zeichen und Braille-Graphen) – dort gibt es nichts umzustellen.

## Terminal-Apps (zusätzlich zum Preset)

Diese Icons verwendet die gemeinsame TUI (`/usr/share/angelos/tui`) und der
System-Prompt. Ohne Nerd Font erscheinen die Textkürzel aus `ui.py` bzw.
`icons.zsh`.

| Icon | Codepoint | Name | Verwendung |
|:--:|:--|:--|:--|
|  | U+F001 | `nf-fa-music` | AngelPlayer / Audio-Stream |
|  | U+F04B | `nf-fa-play` | Wiedergabe |
|  | U+F04C | `nf-fa-pause` | Pause |
|  | U+F04D | `nf-fa-stop` | Stopp |
|  | U+F028 | `nf-fa-volume_up` | Lautstärke |
|  | U+F026 | `nf-fa-volume_off` | Stumm |
|  | U+F293 | `nf-fa-bluetooth_b` | Bluetooth |
|  | U+F1EB | `nf-fa-wifi` | WLAN |
|  | U+F0E8 | `nf-fa-sitemap` | LAN |
|  | U+F130 | `nf-fa-microphone` | Audio-Eingang |
|  | U+F013 | `nf-fa-cog` | Einstellungen |
|  | U+F025 | `nf-fa-headphones` | Headset |
|  | U+F11C | `nf-fa-keyboard_o` | Tastatur |
|  | U+F245 | `nf-fa-mouse_pointer` | Maus |
|  | U+F10B | `nf-fa-mobile` | Telefon |
|  | U+F109 | `nf-fa-laptop` | Computer |
|  | U+F002 | `nf-fa-search` | Suche |
|  | U+F021 | `nf-fa-refresh` | Aktualisieren |
|  | U+F1F8 | `nf-fa-trash_o` | Entfernen |
