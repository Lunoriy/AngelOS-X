# Signierte Pakete

> **Hinweis:** Das Offline-Installer-ISO liest sein mitgebrachtes Repository
> mit `SigLevel = Optional TrustAll`, weil es direkt aus den offiziellen
> Arch-Paketen erzeugt wird. Die hier beschriebene Signierung gilt für die
> eigenen Update-Kanäle.

AngelOS! signiert Pakete und die Repository-Datenbank mit einem eigenen
Ed25519-Schlüssel. Der private Schlüssel liegt **nie** im Repository:
`tools/sign-repo.sh init` legt ihn unter `build/gnupg/` an (gitignored).

```bash
make keys            # Schlüssel erzeugen und keys/angelos-repo.asc exportieren
make repo            # Kernel und Update-Pakete bauen/signieren
make keyring         # angelos-keyring-Paket bauen
tools/sign-repo.sh verify
```

Ablauf:

1. `tools/sign-repo.sh init` – Ed25519-Schlüssel ohne Passphrase (Buildserver).
2. `tools/sign-repo.sh export` – öffentlicher Schlüssel nach `keys/`.
3. `tools/sign-repo.sh sign` – `.sig` je Paket plus signierte `angelos.db`.
4. `keyring/` baut `angelos-keyring`; dessen Install-Skript importiert und
   lokal signiert den Schlüssel (`pacman-key --add/--lsign-key`).
5. `pacman.conf` nutzt `SigLevel = Required DatabaseOptional`; die
   Kanal-Datei kann auf `Required DatabaseRequired` verschärft werden.

Auf einem installierten System:

```bash
sudo pacman-key --add /usr/share/pacman/keyrings/angelos-repo.asc
sudo pacman-key --lsign-key <FINGERPRINT>
sudo pacman -Syu
```

Für einen produktiven Buildserver den Schlüssel mit Passphrase schützen und
`GNUPGHOME` außerhalb des Repositories setzen. `keys/angelos-repo.asc` ist der
einzige öffentliche Teil und wird mitgeliefert.
