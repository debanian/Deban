<h1 align="center"><img src="ui/public/icon-mark.png" alt="" width="48" align="absmiddle"> Deban</h1>

English | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

[Website](https://deban.app/) · [Latest desktop release](https://github.com/debanian/Deban/releases/latest) · [Changelog](CHANGELOG.md)

Deban runs as a desktop app or in your browser and transcribes meeting audio on your computer. You can save the recording, edit the transcript and search past meetings. An optional AI connection enables translation, suggested replies and meeting summaries.

![Deban live meeting with example data](assets/screenshot-en.png)

## Features

- **Live transcription and recording** — Capture system audio in the desktop app or audio shared from a browser tab in the web app, optionally include your microphone, and transcribe Japanese, Chinese or English locally. Save recordings and follow the transcript as the meeting progresses.
- **Speaker management** — Once you turn it on, recognize speakers with local voiceprints, identify your own microphone channel, manage participants and correct speaker assignments.
- **Meeting assistance** — Configure an AI provider to translate speech, identify moments when you may want to respond, suggest replies in different tones, and generate topic summaries, decisions and action items.
- **Explanations in your language** — When the interface language differs from the meeting language, read what you are being asked, what a suggested reply means and the meeting summary in your own language, with furigana on Japanese replies.
- **Meeting context** — Add a meeting brief, personal profile, glossary and reference documents. Select materials and their priority for each meeting, and carry context forward from an earlier meeting.
- **Live topic summaries** — With an AI provider configured, see all saved topic summaries during the meeting, including after reconnecting.
- **Meeting history** — Search and review meetings, edit or split transcript entries, add notes, play saved audio, and export transcripts as Markdown or SRT.
- **Local data and backups** — Keep meeting data on your computer, manage deleted items, and export or import `.deban` archives. Choose whether to include voiceprints in a backup.
- **Language and AI settings** — Use the interface in English, Japanese, Simplified Chinese or Traditional Chinese. Connect your own AI provider and configure its model and key.

## Download and install

### macOS desktop app

[Download Deban for Apple Silicon (macOS 15+)](https://github.com/debanian/Deban/releases/latest). We have not yet tested on macOS 27. Open the DMG and drag Deban to Applications. The app includes its local backend; no terminal, Python or Node.js installation is needed. When macOS asks, allow Deban under **Screen & System Audio Recording**; allow the microphone too if you want your own speech included. The first launch downloads the speech model. Closing the window keeps Deban running. Click the Dock icon to reopen it, or press Command–Q to quit.

### Windows desktop app

[Download Deban for Windows x64](https://github.com/debanian/Deban/releases/latest). Run the installer and launch Deban; the local backend is included. The installer is unsigned. If the Microsoft Edge WebView2 Runtime is missing, the installer downloads it from Microsoft. Allow microphone access when prompted; the first launch downloads the speech model.

### Web app from source

Install Python 3.12, uv, Node.js 22 with npm, and a recent Chrome or Edge. In the repository directory run:

```sh
uv sync --frozen
npm --prefix ui ci
npm --prefix ui run build
uv run --frozen python main.py
```

Open the link printed in the terminal, which looks like `http://127.0.0.1:8765/open?code=…`. The first launch downloads the speech model from Hugging Face, and the speaker model is downloaded once you turn speaker recognition on; allow about 600 MB for models and additional space for dependencies and recordings. The server listens on loopback.

**Who can use it.** Each start makes a new access token, and the server refuses every request without it, so other programs and other accounts on your computer cannot read or change your meetings through it. The printed link gives one browser that access and works once; press Enter in the terminal for another. Without a terminal the link is written to `open-link.txt` in the data directory, readable only by you. After a restart, open the new link. There is no option to turn this off. It does not protect against a program that runs under your own account without a sandbox: such a program can read the data directory itself.

## Uninstall

Deleting the app does not delete your meetings. They are in the [data folder](#data-and-migration), together with recordings, documents, voiceprints, models, settings and your AI key. Export anything you want to keep before you delete that folder.

**macOS**

1. Quit Deban with Command–Q.
2. Delete Deban from Applications.
3. To delete your data, choose **Go → Go to Folder** in Finder, enter `~/.local/share/deban` and move that folder to the Trash. If there is also a `deban-oss` entry next to it, delete it too.
4. macOS keeps small files for the app in `~/Library`: `Application Support/Deban-Desktop`, `WebKit/app.deban.desktop`, `Caches/app.deban.desktop`, `HTTPStorages/app.deban.desktop` and, if present, `Preferences/app.deban.desktop.plist`. Delete them if you want nothing left. Deban may stay listed under **Privacy & Security** in System Settings.

**Windows** (these steps follow the code and have not been checked on a Windows PC)

1. Right-click the Deban icon in the notification area and choose **Quit Deban**.
2. Open **Settings → Apps → Installed apps**, find Deban and choose **Uninstall**. The **Delete the application data** box in the uninstaller does not delete your meetings.
3. To delete your data, delete `%USERPROFILE%\.local\share\deban`.
4. Logs and window data may remain in `%LOCALAPPDATA%\Deban` and `%LOCALAPPDATA%\ai.deban.desktop`. Delete both folders.

## Desktop builds

Deban can also run in a standalone desktop window. On Apple Silicon Macs with macOS 15 or newer, install Xcode command-line tools, uv and Node.js 22, then run `./scripts/build-macos.sh`. The app is created at `dist/Deban.app`. The build uses the configured Developer ID certificate when available (`DEBAN_MAC_SIGN_ID` can select one), or ad-hoc signing otherwise. Ad-hoc builds may require permissions to be granted again after rebuilding.

On 64-bit Windows, install uv, Node.js 22, Rust and Tauri CLI 2, then run `./scripts/build-windows.ps1` in PowerShell. The installer is created under `src-tauri/target/release/bundle/`. Desktop builds capture system audio, including audio from other applications, and can optionally include the microphone. Grant the requested system permissions when prompted. The first launch downloads the speech model. Windows builds are unsigned. A macOS build made this way is not notarized; release DMGs are signed and notarized as described below.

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

The key is saved as plain text in `ai-connection.json` in the data folder. On macOS only your account can read that file; on Windows it has the permissions of your user folder, so administrators of the computer can read it too. It is not kept in the Keychain or Windows Credential Manager, and `.deban` archives do not include it.

Before anything is first sent to a provider outside your computer, Deban names it and says what is sent; until you have read this, nothing goes to it. Testing or saving a connection sends a short fixed prompt, and each start with a saved connection checks it the same way: the request is sent with your key and contains no meeting content. At start-up Deban may also finish the summary of a meeting that was not closed properly and expand new expertise keywords.

AI features send the following to the selected provider, where relevant:

- transcript text, with speaker names
- the meeting brief, your glossary and your profile
- excerpts from the documents you selected for that meeting, and no others, with their file names or titles
- from an earlier meeting you continue: its summary, decisions, to-dos and your notes
- things you said or committed to in earlier meetings, with those meetings' titles and dates
- questions you ask about a meeting

Recordings and the transcription process stay local. Recording, transcription and history work without an AI connection.

## Network connections

Deban itself makes these connections:

| Connects to | When | To avoid it |
| --- | --- | --- |
| `huggingface.co`, which redirects large files to `us.aws.cdn.hf.co` (the download server may differ by region) | The first start downloads the speech model. The speaker model is downloaded only after you agree to speaker recognition. Files that are already there and intact are not downloaded again. | Needed once per model. After that, recording and transcription work offline. |
| The AI provider you choose: `api.openai.com`, `api.anthropic.com`, `generativelanguage.googleapis.com`, `api.x.ai`, `api.moonshot.ai`, `api.moonshot.cn`, `api.deepseek.com`, `openrouter.ai`, `opencode.ai`, or the address you enter | Only with a saved or tested AI connection: when you test or save it, at each start, and for AI features | Don't set one up, or choose **Settings → AI connection → Clear connection** |
| Microsoft (Windows only) | The installer downloads the WebView2 Runtime if the computer does not have it | Install the runtime beforehand |

The links to the website and GitHub in Settings open only when you click them. Deban has no analytics, crash reporting or automatic update check. The WebView2 Runtime on Windows is a Microsoft component with its own update and privacy settings.

**Proxies:** model downloads follow the system proxy and `HTTPS_PROXY`. AI requests do not: they connect directly and do not follow redirects. On a network that only allows traffic through a proxy, AI features will not work.

## Data and migration

Data is stored under `~/.local/share/deban` by default, or under `$XDG_DATA_HOME/deban` when set. On Windows the default is `C:\Users\<your name>\.local\share\deban`. On macOS the folder is hidden: in Finder, choose **Go → Go to Folder** and paste the path. **Settings → Data & backup** shows the path in use. Set `MC_DATA_DIR` to use another directory. The backend log is named `app.log`; it records ids, counts and timings, not meeting content.

Deleted meetings, documents and people go to Recently deleted and stay there for 30 days unless you erase them sooner. Erasing a meeting or document there also removes what follow-up meetings carried over from it, excerpts quoted by alerts and the brief saved to the library. Wording that the AI repeated in other meetings' summaries and alerts, and names written into meeting records, remain, as does a saved brief that another meeting also uses. Deban also keeps automatic copies of its database in `backups/`: the 10 most recent, plus one made before every upgrade of the database format. Deleted text and voiceprints can remain in these copies. **Settings → Data & backup** shows how much space they take and can delete them all. Upgrade copies are not removed until you confirm a cleanup there; after that Deban keeps only the two newest. Archives you export are also kept in `exports/`.

To move data from an earlier Deban installation, download a `.deban` archive from the previous installation and import it under **Settings → Data & backup**. Imports deduplicate meetings. API keys and AI connection settings are excluded from archives.

See the [changelog](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

## License

Deban is released under the [MIT License](LICENSE).
