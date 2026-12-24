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

The fixed addresses are what the README and the website link to:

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

Both must report `OK`. `latest` skips drafts and pre-releases, so publish the release as the latest one. Releases up to 1.0.2 have only the versioned names: switch the README and website links to the fixed addresses after the first release that has them passes this check.
