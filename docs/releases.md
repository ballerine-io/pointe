# How releases are made

A maintainer cuts each release with `tools/release`. A release is a version commit on `main`, an annotated tag, and a
GitHub Release. What changed is in [CHANGELOG.md](../CHANGELOG.md) and on the
[GitHub Releases page](https://github.com/ballerine-io/pointe/releases).

## What each release carries

- **The source tarball**, `pointe-X.Y.Z.tar.gz`, built from the tag, and its SHA-256 in `pointe-X.Y.Z.tar.gz.sha256`.
  It leaves out what no installed copy runs or reads (`.gitattributes`): `bench/`, `evals/`, `site/`, the tests and
  CI, the design records, and the release tool, its secrets script and the recording tools.
- **The Mac app** in a disk image, `Pointe-X.Y.Z.dmg`, and the same image as `Pointe.dmg`, each with its `.sha256`. The
  app and the disk image are signed with a Developer ID and notarized by Apple.
- **The iPhone app** goes through TestFlight, then the App Store.

## How an install is checked

- `install.sh` pins one version and the SHA-256 of its tarball. It checks the download against that SHA-256 before
  anything runs, and installs nothing that does not match.
- `pointe update` installs the newest release and checks it against the `.sha256` that release publishes.

To check a download yourself:

```
shasum -a 256 -c pointe-X.Y.Z.tar.gz.sha256
spctl -a -vvv -t install Pointe-X.Y.Z.dmg   # "accepted, source=Notarized Developer ID"
```
