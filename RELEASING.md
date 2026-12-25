# Releasing Deban

## 1. Check the model downloads

A first launch cannot proceed without the speech models, so download all of them before publishing. With Python 3.12 or newer and about 600 MB of free temporary space, run from the repository root:

```bash
python3 scripts/model_check.py download
```

It downloads every file into an empty temporary directory with the program's own download code, verifies sizes and SHA-256, and removes the directory. Do not publish unless it ends with `All model files passed.`

The [Model download check](.github/workflows/model-check.yml) workflow checks the addresses and sizes daily and opens an issue when one fails. GitHub disables scheduled workflows in a public repository after 60 days without activity; re-enable it under **Actions** if that happens.

When a model revision or file list in `app/models.py` changes, update `scripts/model_sizes.json` to match.

## 2. Build the installers

- macOS: run `./scripts/build-macos.sh`, then `./scripts/package-macos-release.sh` with a Developer ID certificate and Apple notarization credentials. This writes `dist/Deban-<version>-macos-arm64.dmg` and its `.sha256` file.
- Windows: run `./scripts/build-windows.ps1`, or take the installer from the **Desktop builds** workflow. It is named `Deban_<version>_x64-setup.exe`.

## 3. Prepare the release files

Every release carries each installer twice: under its versioned name and under a fixed name, with the same contents. Each has its own `.sha256` file, generated again for the fixed name so that the name written inside it matches.

Put the Windows installer in `dist/release-assets/`, set the version, and run:

```bash
V=1.0.3
mkdir -p dist/release-assets
cp "dist/Deban-$V-macos-arm64.dmg" dist/release-assets/
cd dist/release-assets
cp "Deban-$V-macos-arm64.dmg" Deban-macos-arm64.dmg
cp "Deban_${V}_x64-setup.exe" Deban-windows-x64-setup.exe
for f in "Deban-$V-macos-arm64.dmg" "Deban_${V}_x64-setup.exe" Deban-macos-arm64.dmg Deban-windows-x64-setup.exe; do
  shasum -a 256 "$f" > "$f.sha256"
done
shasum -a 256 -c ./*.sha256
cd ../..
```

Upload all eight files in `dist/release-assets/` to the GitHub release.

## 4. Confirm the published downloads

The fixed addresses are what the READMEs link to:

- <https://github.com/debanian/Deban/releases/latest/download/Deban-macos-arm64.dmg>
- <https://github.com/debanian/Deban/releases/latest/download/Deban-windows-x64-setup.exe>

After publishing, download both and their checksums through those addresses:

```bash
cd "$(mktemp -d)"
for f in Deban-macos-arm64.dmg Deban-windows-x64-setup.exe; do
  curl -fLO "https://github.com/debanian/Deban/releases/latest/download/$f"
  curl -fLO "https://github.com/debanian/Deban/releases/latest/download/$f.sha256"
done
shasum -a 256 -c ./*.sha256
```

Both must report `OK`. `latest` skips drafts and pre-releases, so publish the release as the latest one. Releases up to 1.0.2 have only the versioned names: switch the README links to the fixed addresses after the first release that has them passes this check. The website links the versioned names instead (step 5).

## 5. Update the website

<https://deban.app> (repository `debanian/deban.app`, private) keeps the installers' addresses and sizes in one file, `config/release.json`. It does not read GitHub by itself: until this step is done, its download buttons still give visitors the previous version. Do it the same day, once step 4 has passed.

In a clone of `debanian/deban.app`, with Node 22 and the GitHub CLI signed in:

```bash
git fetch origin
git switch -c "release-$V" origin/main
node scripts/release.mjs
git diff config/release.json
```

Check the diff: `version` is the new one, both `url`s are `releases/download/v$V/` followed by the versioned name, and `bytes` are the sizes of the files on the release. If the script stops because a file is missing, go back to step 3.

The website links the versioned names on purpose, and the READMEs the fixed ones: GitHub counts downloads per file name, so the two are counted apart. Do not change one to match the other.

Then:

1. Add the new version to the Changelog on the download page. It is written by hand: `home/meeting/download.html`, with its texts in `home/i18n.js` in all four languages, and a new `?v=` value on that page's `i18n.js` script tag.
2. Run `npm run check` (needs `npm ci` and `bundle install --path vendor/bundle` once).
3. Commit and open a pull request. **Merging it and deploying the website need a maintainer's approval.**
4. Once approved: merge, then follow "Deploy" in that repository's README. Deploy from an up-to-date, clean `main`, write down the live version ID first so that you can roll back, then run `npm run check -- https://deban.app` and `npm run indexnow -- --send`.
5. On a Mac, press the download button on <https://deban.app/meeting/> and check that the new version arrives.
