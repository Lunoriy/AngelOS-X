# AngelOS! – Projektkonzept

Stand: 22.11.2026 · Release 1.0 „Auriel“ · AngelOS! Kernel 1.0 (Fable)

## 1. Identität und Vision

AngelOS! ist ein eigenständiges, Linux-basiertes Betriebssystem mit eigener
Identität und einer konsequent terminalorientierten Oberfläche. Es wirkt nicht
wie eine klassische Distribution mit GNOME oder KDE, sondern wie eine moderne,
elegante Umgebung, die vollständig auf das Arbeiten im Terminal ausgelegt ist.
Eigene Komponenten, eigenes Design, eigene Systemwerkzeuge und AngelOS! Kernel
1.0 (Fable) als solide Basis bilden die Grundlage.

Bestätigt: eigene OS-Identität (Versionsnamen, Codenamen, Logos, Release-Kanäle),
AngelOS! Kernel 1.0 (Fable), AngelBoot, AngelShell, AngelTerminal UI, AngelLog,
Terminal-only-Konzept, Zsh, transparente Terminals, JPEG-/MP4-Hintergründe,
Hyprland-basierte Fensterverwaltung.

## 2. Technische Festlegungen

| Bereich | Festlegung | Begründung |
| --- | --- | --- |
| Basis | Arch Linux (rolling) | aktuellste Kernel-, Hyprland- und Mesa-Pakete |
| Kernel | `linux-angel` 1.0 (Fable) | aus der offiziellen Arch-Kernelkonfiguration gebaut; liegt vollständig im Offline-Repository |
| Kernel-Identität | `ANGELOS_KERNEL="fable"`, `ANGELOS_KERNEL_LOCALVERSION="-fable1"` | eigener Paketname, `/dev/angelos` und sichtbare Fable-Identität |
| Compositor | Hyprland 0.57 mit Lua-Konfiguration | moderne Wayland-Verwaltung, Transparenz, Blur, Tastaturbetrieb |
| Terminal | kitty | GPU-beschleunigt, echte Alphatransparenz, Remote-Steuerung |
| Shell | Zsh | bestätigt; Autosuggestions, Syntaxfarben, erweiterbare Widgets |
| Hintergründe | hyprpaper (JPEG), mpvpaper (MP4) | statisch und animiert, pro Monitor |
| Boot-Overlay | eigener DRM-Overlay-Daemon (C) | Logo über echten Kernelmeldungen, kein verdeckender Splash |
| Logging | journald + AngelLog | einheitliche Quelle, Filter und Live-Modus |
| Bootloader | systemd-boot (UEFI) | fünf Boot-Modi als Einträge inkl. Installer, schlank |

Die in der Konzeptphase genannten Kandidaten (Sway, WezTerm, foot, Plymouth)
wurden damit aufgelöst: Hyprland, kitty und ein eigener Overlay-Daemon statt
Plymouth. Sway/foot bleiben als spätere Alternativen denkbar.

### Offline-Installer

Das Installer-ISO ist selbsttragend: `make kernel` baut **AngelOS! Kernel 1.0
(Fable)** aus der Arch-Konfiguration; `make iso-repo` lädt den Kernel, die
Zielpakete, alle Abhängigkeiten und die optionalen Installer-Pakete nach
`profile/repo`. `build.sh` kopiert dieses Repository
nach `/usr/share/angelos/repo` im Live-System und erzeugt dort die
pacman-Datenbank. Der Installer verwendet ausschließlich
`file:///usr/share/angelos/repo`; `pacman -Sy` und `pacstrap` benötigen weder
`core`/`extra` noch ein bestehendes System auf der Zielplatte. Der AngelOS!
Kernel wird mitinstalliert, das Offline-Repository selbst aber nicht dauerhaft ins
Zielsystem übernommen. Erst spätere Updates über die eigenen Kanäle brauchen
wieder eine Netzwerkverbindung.

