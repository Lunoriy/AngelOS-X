# Signed packages

> **Note:** The offline installer ISO reads its bundled repository with
> `SigLevel = Optional TrustAll`, because it is generated directly from the
> official Arch packages. The signing described here applies to the project's
> own update channels.

AngelOS! signs packages and the repository database with its own Ed25519 key.
The private key is **never** stored in the repository:
`tools/sign-repo.sh init` creates it under `build/gnupg/` (gitignored).

```bash
make keys            # create key and export keys/angelos-repo.asc
make repo            # build/sign kernel and update packages
make keyring         # build the angelos-keyring package
tools/sign-repo.sh verify
```

Workflow:

1. `tools/sign-repo.sh init` — Ed25519 key without a passphrase (build server).
2. `tools/sign-repo.sh export` — public key to `keys/`.
3. `tools/sign-repo.sh sign` — `.sig` for each package plus a signed `angelos.db`.
4. `keyring/` builds `angelos-keyring`; its install script imports and locally
   signs the key (`pacman-key --add/--lsign-key`).
5. `pacman.conf` uses `SigLevel = Required DatabaseOptional`; the channel file
   can be tightened to `Required DatabaseRequired`.

On an installed system:

```bash
sudo pacman-key --add /usr/share/pacman/keyrings/angelos-repo.asc
sudo pacman-key --lsign-key <FINGERPRINT>
sudo pacman -Syu
```

For a production build server, protect the key with a passphrase and set
`GNUPGHOME` outside the repository. `keys/angelos-repo.asc` is the only public
part and is included with the system.
