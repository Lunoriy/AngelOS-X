# AngelOS!

**1.0 „Auriel“ · AngelOS! Kernel 1.0 (Fable) · Terminal-only · Offline-Installer**

AngelOS! ist ein eigenständiges, Linux-basiertes Betriebssystem mit eigener
Identität und einer konsequent terminalorientierten Oberfläche. Es gibt keinen
klassischen Desktop: Terminalfenster bilden die gesamte Benutzerumgebung.
Darunter liegen **AngelOS! Kernel 1.0 (Fable)** – gebaut aus der offiziellen
Arch-Kernelkonfiguration –, ein eigener Boot-Ablauf, eine eigene Shell, ein
eigenes Terminal-Design und ein zentrales Logging.

Dieses Repository enthält das vollständige Fundament: Offline-Repository mit
dem AngelOS! Kernel 1.0 (Fable), archiso-Profil, Boot-Overlay, Shell-Umgebung,
System-CLI, Logging, Hyprland-Konfiguration, Installer für Festplattensysteme,
eigene signierte Update-Kanäle, mitgelieferte Medien und eine
Passwortrichtlinie für installierte Systeme. Dazu kommen das mitgelieferte
**Preset** (fastfetch, btop, Zsh-Prompt) und fünf Terminal-Apps im gleichen
Design: Medienplayer, Bluetooth, Netzwerk, Audio und Einstellungen.

---

## Kernel: AngelOS! Kernel 1.0 (Fable)

Das Installer-ISO enthält **AngelOS! Kernel 1.0 (Fable)** als Paket
`linux-angel`. Es wird aus der offiziellen Arch-Kernelkonfiguration
(`/boot/config-linux`) plus `kernel/angelos.fragment` gebaut, stellt `linux`
bereit und ersetzt das Arch-Paket im Live- und Zielsystem. Der Kernel wird
weder auf dem Zielsystem erwartet noch während der Installation nachgeladen.

- Live-ISO: `linux-angel` + `linux-firmware`, UEFI-Boot über systemd-boot
- Zielsystem: `linux-angel` wird aus `/usr/share/angelos/repo` installiert
- Offline-Repository: Kernel, Basis-, Abhängigkeits- und optionale Installer-Pakete
- Initramfs: `vmlinuz-linux-angel`, `initramfs-linux-angel.img` und Fallback
- Anpassungen: Fable-Identität, 1000 Hz, BBR/fq, ZRAM/ZSWAP, LUKS2, vollständige
  Dateisysteme, DRM-Overlay, AppArmor und Terminal-Hardware

Damit funktioniert die Installation auf einer **leeren Platte ohne bestehendes
Betriebssystem und ohne Netzwerk**. Das Offline-Repository wird beim Build aus
den offiziellen Arch-Paketen und dem lokal gebauten Kernel erzeugt und im
Live-System lokal mit `TrustAll` gelesen; die Ed25519-Signierung betrifft die
eigenen Update-Kanäle.

---

## Komponenten

