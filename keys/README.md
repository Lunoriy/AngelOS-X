# Repository signing keys

`angelos-repo.asc` is the public Ed25519 key used to verify AngelOS! update
channels (`stable`, `preview`, `nightly`). It is committed so the keyring
package and the offline installer can trust the published repositories.

Fingerprint: `5258 EFEE BB65 1899 4D35 D1CB E8CE 93FB 87EB 4F43`

The private key is never committed. By default it lives in `build/gnupg/`
(gitignored), created by `tools/sign-repo.sh init`. Only the public half
belongs in this directory.

```bash
make keys                            # create the key if needed and export it
tools/sign-repo.sh backup            # create an encrypted backup of build/gnupg
tools/sign-repo.sh sign              # sign packages and angelos.db.tar.zst
tools/sign-repo.sh verify            # verify packages and the database
```

`tools/sign-repo.sh backup [file]` stores an AES-256 encrypted tarball of
`GNUPGHOME` (default: `build/backup/angelos-gnupg-<timestamp>.tar.gz.gpg`).
Keep that backup outside the repository and restore it to `build/gnupg/`
before signing a new release.

The public key is used by:

- `keyring/PKGBUILD` → `/usr/share/pacman/keyrings/angelos-repo.gpg`
- `build.sh` → `/usr/share/angelos/keys/angelos-repo.asc` on the live ISO
- `angelos-install` → imports and locally signs the key in the target keyring

Rotate the key only together with a new keyring package and update channel:
export the new public key here, sign and publish the repository, then commit
`keys/angelos-repo.asc`. See [docs/update-channels.md](../docs/update-channels.md).
