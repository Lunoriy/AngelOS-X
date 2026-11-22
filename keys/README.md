# Repository-Schlüssel

Hier liegt ausschließlich der **öffentliche** Signaturschlüssel:

```
keys/angelos-repo.asc     Ed25519, Armor, von `tools/sign-repo.sh export`
```

Erzeugen und exportieren:

```bash
make keys
```

Der private Schlüssel liegt unter `build/gnupg/` (gitignored) und darf niemals
committet werden. Für einen produktiven Buildserver den Schlüssel mit
Passphrase schützen und `GNUPGHOME` außerhalb des Repositories setzen.

Der Schlüssel wird über `keyring/` als `angelos-keyring`-Paket verteilt und
vom Installer in die pacman-Keyrings des Zielsystems importiert. Details:
`keyring/README.md`.