Der Kernel bleibt bewusst als eigenes Paket `linux-angel` getrennt: Er stellt
`linux` bereit, steht mit dem Arch-Paket `linux` in Konflikt und kann über den
normalen Paketbaum aktualisiert werden, ohne die AngelOS!-Anpassungen zu
verlieren.

### Kernel-Anpassungen (Fable)

- **Identität:** `CONFIG_LOCALVERSION="-fable1"`, Hostname `angelos`,
  Boot-Ankündigung `AngelOS! Kernel 1.0 (Fable)` und Identitätsmodul
  `angelos_ident` mit `/dev/angelos` und `/sys/kernel/angelos/identity`.
- **Systemgrundlagen:** cgroups, Namespaces, seccomp, Audit, epoll, eventfd,
  timerfd, inotify/fanotify, io_uring und Unix-/IPv4-/IPv6-Sockets für systemd,
  Wayland und die Terminal-Sitzung.
- **Latenz:** dynamisches Preemption, 1000 Hz, High-Resolution-Timer, PSI,
  `sched_ext`, CPUFreq mit `schedutil` und Menü-Idle-Governor.
- **Speicher:** ZRAM mit ZSTD, ZSWAP, ZPOOL/ZBUD sowie LZ4/XZ/ZSTD-Kompression.
- **Datenträger:** NVMe/AHCI/SCSI, Device-Mapper, LUKS2 (DM-Crypt), Integrity,
  Snapshots und BFQ/Kyber-I/O-Scheduler.
- **Dateisysteme:** ext4, btrfs, f2fs, XFS, FAT/VFAT, exFAT, NTFS3, ISO9660,
  SquashFS, EROFS, overlayfs und FUSE für Offline-Installation und ISO-Betrieb.
- **Grafik:** DRM/KMS, FBDEV-Emulation, SimplEDRM sowie AMD, Intel, Nouveau,
  Virtio-GPU, Bochs, QXL, VMware und VirtualBox für echte Hardware und QEMU.
- **Audio/Netzwerk:** ALSA, USB-Audio, HDA, SoundWire, Virtio-Sound, BBR/FQ,
  WLAN-, Bluetooth- und USB-Netzwerktreiber.
- **Sicherheit/Diagnose:** AppArmor, Yama, Landlock, Lockdown, hardened usercopy,
  Stack-Protector, KASLR, strikte Kernel-/Modul-Rechte, Magic SysRq, PStore,
  Ftrace und DebugFS.
- **Virtualisierung:** KVM-Gast, Virtio-Block/Netz/Konsole/FS, 9p und QEMU-FW-CFG
  für den reproduzierbaren ISO-Test.

## 3. AngelBoot

Der Systemstart ist sichtbarer Teil der Identität. Es gibt keinen
Ladebildschirm, der den Bootvorgang verdeckt.

- Echte Kernel-Ausgaben bleiben sichtbar (`loglevel=6`).
- Das Logo liegt mit Alpha-Transparenz als DRM-Overlay-Ebene über der Konsole.
- Live-Hardwaredaten: CPU, RAM, Temperaturen, erkannte Geräte (über `/sys`).
- Boot-Phasen: Firmware, Kernel, Hardware-Erkennung, Dateisystem, Dienste.
- Zeitmessung je Phase in Millisekunden, Gesamtdauer bei `SYSTEM READY`.
- Fehlerbildschirm: fehlgeschlagene Dienste und Diagnose in der Rettungsshell.
- Optionaler Startsound, abschaltbar.
- Boot-Modi: Installer (Standard), Normal, Verbose, Recovery, Debug.
- Splash-Themes: Minimal, Dark Angel, Technical HUD.

## 4. AngelShell

Zsh als Standard-Shell, darauf eine eigene Umgebung:

- Preset-Prompt mit Emblem, Benutzer, Host, Verzeichnis, Git-Status,
  Projekt-Icons, Befehlsdauer und Fehlerblock