| Komponente | Technik | Umsetzung |
| --- | --- | --- |
| **AngelOS! Kernel** | `linux-angel` 1.0 (Fable), aus Arch-Konfiguration gebaut | `kernel/`, `profile/repo/`, `profile/packages.x86_64` |
| **AngelBoot** | DRM-Overlay-Daemon (C, libdrm) über der echten Kernel-Konsole | `src/angelbootd/`, `angelboot` |
| **AngelShell** | Zsh + eigene Module, Prompt, History, Guard, Profile | `profile/airootfs/etc/zsh/`, `.../usr/share/angelos/shell/` |
| **AngelTerminal UI** | Hyprland 0.57 (Lua-Config) + kitty + hyprpaper/mpvpaper | `.../etc/skel/.config/hypr/`, `.../kitty/`, `angelbg` |
| **AngelLog** | Python-Frontend für journald mit Farben, Filtern, Live-Modus | `.../usr/local/bin/angellog` |
| **angel CLI** | Status, Monitoring, Boot, Konfiguration, Themes, Diagnose | `.../usr/local/bin/angel` |
| **Preset** | fastfetch, btop-Theme, Zsh-Prompt, Nerd-Font-Icons | `.../usr/share/angelos/preset/`, `.../shell/` |
| **AngelPlayer** | Medienplayer (VLC-Umbau) mit mpv-IPC, Playlist, Spulen | `.../tui/media.py`, `angel-media` |
| **AngelVD** | Video/Audio über die libVLC-Engine, URL-Streams und lokale Dateien | `.../tui/angelvd.py`, `angelVD` |
| **Desktop-Apps** | Firefox, Discord/Vencord, Telegram und Thunderbird; transparente Fenster und Shortcuts | `.../hypr/conf/rules.lua`, Installer-Extras |
| **Bluetooth** | BlueZ-Manager inkl. Pairing-Agent, Akkustand | `.../tui/bluetooth.py`, `angel-bt` |
| **Netzwerk** | NetworkManager für WLAN/LAN, IP, Gateway, DNS | `.../tui/network.py`, `angel-net` |
| **Audio** | PipeWire-Ausgabe/Eingabe/Streams und Standardgeräte | `.../tui/audio.py`, `angel-audio` |
| **Einstellungen** | Darstellung, System, Preset und App-Start | `.../tui/settings.py`, `angel-settings` |
| **Branding** | Banner, Emblem und Wortmarke aus einer Bildquelle | `branding/boot-splash.png`, `tools/make-branding.py` |
| **Boot-Banner** | Banner als DRM-Overlay, Emblem daraus freigestellt | `tools/splash-import.py` |
| **Installer** | UEFI, GPT, ext4/btrfs, LUKS2, Benutzer- und Paketauswahl | `angelos-install`, `angelos-extra-packages` |
| **Update-Kanäle** | `stable`, `preview`, `nightly` mit pacman-Repo | `angel channel`, `/etc/angelos/channels/` |
| **Signierung** | Ed25519 für eigene Update-Kanäle, Datenbank und Keyring | `tools/sign-repo.sh`, `keyring/` |
| **Passwortrichtlinie** | pam_pwquality + `angel-passwd`, 12 Zeichen/3 Gruppen | `/etc/security/pwquality.conf` |
| **Medien** | 12-s-MP4-Loop und Startsound mitgeliefert | `backgrounds/`, `sounds/`, `tools/make-media.py` |
| **ISO** | archiso-Profil, UEFI/systemd-boot, fünf Boot-Modi inkl. Installer | `profile/`, `build.sh` |

### AngelBoot – echtes Overlay statt Ladebildschirm

`angelbootd` legt das AngelOS!-Logo als **Alpha-transparente DRM-Overlay-Ebene**
über die laufende Framebuffer-Konsole. Die echten Kernel- und Systemmeldungen
bleiben darunter sichtbar und scrollen weiter. Es gibt keinen Plymouth-Splash,
der den Text verdeckt.

- Einblendung über die DRM-Property `alpha`, vormultipliziertes ARGB8888
- Größe: maximal 42 % der Bildschirmbreite, Position oberhalb der Mitte
- Ohne Overlay-Ebene beendet sich der Daemon mit Status 3 – der Boot läuft
  normal weiter (kein schwarzer Bildschirm)
- Boot-Phasen schreiben ihre Zeitmessung nach `/run/angelos/boot.timeline`
  und als Zeile ins Kernel-Log (`/dev/kmsg`), damit sie im echten Boot-Text
  erscheinen
- Abschluss: `SYSTEM READY in <Sekunden>s` plus Gesamtdauer in Millisekunden

### Boot-Modi

Fünf systemd-boot-Einträge sind vorbereitet. Der **Installer ist der
Standard-Eintrag**; das Live-System bleibt über „Normal“ erreichbar:

| Eintrag | Kernel-Parameter | Verhalten |
| --- | --- | --- |
| **Installer** | `angelos.boot=installer` | startet `angelos-install` direkt auf tty1 (Standard) |
| Normal | `angelos.boot=normal` | Splash-Overlay, AngelTerminal startet |
| Verbose | `loglevel=7 angelos.boot=verbose` | mehr Kernelmeldungen |
| Recovery | `angelos.boot=recovery` | kein Hyprland, Rettungsshell auf tty1 |
| Debug | `loglevel=8 ignore_loglevel systemd.log_level=debug` | maximale Diagnose |

