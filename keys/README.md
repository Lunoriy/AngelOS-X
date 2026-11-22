# Repository key

This directory contains only the **public** signing key:

```
keys/angelos-repo.asc     Ed25519, armored, from `tools/sign-repo.sh export`
```

Create and export it:

```bash
make keys
```

The private key is stored under `build/gnupg/` (gitignored) and must never be
committed. For a production build server, protect the key with a passphrase and
set `GNUPGHOME` outside the repository.

The key is distributed through `keyring/` as the `angelos-keyring` package and
imported by the installer into the target system's pacman keyrings. Details:
`keyring/README.md`.
