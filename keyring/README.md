# Signed packages

The offline installer ISO reads its bundled repository with
`SigLevel = Optional TrustAll`. That repository contains packages built from
official Arch packages plus `linux-angel`, and is regenerated for each ISO.
Signing applies to the project's own update channels.

AngelOS! signs packages and the repository database with its own Ed25519 key.
The private key is never committed. By default `GNUPGHOME` is
`build/gnupg/` (gitignored).

```bash
make keys            # tools/sign-repo.sh init + export
make repo            # build linux-angel, add it to profile/repo, sign
make keyring         # build the angelos-keyring package
tools/sign-repo.sh verify
```

## Workflow

1. `tools/sign-repo.sh init` creates an Ed25519 key without a passphrase in
   `GNUPGHOME`.
2. `tools/sign-repo.sh export` writes the public key to
   `keys/angelos-repo.asc`. Only the public key ever belongs in the repository;
   `keys/` is created by `make keys` and is not committed with a key.
3. `tools/sign-repo.sh sign` exports the key, writes a detached `.sig` for
   every `*.pkg.tar.zst` in `profile/repo` (or `ANGELOS_REPO`) and signs
   `angelos.db.tar.zst` with `repo-add --sign`.
4. `keyring/PKGBUILD` builds `angelos-keyring`. Its install script adds the key
   to the pacman keyring and locally signs it.
5. `angelos-install` copies `/usr/share/angelos/keys/angelos-repo.asc` into the
   target and runs `pacman-key --add` and `pacman-key --lsign-key` when the file
   exists.

On an installed system:

```bash
sudo pacman-key --add /usr/share/pacman/keyrings/angelos-repo.asc
sudo pacman-key --lsign-key <FINGERPRINT>
sudo pacman -Syu
```

For a production release key, use a passphrase and set `ANGELOS_GNUPGHOME`
(and `GNUPGHOME`) outside the repository. `keys/angelos-repo.asc` is
distributed with the system through `keyring/`.

`make keys` writes `keys/angelos-repo.asc`; `angelos-install` and `build.sh`
pick it up on the next build. The update channels use the
`Required DatabaseOptional` signature level, configured per channel in
`/etc/angelos/channels/*.conf`; see
[architecture.md](../docs/architecture.md#update-channels-and-repository-signing).