- fastfetch mit dem AngelOS-Logo beim ersten Login (abschaltbar)
- Nerd-Font-Icons mit ASCII-Fallback (ANGELOS_ICONS=0)
- Vorschläge während der Eingabe, Übernahme mit Tab
- Syntax-Highlighting für Befehle, Argumente, Pfade und Fehler
- Eigene Befehle: `angel status`, `angel monitor`, `angel boot`, `angel config`
- Dashboard: Live-CPU, RAM, GPU, Netzwerk, Prozesse (`angel monitor` → btop)
- Durchsuchbare History mit Zeitstempeln (fzf, `angel history`)
- Globale Tastenkürzel für Fenster, Terminals, Workspaces
- Terminal-Multiplexer: kitty-Tabs und -Fenster, Hyprland-Workspaces
- Shell-Themes passend zum Branding
- Benachrichtigungen für Updates, Fehler und Systemwarnungen
- Befehlsschutz mit Rückfrage vor destruktiven Aktionen
- Shell-Profile: development, admin, monitoring, recovery

## 5. AngelTerminal UI

Vollständige grafische Umgebung, ausschließlich für Terminals:

- Zsh als Shell, kitty als Terminal, Hyprland als Fensterverwaltung
- transparente Terminalfenster mit einstellbarer Deckkraft
- JPEG-Hintergründe über hyprpaper, MP4-Videos über mpvpaper
- keine Desktop-Icons, kein Panel, keine klassische Desktop-Shell
- Tastatur im Mittelpunkt, Fensteranordnung über Workspaces
- Terminalfenster sind die zentrale Benutzeroberfläche

## 6. Preset und Terminal-Apps

Das mitgelieferte Preset ist der verbindliche Standard-Look: schwarz/weiß,
transparent, nur helle Graustufen, keine Hintergrundfarben. Es besteht aus
fastfetch (Text- und Bild-Logo), dem btop-Theme `angelos` und dem Zsh-Prompt.
Die Quelldateien liegen unter `/usr/share/angelos/preset`, die Benutzerkopien
unter `/etc/skel/.config`; `angel preset install` repariert sie.

Fünf System-Apps nutzen dieselbe curses-Basis (`/usr/share/angelos/tui/ui.py`):
Box-Zeichen, Graustufen 245–255, `use_default_colors()` für Transparenz,
Nerd-Font-Icons mit Text-Fallback. Schreibende Aktionen werden nur bei
Berechtigungsfehlern über sudo ausgeführt; das Passwort läuft über stdin.
AngelVD nutzt dieselbe Basis für die Mediensteuerung.

| App | Technik | Umfang |
| --- | --- | --- |
| **AngelPlayer** | mpv + JSON-IPC | Bibliothek, Playlist, Pause, Spulen, Lautstärke, Repeat/Zufall; Video im mpv-Fenster |
| **Bluetooth** | bluetoothctl + PTY-Agent | Power, Suche, Pairing (Passkey/PIN), Verbinden, Vertrauen, Entfernen, Akku |
| **Netzwerk** | nmcli | WLAN-Suche/-Verbindung, LAN, gespeicherte Verbindungen, IP/Gateway/DNS |
| **Audio** | wpctl | Sinks, Sources, Streams, Standardgerät, Lautstärke, Stumm |
| **Einstellungen** | angel-CLI + systemd | Theme, Transparenz, Hintergrund, Kanal, Hostname, Zeitzone, Passwort, Preset |

Gestartet wird über `angel center` oder direkt (`angel media`, `angel bt`,
`angel net`, `angel audio`, `angel settings`); Hyprland bindet
`SUPER+SHIFT+C` und `SUPER+ALT+M/B/N/A/E`.

Zusätzlich bietet der Installer optionale Desktop-Apps an: Firefox, Discord,
Telegram Desktop und Thunderbird. Hyprland zeigt ihre Fenster transparent
(aktiv 0.92, inaktiv 0.88) und im Vollbild deckend; die Regeln liegen in
`conf/rules.lua`, die Start-Shortcuts sind `SUPER+ALT+F/D/T`. Vencord ist kein
offizielles Arch-Paket: Wer es auswählt, bekommt Discord automatisch dazu und
richtet den Patch nach dem ersten Discord-Start mit `angel vencord` über den
offiziellen Upstream-Installer ein.

