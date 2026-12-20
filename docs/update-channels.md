# Update channels and repository signing

AngelOS! installs only its own `[angelos]` repository. The live ISO ships an
offline repository for installation; updates come from one of three channels:
`stable`, `preview` or `nightly`.

## Channel definitions

Each channel is a small shell file in
`packages/angelos-suite/rootfs/etc/angelos/channels/`. The `angelos-suite`
package installs it to `/etc/angelos/channels/` (declared in `backup=`):

```bash
CHANNEL_NAME="stable"
CHANNEL_DESCRIPTION="Stable releases, fully tested"
CHANNEL_SERVER="https://github.com/Lunoriy/AngelOS-X/releases/download/stable"
CHANNEL_SIGLEVEL="Required DatabaseRequired"
```

The standard `CHANNEL_SERVER` points at the GitHub Releases tag of the channel:
`https://github.com/Lunoriy/AngelOS-X/releases/download/<channel>`.
Assets are published flat in that release, so pacman reads `angelos.db`,
`angelos.files`, the signed packages and their `.sig` files directly from the
release.

`CHANNEL_SIGLEVEL` is `Required DatabaseRequired`: both the package database and
every package must carry a valid signature from the AngelOS! repository key.

## Switching channels

```bash
angel channel list
angel channel show
sudo angel channel set stable
sudo angel channel set preview
sudo angel channel set nightly
```

`sudo angel channel set <name>` validates the channel file, then writes
`/etc/angelos/channel` and regenerates `/etc/pacman.d/angelos-repo.conf`
(`SigLevel = Required DatabaseRequired` plus the channel `Server`). Placeholder
URLs (`angelos.invalid`, `example.com`, `placeholder`, angle brackets or an
empty server) and channels without the required signature level are rejected.

`angel update check` validates both the active channel file and
`/etc/pacman.d/angelos-repo.conf`, downloads `angelos.db` plus its signature,
verifies the signature against the pacman keyring and lists available updates.
`angel update apply` runs the same preflight check, then starts `pacman -Syu`
interactively (never with an automatic `--noconfirm`). Both refuse to start if
the configuration contains a placeholder, an insecure signature level, a
missing database signature or a signature that does not verify.
`angelos-update-check.timer` runs `angel update check` daily on installed
systems (`systemctl enable angelos-update-check.timer`). The service has
`StateDirectory=angelos`; every `angel update check` writes its result to
`/var/lib/angelos/update-state.json` (override with `ANGELOS_UPDATE_STATE`).
The bar reads this file for its update indicator. The control center can
start `angel update apply` in the background through `pkexec` (the desktop
asks for administrator rights; no password is stored or passed in clear text,
and `--noconfirm` is never added). Progress and the result are written to
`~/.local/state/angelos/updates.log` (`XDG_STATE_HOME` is respected), and the
panel shows a restart hint after a kernel update.

## Signing and the keyring

The repository is signed with the project's Ed25519 key. The public key is
committed as `keys/angelos-repo.asc`; the private key stays in the gitignored
`build/gnupg/` directory and must be backed up separately.

```bash
make keys                           # create the key if needed, export the public key
tools/sign-repo.sh sign             # sign packages and angelos.db.tar.zst
tools/sign-repo.sh verify           # verify packages and the database
tools/sign-repo.sh backup [file]    # AES-256 encrypted backup of GNUPGHOME
make keyring                        # build the angelos-keyring package
```

`keys/angelos-repo.asc` is installed by `angelos-keyring` to
`/usr/share/pacman/keyrings/angelos-repo.asc`; its install script adds the key
to the pacman keyring and locally signs it. `build.sh` also copies it to
`/usr/share/angelos/keys/angelos-repo.asc` on the live ISO (the `angelos-suite`
package does not carry this key), and `angelos-install` copies it into the
target, runs `pacman-key --add` and `pacman-key --lsign-key` so the new system
trusts the update channels from the first boot.

## Publishing a channel

Build and sign the repository first (`make repo`), then publish it to the
channel's GitHub release:

```bash
tools/publish-channel.sh stable
tools/publish-channel.sh preview --dry-run
tools/publish-channel.sh nightly --tag nightly
```

`tools/publish-channel.sh` validates the channel configuration, requires signed
packages and a signed `angelos.db.tar.zst`, prepares flat release assets in
`build/publish/<tag>/` (including `angelos.db` and `angelos.files` copies for
pacman) and uploads them with the GitHub CLI (`gh release create` / `gh release
upload`). It never pushes unsigned artifacts: run `tools/sign-repo.sh sign`
first.

## Local verification and recovery

On an installed system:

```bash
sudo pacman-key --add /usr/share/pacman/keyrings/angelos-repo.asc
sudo pacman-key --lsign-key 5258EFEEBB6518994D35D1CBE8CE93FB87EB4F43
sudo pacman -Syu
```

If the keyring was rotated, rebuild and install `angelos-keyring`, then
re-sign and re-publish the channel release. Only update `keys/angelos-repo.asc`
together with the keyring package and published repository; never commit the
private key or its backup.

For a production release key, keep `GNUPGHOME` outside the repository via
`ANGELOS_GNUPGHOME`, use a passphrase, and store the backup from
`tools/sign-repo.sh backup` offline.
