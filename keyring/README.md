# Repository signing and keyring

AngelOS! installs only its own `[angelos]` repository. The offline installer
ISO reads its bundled repository with `SigLevel = Optional TrustAll`; that
repository contains packages built from official Arch packages plus
`linux-angel`, and is regenerated for each ISO. Update channels use the
`Required DatabaseRequired` signature level for the package database and every
package.

The public update signing key is committed as
[`../keys/angelos-repo.asc`](../keys/angelos-repo.asc)
(fingerprint `5258 EFEE BB65 1899 4D35 D1CB E8CE 93FB 87EB 4F43`). The private
key is never committed; by default it lives in `build/gnupg/` (gitignored).

```bash
make keys                           # create the key if needed and export it
make repo                           # build linux-angel, add it to profile/repo, sign
make keyring                        # build the angelos-keyring package
tools/sign-repo.sh verify           # verify packages and angelos.db.tar.zst
tools/sign-repo.sh backup [file]    # encrypted backup of build/gnupg
```

## Workflow

1. `tools/sign-repo.sh init` creates an Ed25519 key without a passphrase in
   `GNUPGHOME` (`build/gnupg/` by default, gitignored).
2. `tools/sign-repo.sh export` writes the public key to
   `keys/angelos-repo.asc`. Only the public key belongs in the repository;
   commit it when the key is rotated.
3. `tools/sign-repo.sh sign` exports the key, writes a detached `.sig` for
   every `*.pkg.tar.zst` in `profile/repo` (or `ANGELOS_REPO`) and signs
   `angelos.db.tar.zst` with `repo-add --sign`.
4. `make keyring` copies `keys/angelos-repo.asc` to
   `keyring/angelos-repo.gpg`, and `keyring/PKGBUILD` builds
   `angelos-keyring` from that file. The `.gpg` name is required because
   makepkg treats `*.asc` sources as detached signatures. The package installs
   `/usr/share/pacman/keyrings/angelos-repo.gpg`; its install script adds the
   key to the pacman keyring and locally signs it.
5. `angelos-install` copies `/usr/share/angelos/keys/angelos-repo.asc` into
   the target as `/usr/share/pacman/keyrings/angelos-repo.gpg` and runs
   `pacman-key --add` and `pacman-key --lsign-key` when the file exists.
   `build.sh` puts the key on the live ISO.
6. `tools/sign-repo.sh backup [file]` stores an AES-256 encrypted tarball of
   `GNUPGHOME` (default `build/backup/angelos-gnupg-<timestamp>.tar.gz.gpg`).
   Keep it offline and restore it to `build/gnupg/` before signing again.

On an installed system:

```bash
sudo pacman-key --add /usr/share/pacman/keyrings/angelos-repo.gpg
sudo pacman-key --lsign-key 5258EFEEBB6518994D35D1CBE8CE93FB87EB4F43
sudo pacman -Syu
```

For a production release key, use a passphrase and set `ANGELOS_GNUPGHOME`
(and `GNUPGHOME`) outside the repository. The update channels use the
`Required DatabaseRequired` signature level in
`/etc/angelos/channels/*.conf`; see
[update-channels.md](../docs/update-channels.md) for channel configuration and
publishing with `tools/publish-channel.sh`.
