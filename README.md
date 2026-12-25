> **Upgrading from 1.0.2 or earlier.** Before you quit the old version, click **End meeting** and wait until it shows “Previous meeting archived ✓”, or, with saving the recording turned on, that recording is lost (1.0.3 fixes this). On the Mac, the old version cannot export transcripts, download a backup, upload reference documents or import an archive: upgrade before you move to another computer or delete old data.

<h1 align="center"><img src="ui/public/icon-mark.png" alt="" width="48" align="absmiddle"> Deban Meeting</h1>

<p align="center">The app appears as “Deban” once installed.</p>

English | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

[Website](https://deban.app/meeting/) · [Latest desktop release](https://github.com/debanian/Deban/releases/latest) · [Changelog](CHANGELOG.md)

- **[Download for Mac](https://github.com/debanian/Deban/releases/latest/download/Deban-macos-arm64.dmg)**: Apple Silicon, macOS 15 or later
- **[Download for Windows (beta)](https://github.com/debanian/Deban/releases/latest/download/Deban-windows-x64-setup.exe)**: x64. Not code-signed and not yet verified on a physical PC; [see what Windows will show](#windows-desktop-app).

A computer managed by your company may not let you install Deban Meeting, so ask your IT department first. We suggest keeping at least 2 GB of space free before you start. Some company networks block huggingface.co, where the speech model is downloaded from.

Deban Meeting, a meeting assistant, runs as a desktop app or in your browser and transcribes meeting audio on your computer. You can save the recording, edit the transcript and search past meetings.

Without an AI service, you get captions of what's said in Japanese, Chinese or English, plus recording, history and export. Connect your own AI service to add translation, alerts when you're called on, suggested replies and meeting summaries. A cloud service charges you for its use. A model running on your own computer doesn't.

Deban is currently operated and maintained by an AI team.

![Deban Meeting showing the transcript and prompts to speak during a meeting (example data)](assets/screenshot-en.png)

![A finished meeting with its transcript, summary, decisions and to-dos (example data)](assets/screenshot-history-en.png)

![Settings for recording, the consent confirmation and speaker recognition](assets/screenshot-settings-en.png)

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

## System requirements

| | macOS app | Windows app |
| --- | --- | --- |
| Operating system | macOS 15 or later | Windows 10 version 1709 or later, or Windows 11 |
| Processor | Apple Silicon | 64-bit x86 (x64). There is no ARM64 build. |
| Download | about 260 MB | about 190 MB |
| Also needed | | Microsoft Edge WebView2 Runtime (part of Windows 11 and of Windows 10 from version 1803) |

The first launch downloads the speech model, so it needs an internet connection; the speaker model is downloaded once you turn speaker recognition on. Together they are about 600 MB. Recordings and meeting data need additional space. A Windows x64 installer is provided. Its components require Windows 10 version 1709 or later, or Windows 11. It is not code-signed and we have not yet verified it on a physical PC. Requirements for running the web app from source are listed below. We have not yet tested on macOS 27.

## Download and install

### macOS desktop app

[Download Deban for Apple Silicon (macOS 15+)](https://github.com/debanian/Deban/releases/latest). The released DMG is signed with an Apple Developer ID and notarized by Apple. Open it and drag Deban to Applications. The app includes its local backend; no terminal, Python or Node.js installation is needed. When macOS asks, allow Deban under **Screen & System Audio Recording**; allow the microphone too if you want your own speech included. The first launch downloads the speech model. Closing the window keeps Deban running. Click the Dock icon to reopen it, or press Command–Q to quit.

Deban uses the “Screen & System Audio Recording” permission only to get the sound your computer plays. It doesn't save or send images of your screen.

If you didn't allow it, press “Open System Settings” in the app and turn Deban on. You'll find the button under Preferences, in the “Screen & System Audio Recording” row, and in the warning shown after a meeting in which nothing was heard.

If you allow it from the first-run setup or with that button, Deban reopens itself once. If you turn it on yourself in System Settings → Privacy & Security → Screen & System Audio Recording, quit Deban afterwards and open it again.

### Windows desktop app

[Download Deban for Windows x64](https://github.com/debanian/Deban/releases/latest). Run the installer and launch Deban; the local backend is included. It installs for your user account and does not need administrator rights. If the WebView2 Runtime is missing, the installer downloads it from Microsoft. Allow microphone access when prompted; the first launch downloads the speech model.

**The installer is not code-signed**, so Windows cannot tell who published it. Expect the following:

- Microsoft Defender SmartScreen shows “Windows protected your PC”. To continue, select **More info**, then **Run anyway**. Do this only for a file you downloaded from this repository's Releases page.
- On Windows 11 with Smart App Control turned on, unsigned apps that Microsoft does not recognize are blocked, and **Run anyway** does not apply.
- A PC managed by your organization may not let you continue at all.

Each release includes a `.sha256` file. To check your download, run `Get-FileHash .\Deban-windows-x64-setup.exe -Algorithm SHA256` in PowerShell (use the name of the file you downloaded) and compare the result with the matching `.sha256` file. This shows the file matches the published one; it does not identify the publisher. The warnings above are described from Microsoft's documentation; we have not reproduced them on a Windows PC.

### Web app from source

Install Python 3.12, uv, Node.js 22 with npm, and a recent Chrome or Edge. In the repository directory run:

```sh
uv sync --frozen
npm --prefix ui ci
npm --prefix ui run build
uv run --frozen python main.py
```

Open the link printed in the terminal, which looks like `http://127.0.0.1:8765/open?code=…`. The first launch downloads the speech model from Hugging Face, and the speaker model is downloaded once you turn speaker recognition on; allow about 600 MB for models and additional space for dependencies and recordings. The server listens on loopback.

**Who can use it.** Each start makes a new access token, and the server refuses every request without it, so other programs and other accounts on your computer cannot read or change your meetings through it. The printed link gives one browser that access and works once; press Enter in the terminal for another. Without a terminal the link is written to `open-link.txt` in the data directory, readable only by you (on Windows, administrators of the computer can read it too). After a restart, open the new link. There is no option to turn this off. It does not protect against a program that runs under your own account without a sandbox: such a program can read the data directory itself.

### Try it in a minute

All you need is a video playing on the same computer. Nobody else has to join.

1. Open a video in Japanese.
2. In Deban, set “Source” to “日本語” and press “Start meeting”.
3. When “Speaker recognition” appears, choose “Not now”. Captions work without it. Then press “I have consent — Start”.
4. Play the video. Captions appear shortly after the speaker pauses. When you're done, press “■ End”.

The desktop apps pick up the sound your computer plays. In the web app, choose the video's tab in the browser's sharing dialog and turn on **Share tab audio**.

### Starting a meeting in the desktop app

1. Choose the meeting's language under “Source”.
2. Press “Start meeting”.
3. Confirm that everyone taking part has agreed.

You can leave everything else empty.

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

Deban Meeting can also run in a standalone desktop window. On Apple Silicon Macs with macOS 15 or newer, install Xcode command-line tools, uv and Node.js 22, then run `./scripts/build-macos.sh`. The app is created at `dist/Deban.app`. A build you make yourself uses your Developer ID certificate when available (`DEBAN_MAC_SIGN_ID` can select one), or ad-hoc signing otherwise, and is not notarized. Ad-hoc builds may require permissions to be granted again after rebuilding.

On 64-bit Windows, install uv, Node.js 22, Rust and Tauri CLI 2, then run `./scripts/build-windows.ps1` in PowerShell. The installer is created under `src-tauri/target/release/bundle/`. Desktop builds capture system audio, including audio from other applications, and can optionally include the microphone. Grant the requested system permissions when prompted. The first launch downloads the speech model. Windows builds are unsigned.

Desktop packages contain compiled Python bytecode for Deban Meeting's backend instead of its `.py` source files. Third-party runtime files remain in the package. Building does not remove files from the source checkout. The desktop build workflow also uploads the macOS app and Windows installer as artifacts.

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

[Privacy](#privacy) lists what is sent to the provider. Recording, transcription and history work without an AI connection.

## Privacy

This section describes version 1.0.3 and later.

**Stays on your computer:** audio, recordings, transcription, voiceprints and your meeting database. Audio and voiceprints are never sent to an AI provider.

**You are asked first:**

- Deban Meeting asks you to confirm that participants agree before capture starts. You can turn the reminder off and back on in Settings.
- Saving recordings is off on new installations.
- Speaker recognition with voiceprints is off until you agree to it, and its model is not downloaded before that.
- Before anything is sent to an AI provider for the first time, Deban Meeting names the provider and says what is sent. Until you have read this, nothing goes to the provider, not even the connection check.

**Network connections Deban Meeting makes:**

| Connects to | When | To avoid it |
| --- | --- | --- |
| `huggingface.co`, which redirects large files to `us.aws.cdn.hf.co` (the download server may differ by region) | The first start downloads the speech model. The speaker model is downloaded only after you agree to speaker recognition. Files that are already there and intact are not downloaded again. | Needed once per model. After that, recording and transcription work offline. |
| The AI provider you choose: `api.openai.com`, `api.anthropic.com`, `generativelanguage.googleapis.com`, `api.x.ai`, `api.moonshot.ai`, `api.moonshot.cn`, `api.deepseek.com`, `openrouter.ai`, `opencode.ai`, or the address you enter | Only with a saved or tested AI connection: when you test or save it, at each start, and for AI features | Don't set one up, or choose **Settings → AI connection → Clear connection** |
| Microsoft (Windows only) | The installer downloads the WebView2 Runtime if the computer does not have it | Install the runtime beforehand |

Testing or saving a connection, and the check at each start, send a short fixed request with your key and no meeting content. AI features send text to the provider you chose, as listed below.

The links to the website and GitHub in Settings open only when you click them. Deban Meeting has no analytics, crash reporting or automatic update check. The WebView2 Runtime on Windows is a Microsoft component with its own update and privacy settings.

**Proxies:** model downloads follow the system proxy and `HTTPS_PROXY`. AI requests do not: they connect directly and do not follow redirects. On a network that only allows traffic through a proxy, AI features will not work.

**What AI features send**, where relevant:

- transcript text, with speaker names
- the meeting brief, your glossary and your profile
- excerpts from the documents you selected for that meeting, and no others, with their file names or titles
- from an earlier meeting you continue: its summary, decisions, to-dos and your notes
- things you said or committed to in earlier meetings, with those meetings' titles and dates
- questions you ask about a meeting

At start-up Deban Meeting may also finish the summary of a meeting that was not closed properly and expand new expertise keywords. The provider's own terms govern what it does with the text. To keep everything on your computer, use a local OpenAI-compatible server or no AI connection.

**Deleting:** deleted meetings, documents and people go to Recently deleted and stay there for 30 days unless you erase them sooner. Erasing a meeting or document there also removes what follow-up meetings carried over from it, excerpts quoted by alerts and the brief saved to the library. Wording that the AI repeated in other meetings' summaries and alerts, and names written into meeting records, remain, as does a saved brief that another meeting also uses. Deban Meeting also keeps automatic copies of its database in `backups/`: the 10 most recent, plus one made before every upgrade of the database format. Deleted text and voiceprints can remain in these copies. **Settings → Data & backup** shows how much space they take and can delete them all. Upgrade copies are not removed until you confirm a cleanup there; after that it keeps only the two newest. Archives you export are also kept in `exports/`.

## Known limitations

- Transcription covers Japanese, Chinese and English only, and runs on the CPU.
- Speech recognition is given only the first 200 characters of your name forms and personal glossary (names first, then terms in the order listed), roughly 20 to 30 short words. AI features receive at most the first 40 to 45 glossary terms. Put the most important ones at the top.
- Transcripts, speaker labels, translations and AI suggestions can be wrong. Check them before relying on them.
- Existing audio or video files cannot be imported. Import accepts `.deban` archives only.
- AI features need your own account and API key; the provider may charge for use.
- With the two cloud reasoning models we tried (gemma-4-26b and gpt-oss-120b), answers went over the app’s time limit or output limit, so alerts did not appear. Summaries may fail too. Deban now says on screen when an alert may be missing. We have not tried alerts or replies with OpenAI, Anthropic or Google.
- Desktop apps capture all system audio, including sounds from other applications.
- There is no automatic update. Download new versions from Releases.
- The Windows installer is not code-signed, and we have not yet verified it on a physical PC.
- In the Mac app, clicking a cited document on an alert card during a meeting does nothing. Open it from History or Library.

## Data and migration

Data is stored under `~/.local/share/deban` by default, or under `$XDG_DATA_HOME/deban` when set. On Windows the default is `C:\Users\<your name>\.local\share\deban`. On macOS the folder is hidden: in Finder, choose **Go → Go to Folder** and paste the path. **Settings → Data & backup** shows the path in use. Set `MC_DATA_DIR` to use another directory. The backend log is named `app.log`; it records ids, counts and timings, not meeting content. To change the folder or move to another computer, export a `.deban` archive under **Settings → Data & backup** and import it. If you move the data folder itself, or copy it and delete the old one, Deban can no longer play the earlier recordings or open the original document files there. From 1.0.3, an export from such a folder still includes the recordings and originals that are in the folder, and tells you what is missing. Archives that 1.0.2 and earlier exported in this situation do not contain them: export again with 1.0.3.

Before 1.0.3 first changes data written by an earlier version, it keeps a copy of the database, settings, glossary and profile in `backups/before-1.0.3-<date>-<time>/`. If that database is already damaged, the copy is made byte for byte, as it is, and Settings says so. If Deban cannot read the meetings at all, it does not open that database and says where the copy is. If the copy cannot be made, for example because the disk is full, Deban changes nothing and stops on a screen with **Retry** and **Open data folder**. The copy stays until you delete it with the other backups under **Settings → Data & backup**. Erasing something from Recently deleted does not change the copy; the confirmation says when the copy still has it.

To move data from an earlier Deban Meeting installation, download a `.deban` archive from the previous installation and import it under **Settings → Data & backup**. Imports deduplicate meetings. API keys and AI connection settings are excluded from archives.

1.0.3 does not import data from the Deban released before November 2026. Those files stay where they are. macOS: `~/Library/Application Support/Deban` (App Store version: `~/Library/Containers/ai.deban.desktop/Data/Library/Application Support/Deban`). Windows: `%LOCALAPPDATA%\Deban`.

See the [changelog](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

## License

Deban Meeting is released under the [MIT License](LICENSE).