### Splash-Themes

`minimal`, `dark-angel`, `technical-hud` – jeweils mit eigenem Emblem, eigener
Deckkraft und passender Shell-/Terminal-Palette. Umschalten:
`sudo angel boot splash technical-hud`, Shell-Theme: `angel theme set minimal`.

### Eigenes Boot-Splash-Banner

Ein eigenes Banner (PNG mit Alpha empfohlen) wird auf die Boot-Overlay-Größe
skaliert und in alle Splash-Themes geschrieben:

```bash
# Banner nach branding/boot-splash.png legen, dann:
make splash SPLASH=branding/boot-splash.png
# oder gezielt für ein Theme, mit leichter Transparenz:
python3 tools/splash-import.py banner.png --themes dark-angel --opacity 0.85
```

Das Banner ist die **einzige Quelle** für das Erscheinungsbild. `make assets`
liest `branding/boot-splash.png`, schreibt das Banner als `banner.rgba` in alle
Splash-Themes und schneidet daraus das Emblem (links) sowie die Wortmarke
(rechts) als `branding/angelos-logo.png` und `branding/angelos-wordmark.png`
frei. Die früheren separat gezeichneten Theme-Logos gibt es nicht mehr.

Das Banner darf breit sein (z. B. 2103 × 748); `angelbootd` skaliert es auf
höchstens 42 % der Bildschirmbreite und setzt es mittig in den oberen Bereich.
Weiß auf transparent bleibt dabei über dem dunklen Terminal und dem
Kerneltext lesbar. Ein deckendes Banner verdeckt den Kerneltext in seinem
Bereich – mit `--opacity 0.85` bleibt er durchscheinend. JPEG wird nur mit
installiertem Pillow (`pacman -S python-pillow`) gelesen, PNG ohne
Zusatzpakete.

`banner.rgba` hat Vorrang vor `logo.rgba`; `angelbootd` nutzt zuerst das
Banner und fällt nur dann auf das Emblem zurück, wenn kein Banner vorhanden
ist. `make splash` ersetzt jederzeit nur das Banner, ohne das Emblem neu
auszuschneiden.

### Update-Kanäle

`stable`, `preview` und `nightly` liegen als pacman-Repositories unter
`/etc/angelos/channels/`. `sudo angel channel set preview` schreibt den
aktiven Kanal und `/etc/pacman.d/angelos-repo.conf`; `angel update` ruft
`pacman -Syu` auf. Die Server-Adressen (`repo.angelos.invalid`) sind
Platzhalter und müssen auf den eigenen Repository-Host zeigen. Die
Erstinstallation ist vollständig offline; Updates über diese Kanäle benötigen
später eine Netzwerkverbindung.

### Preset und Terminal-Apps

Das mitgelieferte Preset ist der Standard-Look: **schwarz/weiß, transparent,
video-tauglich**. fastfetch zeigt beim ersten Login Logo und Systemdaten, btop
nutzt das Graustufen-Theme `angelos`, der Zsh-Prompt arbeitet mit hellen
Graustufen und Nerd-Font-Icons. Ohne Nerd Font schaltet `ANGELOS_ICONS=0` auf
Textkürzel um. Reparieren: `angel preset install`; Status: `angel preset status`.

Fünf Terminal-Apps teilen dieselbe Oberfläche (`curses`, Graustufen 245–255,
keine Hintergrundfarben, Box-Zeichen, ASCII-Fallback):