## 7. AngelVD – Video & Audio über libVLC

AngelVD ist die Medienkomponente für direkte URLs und lokale Dateien. Sie
ruft VLC nicht als externes Programm auf, sondern bindet die libVLC-C-API über
`ctypes` ein. Damit bleiben Wiedergabe, Tastatursteuerung und Darstellung in
AngelOS!. Voraussetzung sind die offiziellen Pakete `libvlc`,
`vlc-plugins-base`, `vlc-plugins-extra`, `vlc-plugins-video-output` und
`vlc-plugin-pulse`; `python-vlc` aus dem AUR wird nicht benötigt.

```bash
angelVD https://example.com/video.mp4
angelVD https://example.com/music.mp3
angelVD ~/Videos/movie.mp4
angelVD --audio https://example.com/music.mp3
angelVD --fullscreen https://example.com/video.mp4
angelVD stop
```

Die TUI steuert Pause/Fortsetzen, Spulen, Lautstärke, Stumm, Geschwindigkeit,
Vollbild, Untertiteldateien und die Auswahl von Audio-, Video- und
Untertitelspuren. Der grafische Modus öffnet ein libVLC-Videofenster; der
Audio-/Terminal-Modus bleibt ohne Videofenster und gibt Audio wieder –
sichtbares Video benötigt den grafischen Modus. HTTP/HTTPS und weitere
VLC-kompatible Protokolle werden von den Plugins bereitgestellt. Externe
Untertitel können mit `--subtitle DATEI` geladen werden. Wiedergabefehler
gehen über `logger -t angelvd` an AngelLog; Startlautstärke, Tempo und Modus
kommen aus `ANGELVD_VOLUME`, `ANGELVD_SPEED` und `ANGELVD_MODE` in AngelConfig.

## 8. AngelLog

Ein zentraler Ort für Systemmeldungen:

- Live-Logging (`angellog -f`)
- Zeitstempel mit Millisekunden
- Farben nach Priorität
- Prioritäten (emerg bis debug)
- Filter nach Unit, Quelle, Zeitraum, Text und Boot
- sowohl beim Boot als auch im laufenden Betrieb nutzbar

## 9. Projektstatus

| Bereich | Status |
| --- | --- |
| AngelOS!-Identität | Bestätigt und umgesetzt |
| AngelOS! Kernel 1.0 (Fable) | `linux-angel` im Offline-Repository; Installation ohne Netzwerk |
| AngelBoot | Bestätigt, Overlay, Phasen, Modi und Themes umgesetzt |
| AngelShell | Bestätigt, Module und Befehle umgesetzt |
| AngelTerminal UI | Bestätigt, Hyprland/kitty/Hintergründe umgesetzt |
| AngelLog | Bestätigt, Filter und Live-Modus umgesetzt |
| Terminal-only-Konzept | Bestätigt |
| Zsh | Bestätigt |
| Transparente Terminals | Bestätigt |
| JPEG-/MP4-Hintergründe | Bestätigt (MP4 benötigt mpvpaper) |
| Hyprland-Fensterverwaltung | Bestätigt (0.57, Lua) |
| Installer | Umgesetzt: UEFI, GPT, ext4/btrfs, LUKS2, systemd-boot |
| Kernel-Patch/-Modul | Fester Bestandteil von `linux-angel`; Boot-Ankündigung und `angelos_ident` |
| Signierte Update-Kanäle | Umgesetzt: Ed25519, `.sig`, signierte DB, Keyring |
| Update-Kanäle | Umgesetzt: `stable`, `preview`, `nightly` |
| MP4 + Startsound | Umgesetzt und mitgeliefert |
| Passwortrichtlinie | Umgesetzt: pam_pwquality + `angel-passwd` |
| Preset | Umgesetzt: fastfetch, btop, Prompt, Icons, Theme `preset` |
| Terminal-Apps | Umgesetzt: Medien, Bluetooth, Netzwerk, Audio, Einstellungen |
| AngelVD | Umgesetzt: libVLC über ctypes, URL/Datei, Steuerung, Untertitel, Spuren |
| Desktop-Apps | Optional: Firefox, Discord, Telegram, Thunderbird; transparente Hyprland-Fenster |
| Vencord | Helfer und offizieller Upstream-Installer; Patch nach dem ersten Discord-Start |
| TUI-Prüfung | Parser-Selbsttests + PTY-Smoke-Tests bestanden |

