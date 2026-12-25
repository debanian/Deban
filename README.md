> This page describes version 1.0.3, which is not released yet. The current download is 1.0.2 and handles some data differently: see the [privacy policy](https://deban.app/privacy).
>
> **Known issues in 1.0.0–1.0.2**
>
> - With saving the recording turned on, click **End meeting** and wait until Deban shows “Previous meeting archived ✓” before you quit (Command–Q on the Mac, **Quit Deban** in the Windows tray). Otherwise the recording of that meeting is lost. With an AI provider connected, the wait is longer.
> - On the Mac, exporting a transcript as Markdown or SRT, downloading a `.deban` archive, uploading reference documents and importing an archive do not work. 1.0.3 will fix this, so wait for 1.0.3 before you move to another computer or delete old data.

<h1 align="center"><img src="ui/public/icon-mark.png" alt="" width="48" align="absmiddle"> Deban</h1>

English | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

[Website](https://deban.app/) · [Latest desktop release](https://github.com/debanian/Deban/releases/latest) · [Changelog](CHANGELOG.md)

Deban runs as a desktop app or in your browser and transcribes meeting audio on your computer. You can save the recording, edit the transcript and search past meetings. An optional AI connection enables translation, suggested replies and meeting summaries.

![Deban live meeting with example data](assets/screenshot-en.png)

## Features

- **Live transcription and recording** — Capture system audio in the desktop app or audio shared from a browser tab in the web app, optionally include your microphone, and transcribe Japanese, Chinese or English locally. Save recordings and follow the transcript as the meeting progresses.
- **Speaker management** — Once you turn it on, recognize speakers with local voiceprints, identify your own microphone channel, manage participants and correct speaker assignments.
- **Meeting assistance** — Configure an AI provider to translate speech, identify moments when you may want to respond, suggest replies in different tones, and generate topic summaries, decisions and action items.
- **Explanations in your language** — When the interface language differs from the meeting language, read what you are being asked, what a suggested reply means and the meeting summary in your own language. How well this works depends on the AI model you connect. Deban checks the language of each explanation and leaves it out rather than showing it in the meeting language; it does not check that the meaning is right. We have tried it with Qwen 3.5 4B running locally, not with commercial services such as OpenAI, Anthropic or Google.
- **Meeting context** — Add a meeting brief, personal profile, glossary and reference documents. Select materials and their priority for each meeting, and carry context forward from an earlier meeting.
- **Live topic summaries** — With an AI provider configured, see all saved topic summaries during the meeting, including after reconnecting.
- **Meeting history** — Search and review meetings, edit or split transcript entries, add notes, play saved audio, and export transcripts as Markdown or SRT.
- **Local data and backups** — Keep meeting data on your computer, manage deleted items, and export or import `.deban` archives. Choose whether to include voiceprints in a backup.
- **Language and AI settings** — Use the interface in English, Japanese, Simplified Chinese or Traditional Chinese. Connect your own AI provider and configure its model and key.

## Download and install

### macOS desktop app

[Download Deban for Apple Silicon (macOS 15+)](https://github.com/debanian/Deban/releases/latest). Open the DMG and drag Deban to Applications. The app includes its local backend; no terminal, Python or Node.js installation is needed. When macOS asks, allow Deban under **Screen & System Audio Recording**. The first launch downloads speech models. Closing the window keeps Deban running. Click the Dock icon to reopen it, or press Command–Q to quit.

### Windows desktop app

[Download Deban for Windows x64](https://github.com/debanian/Deban/releases/latest). Run the installer and launch Deban; the local backend is included. The installer is unsigned. If the Microsoft Edge WebView2 Runtime is missing, the installer downloads it from Microsoft. Allow microphone access when prompted; the first launch downloads speech models.

### Web app from source

Install Python 3.12, uv, Node.js 22 with npm, and a recent Chrome or Edge. In the repository directory run:

```sh
uv sync --frozen
npm --prefix ui ci
npm --prefix ui run build
uv run --frozen python main.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). The first launch downloads the speech model from Hugging Face, and the speaker model is downloaded once you turn speaker recognition on; allow about 600 MB for models and additional space for dependencies and recordings. The server listens on loopback.

## Desktop builds

Deban can also run in a standalone desktop window. On Apple Silicon Macs with macOS 15 or newer, install Xcode command-line tools, uv and Node.js 22, then run `./scripts/build-macos.sh`. The app is created at `dist/Deban.app`. The build uses the configured Developer ID certificate when available (`DEBAN_MAC_SIGN_ID` can select one), or ad-hoc signing otherwise. Ad-hoc builds may require permissions to be granted again after rebuilding.

On 64-bit Windows, install uv, Node.js 22, Rust and Tauri CLI 2, then run `./scripts/build-windows.ps1` in PowerShell. The installer is created under `src-tauri/target/release/bundle/`. Desktop builds capture system audio, including audio from other applications, and can optionally include the microphone. Grant the requested system permissions when prompted. The first launch downloads the speech models. Windows builds are unsigned; macOS builds are not notarized.

Desktop packages contain compiled Python bytecode for Deban's backend instead of its `.py` source files. Third-party runtime files remain in the package. Building does not remove files from the source checkout. The desktop build workflow also uploads the macOS app and Windows installer as artifacts.

For a GitHub Release, run `./scripts/build-macos.sh` followed by `./scripts/package-macos-release.sh` with a Developer ID certificate and Apple notarization credentials. The latter produces a signed, notarized and verified `dist/Deban-<version>-macos-arm64.dmg` and SHA-256 file. The keychain profile defaults to `deban` and can be changed with `DEBAN_NOTARY_PROFILE`. Artifacts from the ordinary desktop build workflow are not notarized.

Follow [RELEASING.md](RELEASING.md) for every release, starting with the full model download check.

## Record a meeting

For the web app:

1. Open the meeting in another browser tab.
2. In Deban, select the source language and choose whether to include your microphone and save the recording. Saving the recording is off by default on new installations.
3. Start the meeting, confirm that everyone taking part agrees to being recorded and transcribed, select the meeting tab in the browser's sharing dialog and enable **Share tab audio**. Keep Deban open while it records. Deban processes the audio track from the share.
4. End the meeting and open **History** to view, edit or export the transcript.

In the web app, capture uses browser tab sharing; desktop apps capture system audio from other applications.

## Connect AI

Open **Settings → AI connection** and choose OpenAI, Anthropic, Google Gemini, Grok, Kimi, DeepSeek, OpenRouter, OpenCode Zen or an OpenAI-compatible provider. Enter the model ID and API key, test the connection and save. For an OpenAI-compatible connection, enter the service's API base URL, such as `http://127.0.0.1:11434/v1` for a local service. Remote URLs use HTTPS.

The key is stored in the local server's data directory. Testing or saving a connection sends a short fixed prompt. Each start with a saved connection checks it the same way: the request is sent with your key and contains no meeting content. At start-up Deban may also finish the summary of a meeting that was not closed properly and expand new expertise keywords.

AI features send the following to the selected provider, where relevant:

- transcript text, with speaker names
- the meeting brief, your glossary and your profile
- excerpts from the documents you selected for that meeting, and no others, with their file names or titles
- from an earlier meeting you continue: its summary, decisions, to-dos and your notes
- things you said or committed to in earlier meetings, with those meetings' titles and dates
- questions you ask about a meeting

Recordings and the transcription process stay local. Recording, transcription and history work without an AI connection.

## Data and migration

Data is stored under `~/.local/share/deban` by default, or under `$XDG_DATA_HOME/deban` when set. Set `MC_DATA_DIR` to use another directory. The backend log is named `app.log`; it records ids, counts and timings, not meeting content.

Deleted meetings, documents and people go to Recently deleted and stay there for 30 days unless you erase them sooner. Erasing a meeting or document there also removes what follow-up meetings carried over from it, excerpts quoted by alerts and the brief saved to the library. Wording that the AI repeated in other meetings' summaries and alerts, and names written into meeting records, remain, as does a saved brief that another meeting also uses. Deban also keeps automatic copies of its database in `backups/`: the 10 most recent, plus one made before every upgrade of the database format. Deleted text and voiceprints can remain in these copies. **Settings → Data & backup** shows how much space they take and can delete them all. Upgrade copies are not removed until you confirm a cleanup there; after that Deban keeps only the two newest. Archives you export are also kept in `exports/`.

Before 1.0.3 first changes data written by an earlier version, it keeps a copy of the database, settings, glossary and profile in `backups/before-1.0.3-<date>-<time>/`. If that database is already damaged, the copy is made byte for byte, as it is, and Settings says so. If Deban cannot read the meetings at all, it does not open that database and says where the copy is. If the copy cannot be made, for example because the disk is full, Deban changes nothing and stops on a screen with **Retry** and **Open data folder**. The copy stays until you delete it with the other backups under **Settings → Data & backup**. Erasing something from Recently deleted does not change the copy; the confirmation says when the copy still has it.

To move data from an earlier Deban installation, download a `.deban` archive from the previous installation and import it under **Settings → Data & backup**. Imports deduplicate meetings. API keys and AI connection settings are excluded from archives.

1.0.3 does not import data from the Deban released before November 2026. Those files stay where they are. macOS: `~/Library/Application Support/Deban` (App Store version: `~/Library/Containers/ai.deban.desktop/Data/Library/Application Support/Deban`). Windows: `%LOCALAPPDATA%\Deban`.

See the [changelog](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

## License

Deban is released under the [MIT License](LICENSE).