| App | Aufruf | Funktion |
| --- | --- | --- |
| **AngelPlayer** | `angel media` | VLC-Umbau: Bibliothek, Playlist, Pause, Spulen, Lautstärke, Wiederholen/Zufall; Wiedergabe über mpv-IPC (Video öffnet ein mpv-Fenster) |
| **Bluetooth** | `angel bt` | Adapter ein/aus, Suche, Koppeln mit Passkey/PIN-Agent, Verbinden, Vertrauen, Entfernen, Akkustand |
| **Netzwerk** | `angel net` | WLAN suchen/verbinden, LAN steuern, gespeicherte Verbindungen, IP/Gateway/DNS |
| **Audio** | `angel audio` | Ausgabegeräte, Eingabegeräte und Streams; Standard setzen, Lautstärke, Stumm |
| **Einstellungen** | `angel settings` | Theme, Transparenz, Hintergrund, Startsound, Update-Kanal, Hostname, Zeitzone, Passwort, Preset |

**AngelVD** ergänzt die fünf Apps um eine eigene libVLC-Komponente. Sie ruft
VLC nicht als externes Programm auf, sondern lädt `libvlc` direkt über
`ctypes`. MP4/MP3 und weitere VLC-Formate lassen sich per HTTP/HTTPS oder aus
dem Dateisystem öffnen; Pause, Spulen, Lautstärke, Geschwindigkeit, Vollbild,
Untertitel und Audio-/Videospuren steuert die gemeinsame Graustufen-TUI.

```bash
angelVD https://example.com/video.mp4
angelVD --audio https://example.com/music.mp3
angelVD --fullscreen ~/Videos/movie.mp4
angelVD stop
```

`angel vd <URL>` ist der gleiche Einstieg über die Angel-CLI. Der grafische
Modus öffnet ein libVLC-Videofenster; `--audio` und `--terminal` bleiben ohne
Videofenster. Der Terminal-Modus gibt Audio wieder – für sichtbares Video ist
der grafische Modus vorgesehen. Die Engine-Pakete sind `libvlc`,
`vlc-plugins-base`, `vlc-plugins-extra`, `vlc-plugins-video-output` und
`vlc-plugin-pulse`; VLC 3 nutzt unter Hyprland XWayland (über Hyprland
bereits vorhanden).

### Desktop-Apps und Transparenz

Firefox, Discord (mit Vencord), Telegram Desktop und Thunderbird sind
optionale Pakete in der Installer-Checkliste. Hyprland blendet ihre Fenster
im Preset transparent ein (`0.92` aktiv, `0.88` inaktiv) und schaltet sie im
Vollbild auf deckend. Die Regeln liegen in `conf/rules.lua`; die Shortcuts
sind `SUPER+ALT+F` (Firefox), `SUPER+ALT+D` (Discord/Vencord) und
`SUPER+ALT+T` (Telegram).

Vencord ist kein offizielles Arch-Paket. Wird es im Installer gewählt, wird
Discord automatisch mitinstalliert und der offizielle Vencord-Installer als
`angel vencord` bereitgestellt. Nach dem ersten Discord-Start führt man
`angel vencord` einmal aus; der Helfer lädt den Upstream-Installer und patcht
die vorhandene Discord-Installation.

```bash
angel vencord
```

`angel center` startet das Kontrollzentrum mit allen fünf Terminal-Apps. Schreibende
Systemaktionen laufen zuerst normal und eskalieren nur bei fehlender
Berechtigung nach sudo; das Passwort wird ausschließlich über stdin übergeben
und nie angezeigt. Die fünf Werkzeug-Apps haben `--selftest` für die
Parser-Prüfung.

---

## Repository