Verbleibend ist die Verifikation auf echter Hardware: Overlay auf DRM, ein
kompletter Installationslauf auf einer leeren Platte, Hyprland/mpvpaper,
transparente GUI-Fenster, der Vencord-Patch, der Offline-Repository-Build
(`make iso-repo`), optional ein signierter Update-Repository-Build mit
`repo-add` sowie echte BlueZ-, NetworkManager- und PipeWire-Geräte. Diese
Schritte benötigen Arch Linux, Root und ein Zielgerät und sind in der
Build-Umgebung nicht ausführbar.

## 10. Umsetzung 1.0

- **Installer:** `angelos-install` partitioniert GPT (1 GiB ESP, Rest Root),
  optional LUKS2, installiert per pacstrap aus dem lokalen Offline-Repository,
  richtet systemd-boot, NetworkManager, Benutzer und Passwörter ein.
  Interaktiv fragt er
  Benutzername, root- und Benutzer-Passwort sowie eine Checkbox-Liste für
  Zusatzpakete (`angelos-extra-packages`, Katalog
  `install/extra-packages.tsv`) ab. `--extras`, `--no-extras` und `--user`
  automatisieren den Ablauf; `--dry-run` zeigt alle Schritte.
- **Kernel:** `make kernel` baut `linux-angel` aus der offiziellen
  Arch-Kernelkonfiguration und dem Fragment `kernel/angelos.fragment`. Das
  Paket stellt `linux` bereit, ersetzt das Arch-Paket und enthält den
  Boot-Ankündigungspatch sowie das Identitätsmodul `angelos_ident`. Das
  Installer-ISO nimmt diesen Kernel und seine Initramfs mit.
- **Pakete:** Das Installer-ISO liest sein lokales Repository mit
  `SigLevel = Optional TrustAll`; die übrigen Pakete stammen aus den
  offiziellen Arch-Repositories, der Kernel aus `linux-angel`. Für die eigenen Update-Kanäle erzeugt
  `tools/sign-repo.sh` einen Ed25519-Schlüssel, signiert Pakete und
  `angelos.db`; `keyring/` baut das zugehörige Keyring-Paket.
- **Kanäle:** `/etc/angelos/channels/{stable,preview,nightly}.conf`;
  `angel channel set` schreibt `/etc/pacman.d/angelos-repo.conf`.
- **Medien:** 12-s-MP4-Loop (H.264, 1280 × 720) und 3,4-s-Startsound (Vorbis).
- **Passwörter:** `pam_pwquality` mit 12 Zeichen, drei Zeichengruppen,
  maxrepeat 3, Wörterbuch- und Benutzernamenprüfung; identisch in
  `angel-passwd` und im Installer.
- **Preset/Apps:** fastfetch, btop-Theme und Prompt sind Standard; fünf
  curses-Apps teilen Palette, Rahmen und sudo-Eskalation. `make check` prüft
  Syntax, Parser-Selbsttests und die Preset-Integration.
- **AngelVD:** eigene libVLC-Anbindung über `ctypes` (kein AUR-Paket), TUI für
  URL- und Dateiwiedergabe, Pause, Spulen, Lautstärke, Tempo, Vollbild,
  Untertitel und Spuren; `angelVD stop` beendet die laufende Instanz sauber.
- **Desktop-Apps:** Firefox, Discord, Telegram und Thunderbird als optionale
  Installer-Pakete; transparente Hyprland-Fenster mit deckendem Vollbild und
  Shortcuts. Vencord wird als offizieller Upstream-Installer über
  `angel vencord` nach dem ersten Discord-Start eingerichtet.
