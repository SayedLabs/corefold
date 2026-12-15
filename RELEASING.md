# Releasing Rakiza Core

Rakiza Core's code is private. It lives in this repository. The downloads, the website and the
problem reports live in the public repository named in `update-repo.txt` (`SayedLabs/rakiza-core`),
because every copy of Rakiza Core, and of the app under its earlier names, looks for its updates there.
Never make that repository private, rename it or delete it: every copy would stop updating, without
saying so.

## Publishing a new version
1. Write what's new in `assets/release-notes/<version>.md` and `<version>.ar.md`, bump
   `corefold/__init__.py`, run `python scripts/build_site.py` (the website's What's new), and merge into `main`.
2. Here, open **Actions → Build Rakiza Core → Run workflow**, type the version (`2.3.0`) and click
   **Run workflow**. It runs every release check, then builds and tests the installer: about 40 minutes.
3. On the owner's PC, in this repository's folder (with `gh` signed in), sign it:
   `powershell -ExecutionPolicy Bypass -File scripts\release-key.ps1 -Sign 2.3.0`.
   It downloads the draft, checks every file against `SHA256SUMS.txt`, signs that list with the release
   key and adds `SHA256SUMS.txt.sig` to the draft (see *The release key* below).
4. In the public repository, open **Releases**. The new version is there as a **Draft**, with the
   installer, the portable zip, `SHA256SUMS.txt`, `SHA256SUMS.txt.sig`, the copy for old versions,
   FFmpeg's source code and What's new in English and Arabic. Check it, then click
   **Edit → Publish release**. From that moment every copy can update to it.
5. Then run **Actions → Automatic update** here: a real older copy updates itself to it.

Published without `SHA256SUMS.txt.sig`, nothing breaks: copies from 2.5.0 on just don't offer it (and their
update task refuses it) until the signature is added; sign it then. Copies up to 2.4.0 don't look for it.

Leave a draft unpublished, or delete it, and nothing happens: no copy sees drafts.

Run the workflow without a version for a test build: the files are on the run's page, under
*Artifacts*, and nothing is published.

## The release key
Every copy from 2.5.0 on installs an update only when its `SHA256SUMS.txt` is signed with one of Rakiza
Labs' two keys (their public halves are written in `installer/silent-update.ps1` and
`corefold/updater.py`). The private halves are never on GitHub, not even as an Actions secret: someone who
got into the GitHub account could then put a release up, but not sign it, so no copy would install it.
- **main**: on the owner's PC only, in `%LOCALAPPDATA%\Rakiza Labs\release-key`, locked to that Windows
  account. `scripts\release-key.ps1 -Sign <version>` uses it.
- **spare**: a file locked with a password, kept off that PC (a USB stick, a password manager), the password
  in the password manager. It's for when the main key is lost (a new PC, Windows reinstalled):
  `scripts\release-key.ps1 -Sign <version> -Spare <the file>`.
- Both were made once with `scripts\release-key.ps1 -Make`, which never replaces a key that's there.
- Main key lost (or stolen): sign the next release with the spare key, run `-Make` on the PC for a new
  main key (move the old `main.key` and `main.pub` away first), and put its public half in the two files in
  place of the old one, in that same release.
- Both lost: no update can move copies to new keys. People then download the new version from the
  website once (it installs over theirs, settings kept).

## The website and the public README
`docs/` (the website and privacy policy), `README.md`, `PRIVACY.md`, `LICENSE`, `EULA.txt`,
`THIRD_PARTY_NOTICES.md` and `licenses/` are copied to the public repository by
**Update the public page**, by itself when one of them changes on `main` (or by hand from the
Actions tab). The public repository then holds those files and nothing else. Anything in `README.md`
from a `<!-- private -->` line on stays here.

## The token both workflows use
`PUBLIC_RELEASE_TOKEN` (in this repository's **Settings → Secrets and variables → Actions**) is a
fine-grained token that can only change the public repository's files and releases. When it
expires, make a new one the same way:
1. github.com → your picture → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**.
2. Name `Rakiza Core releases`, expiration up to a year, **Repository access → Only select
   repositories →** `SayedLabs/rakiza-core`.
3. **Repository permissions → Contents → Read and write** (Metadata: read-only is added by itself).
   Nothing else.
4. **Generate token**, copy it, and in this repository open **Settings → Secrets and variables →
   Actions → New repository secret**, name `PUBLIC_RELEASE_TOKEN`, paste, **Add secret**.

## Actions minutes
A private repository's Actions runs come out of the account's monthly minutes, and Windows minutes
count double. The Windows checks that run on every push (Developer checks, No flashing windows,
Smoothness, Security checks) and the long ones (Bug hunt, Measure, Memory) use most of them: see
**Settings → Billing** before turning more on.

## Licences, in short
- Rakiza Core itself: `LICENSE` and `EULA.txt` (shown in the installer). Code published under MIT
  (up to version 2.2.1) stays MIT for those copies.
- **No GPL or AGPL library may ever be imported into Rakiza Core**, and no GPL code copied into it:
  that would force the whole app to be open source. GPL programs that Rakiza Core only *runs*, like
  `ffmpeg.exe`, are fine.
- LGPL libraries (Qt, PySide6, libheif, Paramiko, the FFmpeg DLLs inside Qt Multimedia) are fine as
  long as they stay separate files the user can replace. Keep the build a folder (never PyInstaller
  `--onefile`, never static linking) and don't change those libraries.
- Every release must carry FFmpeg's source code (the build attaches it; if the build warns that it
  couldn't, don't publish) and the notices in `THIRD_PARTY_NOTICES.md` and `licenses/`.
- A new component: add it to `THIRD_PARTY_NOTICES.md`, and check its licence first.