```
AngelOS!/
├── VERSION                     Release-Identität (1.0 „Auriel“, Fable-Kernel)
├── Makefile                    assets · angelbootd · kernel · iso-repo · iso · run · check
├── build.sh                    ISO-Build (rendert pacman.conf, ruft mkarchiso)
├── kernel/                     AngelOS! Kernel 1.0 (Fable)
│   ├── PKGBUILD                linux-angel (Arch-Konfiguration + Fable)
│   ├── angelos.fragment        AngelOS!-Kernel-Anpassungen
│   ├── linux-angel.preset      mkinitcpio-Preset
│   ├── 0001-angelos-boot-announcement.patch  Boot-Ankündigung
│   ├── patches/                Konventionen für weitere Patches
│   └── modules/angelos_ident/  Identitätsmodul (/dev/angelos)
├── keyring/                    angelos-keyring (Signaturprüfung)
├── keys/                       öffentlicher Repository-Schlüssel (make keys)
├── src/angelbootd/             DRM-Overlay-Daemon
├── profile/
│   ├── profiledef.sh           archiso-Profil (UEFI, squashfs/zstd)
│   ├── packages.x86_64         Paketauswahl (fastfetch, eza, bluez/bluez-utils)
│   ├── pacman.conf.in          Vorlage mit lokalem [angelos]-Repo
│   ├── airootfs/usr/share/angelos/repo/  Offline-Paketquelle im ISO
│   ├── efiboot/                systemd-boot-Einträge
│   └── airootfs/               Live-Dateisystem (etc, home-skels, Tools)
│       ├── usr/share/angelos/preset/   fastfetch, btop, Prompt, ICONS.md
│       ├── usr/share/angelos/tui/      gemeinsame TUI + fünf Apps + AngelVD
│       └── usr/local/bin/angel-{media,bt,net,audio,settings,center} + angelVD + angel-vencord
├── branding/                   Boot-Banner, freigestelltes Emblem + Wortmarke
├── tools/                      Branding, Medien, Offline-Repo, Signierung, Checks, QEMU-Runner
└── docs/konzept.md             Projektkonzept und technische Festlegungen
```

---

## Bauen

Voraussetzungen: **Arch Linux** (oder Arch-Container) mit `base-devel`,
`archiso`, `pacman-contrib`, `libdrm`, `python`; für `make media` zusätzlich
`ffmpeg`, `python-numpy` und `python-pillow`. `make kernel` benötigt die
offizielle Arch-Kernelkonfiguration `/boot/config-linux` (oder eine geprüfte
`kernel/arch.config`) sowie die üblichen Kernel-Build-Werkzeuge. Der
Build-Rechner braucht einmalig Internet, um Quellen und Offline-Repository zu
füllen.

```bash
sudo pacman -S --needed base-devel archiso pacman-contrib libdrm python \
  ffmpeg python-numpy python-pillow

make check          # Syntax- und Konsistenzprüfungen
make check-patches  # Kernel-Patches gegen die Quellen prüfen
make assets         # Banner importieren, Emblem/Wortmarke ausschneiden
make media          # MP4-Hintergrund und Startsound erzeugen (ffmpeg)
make splash         # optional: nur ein neues Boot-Banner importieren
make angelbootd     # Overlay-Daemon kompilieren (nach build/angelbootd)
make kernel         # AngelOS! Kernel 1.0 (Fable) bauen
make keys           # Ed25519-Repository-Schlüssel erzeugen/exportieren
make repo           # optionales Update-Repository bauen und signieren
make keyring        # angelos-keyring-Paket bauen
make iso-repo       # Kernel + Basis-/Zusatzpakete ins Offline-Repository laden
make iso            # Offline-Installer-ISO in out/ bauen
make run            # ISO in QEMU (UEFI, virtio-gpu) starten
```

`make iso` ist der vollständige Weg: Es baut Assets, Medien und den
Overlay-Daemon, baut den AngelOS! Kernel 1.0 (Fable), lädt einmalig das
komplette Zielsystem inklusive Kernel, aller Abhängigkeiten und der optionalen
Installer-Pakete nach `profile/repo` und ruft anschließend `build.sh` auf. Der Build-Rechner braucht dafür Internet;
**die spätere Installation nicht**. `make iso` wird als normaler Benutzer gestartet und eskaliert für
`pacman`/`mkarchiso` selbst per `sudo`. `build.sh` rendert `profile/pacman.conf`
mit dem absoluten Pfad zum lokalen Repository.

Ergebnis: `out/angelos-<YYYY.MM.DD>-x86_64.iso`

---

## Benutzung

