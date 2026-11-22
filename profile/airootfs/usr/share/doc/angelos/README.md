# AngelOS! 1.0 (Auriel) – Kurzreferenz

## Erste Schritte

```bash
angel status              # Systemübersicht
angel doctor              # Diagnose
angel monitor             # Live-Monitoring
angellog -f               # Systemmeldungen live
```

## Boot

```bash
angel boot timeline       # Phasen mit Millisekunden
angel boot status         # Modus, Theme, Deckkraft
angel boot splash minimal # Splash-Theme für den nächsten Start
angel boot sound on|off
make splash SPLASH=<banner.png>   # eigenes Boot-Banner (im Quellbaum)
make assets                       # Banner + Emblem aus branding/boot-splash.png
```

Boot-Modi werden im systemd-boot-Menü gewählt (Einträge „Installer“,
„Normal“, „Verbose“, „Recovery“, „Debug“) oder über den Kernel-Parameter
`angelos.boot=<modus>`. Das Installer-ISO startet standardmäßig im Installer.

## Installation, Kanäle und Passwörter

Das Installer-ISO enthält **AngelOS! Kernel 1.0 (Fable)** als Paket
`linux-angel` und das vollständige Ziel-Repository. Darin liegen auch die
optionalen Installer-Pakete und ihre Abhängigkeiten. Die Installation auf
einer leeren Platte benötigt weder ein bestehendes Betriebssystem noch eine
Netzwerkverbindung. Die späteren Update-Kanäle sind
davon unabhängig und benötigen einen erreichbaren Repository-Host.

```bash
sudo angel install                # Installer für Festplattensysteme
sudo angelos-install --user angel --extras yazi,cava   # ohne Checkliste
angel channel list                # stable / preview / nightly
sudo angel channel set preview    # Kanal wechseln
angel update                      # pacman -Syu über den Kanal
angel-passwd                      # Passwort mit Richtlinienprüfung
```

Der Installer fragt nach Benutzername, root-Passwort und Benutzer-Passwort.
Danach folgt eine Checkliste für Zusatzpakete wie yazi, cava, firefox,
discord oder htop. `btop`, `fastfetch`, `eza` und `fzf` sind bereits in der
Basisinstallation.
Installierte Systeme nutzen `pam_pwquality`: mindestens 12 Zeichen, drei
Zeichengruppen, keine vier gleichen Zeichen hintereinander, kein Benutzername
und keine gängigen Passwörter. `angel-passwd` prüft dieselben Regeln.

## Oberfläche

```bash
angel theme list
angel theme set technical-hud
angel transparency 0.85
angel profile set monitoring
angelbg next
```

- `SUPER + Return` – Terminal
- `SUPER + D` – Monitor
- `SUPER + SHIFT + L` – AngelLog
- `SUPER + B` – Hintergrund wechseln
- `SUPER + ALT + F` – Firefox, `SUPER + ALT + D` – Discord/Vencord,
  `SUPER + ALT + T` – Telegram
- `SUPER + 1…0` / `SUPER + SHIFT + 1…0` – Workspace wechseln / Fenster verschieben
- `SUPER + F` – Vollbild, `SUPER + V` – schweben, `SUPER + Q` – schließen
- `SUPER + M` – Sitzung beenden

## Terminal-Apps

```bash
angel center              # fünf System-Apps an einem Ort
angel vd <URL>            # AngelVD: Video/Audio über libVLC
angelVD --audio <URL>     # Audio ohne Videofenster
angelVD --fullscreen <URL>  # Video im Vollbild
angelVD stop              # laufende Wiedergabe beenden
angel vencord             # Vencord für Discord einrichten
angel media               # AngelPlayer (VLC-Umbau, mpv)
angel bt                  # Bluetooth-Manager
angel net                 # WLAN-/LAN-Manager
angel audio               # Audio-Ausgabe/-Eingabe und Streams
angel settings            # Einstellungen
angel preset install      # fastfetch/btop-Preset reparieren
```

Die Apps nutzen dieselbe schwarz/weiße TUI. AngelVD lädt libVLC direkt und
unterstützt HTTP/HTTPS, lokale Dateien, Pause, Spulen, Lautstärke, Tempo,
Vollbild, Untertitel und Audio-/Videospuren. `--audio` und `--terminal` bleiben
ohne Videofenster; sichtbares Video läuft im grafischen Modus. Schreibende
Systemaktionen eskalieren nur bei Bedarf nach sudo. Globale Tastenkürzel: `SUPER+SHIFT+C`
Kontrollzentrum, `SUPER+ALT+M` Medien, `SUPER+ALT+B` Bluetooth,
`SUPER+ALT+N` Netzwerk, `SUPER+ALT+A` Audio, `SUPER+ALT+E` Einstellungen,
`SUPER+ALT+F` Firefox, `SUPER+ALT+D` Discord/Vencord, `SUPER+ALT+T` Telegram.

Firefox, Discord, Telegram Desktop und Thunderbird lassen sich im Installer
als Zusatzpakete wählen. Hyprland zeigt ihre Fenster transparent (aktiv 0.92,
inaktiv 0.88) und im Vollbild deckend. Vencord ist kein Arch-Paket: Nach dem
ersten Discord-Start richtet `angel vencord` die vorhandene Installation mit
dem offiziellen Vencord-Installer ein.

## Dateien

| Pfad | Inhalt |
| --- | --- |
| `/etc/angelos/terminal.conf` | Systemweite Terminal-/Theme-Standards |
| `/etc/angelos/boot.conf` | AngelBoot (Modus, Splash, Startsound) |
| `~/.config/angelos/settings.conf` | Benutzer-Overrides, u. a. `ANGELVD_*` |
| `/etc/zsh/zshrc` | AngelShell-Einstieg |
| `/usr/share/angelos/shell/` | Shell-Module |
| `~/.config/hypr/hyprland.lua` | Hyprland-Konfiguration (Lua) |
| `~/.config/kitty/kitty.conf` | AngelTerminal |
| `/usr/share/angelos/themes/` | Themes |
| `/usr/share/angelos/install/` | Paketlisten, Extra-Katalog und Vorlagen |
| `/usr/share/angelos/repo/` | Offline-Repository im Live-System (nicht im Zielsystem) |
| `/etc/angelos/channels/` | Update-Kanäle |
| `/etc/security/pwquality.conf` | Passwortrichtlinie |
| `/run/angelos/boot.timeline` | Boot-Zeitmessung |

## Schutz

`AngelShell` fragt vor potenziell zerstörerischen Befehlen (`rm -rf /`,
`mkfs`, `dd of=/dev/…`, `wipefs`, …) nach Bestätigung. Abschalten:
`angel config set GUARD off`. Im Recovery-Profil gilt zusätzlich der strikte
Modus für Systembefehle.