Das ISO startet standardmäßig direkt im **AngelOS!-Installer** auf tty1.
Der Installer partitioniert die gewählte Platte und installiert den
AngelOS! Kernel 1.0 (Fable) sowie die vollständige Paketliste aus dem
**Offline-Repository auf der ISO**. Es wird weder ein bestehendes Betriebssystem noch eine
Netzwerkverbindung vorausgesetzt. Preset, Themes, Splash, Hyprland-, Kitty- und
fastfetch-Design werden ins Zielsystem übernommen. Für das Live-System im
Bootmenü **Normal** wählen; dort öffnet sich das Terminalfenster mit
AngelShell. Der Live-Benutzer heißt `angel`
(autologin auf tty1, `sudo` ohne Passwort – nur für das Live-System gedacht).

| Befehl | Wirkung |
| --- | --- |
| `angel center` | Kontrollzentrum für alle Terminal-Apps |
| `angel vd <URL>` | AngelVD: Video/Audio über libVLC (auch `angelVD <URL>`) |
| `angelVD stop` | Laufende AngelVD-Wiedergabe beenden |
| `angel vencord` | Vencord für die vorhandene Discord-Installation einrichten |
| `angel media` | Medienplayer (VLC-Umbau) mit mpv |
| `angel bt` | Bluetooth-Manager |
| `angel net` | WLAN-/LAN-Manager |
| `angel audio` | Audio-Ein-/Ausgabe und Streams |
| `angel settings` | Einstellungen für Darstellung, System und Preset |
| `angel preset status` | fastfetch/btop-Preset prüfen, `install` repariert |
| `angel status` | Systemübersicht mit CPU, RAM, GPU, Netz, Theme |
| `angel monitor` | Live-Monitoring (btop) |
| `angel boot timeline` | Boot-Phasen und Dauer in Millisekunden |
| `angel boot status` | Modus, Splash-Theme, Deckkraft, Startsound |
| `angel theme set <name>` | Shell-, Terminal- und Hyprland-Palette |
| `angel transparency 0.9` | Deckkraft der Terminalfenster |
| `angel profile set admin` | Shell-Profil wechseln |
| `angel config set KEY WERT` | Benutzereinstellung schreiben |
| `angel doctor` | Systemdiagnose |
| `sudo angel install` | Installer für Festplattensysteme starten |
| `sudo angelos-install --user angel --extras firefox,vencord` | Installer mit festen Zusatzpaketen (ohne Checkliste) |
| `angel channel list` | Update-Kanäle anzeigen |
| `sudo angel channel set preview` | Kanal wechseln, Repo neu schreiben |
| `angel update` | System über den aktiven Kanal aktualisieren |
| `angel-passwd` | Passwort mit Richtlinienprüfung ändern |
| `angellog -f` | Live-Logging mit Farben und Prioritäten |
| `angellog -p err -b` | nur Fehler des aktuellen Boots |

Der Installer fragt im Terminal nach dem **Benutzernamen**, dem **root-Passwort**
und dem **Benutzer-Passwort**. Anschließend öffnet sich eine Checkliste für
Zusatzpakete (yazi, cava, firefox, discord, vencord, …). `btop`, `fastfetch`,
`eza` und `fzf` gehören bereits zur Basis. Für Automatisierung: `--user NAME`,
`--extras LISTE` oder `--no-extras`; `--yes` überspringt die interaktive
Paketauswahl. Bei `vencord` wird `discord` automatisch ergänzt; der Patch läuft
nach dem ersten Discord-Start über `angel vencord`.

Globale Tastenkürzel: `SUPER+Return` Terminal, `SUPER+SHIFT+C` Kontrollzentrum,
`SUPER+ALT+M` Medien, `SUPER+ALT+B` Bluetooth, `SUPER+ALT+N` Netzwerk,
`SUPER+ALT+A` Audio, `SUPER+ALT+E` Einstellungen, `SUPER+ALT+F` Firefox,
`SUPER+ALT+D` Discord/Vencord, `SUPER+ALT+T` Telegram, `SUPER+D` Monitor,
`SUPER+SHIFT+L` Live-Log, `SUPER+B` Hintergrund wechseln, `SUPER+1…0`
Workspaces, `SUPER+SHIFT+1…0` Fenster verschieben, `SUPER+F` Vollbild.

Konfiguration:

- System: `/etc/angelos/terminal.conf`, `/etc/angelos/boot.conf`
- Benutzer: `~/.config/angelos/settings.conf`
- Shell: `/etc/zsh/zshrc` + `/usr/share/angelos/shell/*.zsh`
- Hyprland: `~/.config/hypr/hyprland.lua` + `conf/*.lua`
- kitty: `~/.config/kitty/kitty.conf` + `angel-theme.conf`, `angel-opacity.conf`
- Themes: `/usr/share/angelos/themes/<name>/theme.conf`

---

## Stand und Grenzen

**Umgesetzt:** Offline-Installer-ISO mit AngelOS! Kernel 1.0 (Fable) und
vollständigem Ziel-Repository, archiso-Profil mit UEFI-Boot und fünf Boot-Modi
inklusive direkt startendem Installer, Overlay-Daemon inklusive
Phasen-/Zeitmessung, AngelShell mit Prompt, Autosuggestions, Syntaxfarben,
History, Befehlsschutz und Profilen, `angel`-CLI, AngelLog,
Hyprland-Lua-Konfiguration, kitty mit Transparenz, Hintergrunddienst für
JPEG/MP4, Installer für Festplattensysteme (UEFI, ext4/btrfs, LUKS2),
signierte Update-Kanäle mit Keyring, `stable`/`preview`/`nightly`,
12-s-MP4-Hintergrund und Startsound, Passwortrichtlinie über pam_pwquality und
`angel-passwd`, Branding aus dem mitgelieferten Banner, das fest eingebaute
Preset (fastfetch, btop, Prompt, Icons), fünf Terminal-Apps (Medienplayer,
Bluetooth, Netzwerk, Audio, Einstellungen), die libVLC-Streaming-Komponente
AngelVD, optionale Desktop-Apps mit transparenten Fenstern (Firefox, Discord,
Telegram, Thunderbird, Vencord-Helfer), Prüfskripte mit `--selftest`-Parsern
und TUI-Smoke-Tests.

**In dieser Umgebung nicht ausgeführt:** der Kernel- und ISO-Build (`make kernel`
/ `make iso`, kein Arch, kein `mkarchiso`, keine Root-Rechte), der
Offline-Repository-Build, der
Overlay-Daemon auf echter DRM-Hardware, die
Hyprland-Sitzung, ein echter Installationslauf auf einer Platte, die
transparenten GUI-Fenster und der Vencord-Patch sowie der GPG-/repo-add-Lauf
(kein `gpg`/`repo-add` in dieser Umgebung). Die fünf Apps
wurden mit Parser-Selbsttests und in einer PTY mit simulierten Werkzeugen
gerendert und beendet. AngelVD wurde mit Parser-Selbsttest und in einer PTY
gegen eine nachgebaute libVLC-Schnittstelle geprüft; die Engine wurde zusätzlich
gegen die echte Arch-libVLC-3.0.24 geladen und in beiden Modi initialisiert.
Echte Wiedergabe, Videoausgabe, Ton, Untertitel und die Nerd-Font-Darstellung
im Zielterminal wurden nicht getestet. Echte BlueZ-, NetworkManager- und
PipeWire-Hardware sowie mpv-Wiedergabe wurden ebenfalls nicht getestet.

---

## Sicherheit

Das Live-System vergibt `NOPASSWD`-sudo an `angel` – ausschließlich für die
Live-Sitzung. Der Installer kopiert diese Regel nicht: installierte Systeme
verwenden `%wheel ALL=(ALL:ALL) ALL` mit Passwort.

Die Passwortrichtlinie (`minlen = 12`, drei Zeichengruppen, maxrepeat 3,
Wörterbuch- und Benutzernamenprüfung) gilt über `pam_pwquality` bei `passwd`,
`login` und `chpasswd`; `angel-passwd` prüft dieselben Regeln vorab. Der
Installer verwendet sie für Benutzer und root.

## Lizenz

GPL-2.0-only, sofern in einzelnen Dateien nicht anders angegeben.
