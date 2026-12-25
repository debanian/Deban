# Changelog

## 1.0.3

- **Security: fixed a problem with access control of the service Deban runs on your computer. Updating is all you need to do.** Details: [GHSA-9cqj-4g4h-jqrx](https://github.com/debanian/Deban/security/advisories/GHSA-9cqj-4g4h-jqrx). If you run Deban from source, open the link printed in the terminal.
- The meeting app is now called Deban Meeting. The app appears as “Deban” once installed.
- **Please check your glossary and your expertise list after upgrading (Settings → Profile). Version 1.0.2 and earlier could empty them.** Both were saved in the computer's system encoding. Where that is not UTF-8, as on a Japanese, Chinese or English Windows, saving a character the encoding cannot hold left the whole file empty, including everything saved before. For example:
  - Japanese system (code page 932): Simplified Chinese such as 数据库, é or ü, or a dash – —
  - Simplified Chinese system (code page 936): the Japanese middle dot ・, as in シングル・サインオン, or •
  - Traditional Chinese system (code page 950): Simplified Chinese, é or ・
  - English or Western European system (code page 1252): any Japanese or Chinese text

  For the glossary this happened on Save; an error appeared together with “Saved”. For the expertise list it happened on Save, and could also happen by itself: with an AI connection set up, Deban asked the AI for related terms in Japanese, Chinese and English and wrote the reply into the same file, so a reply with such a character emptied it without any message. The Mac app, opened normally, uses UTF-8 and was not affected.

  Deban cannot bring an emptied file back. If you exported a backup archive (.deban) before it happened, the old text is inside: the archive is a zip file with `settings/glossary.txt` and `settings/profile.yaml`. Importing it does not overwrite the emptied files, so open them and copy the text into Settings. Version 1.0.3 saves both as UTF-8 and still reads files saved earlier. A file that cannot be read is kept as it is, and Settings says so.

  One thing is as before: a glossary or expertise list written by 1.0.2 or earlier and then moved to a Windows with another system language (for example from Simplified Chinese to Japanese) may be read as the wrong characters without any warning, so look at it before you save.
- **macOS: exporting, downloading, adding files and importing a backup now work.** In 1.0.2 and earlier the Mac app could not save or choose files. Exporting a meeting as Markdown or SRT, or downloading a recording or a document, replaced the app with the file itself, with no way back except quitting Deban, and saved nothing. “Download .deban archive”, “Upload” and importing an archive did nothing, so the Mac app could not make a backup. These now open the system’s Save and Open windows, and you choose where a file goes.
- Saving recordings is off by default for new installations. Existing installations keep their current behavior.
- Before a meeting starts, Deban asks you to confirm that everyone taking part knows and agrees. You can turn the reminder off and on again in Settings.
- Speaker recognition (voiceprints) now needs your agreement first, including on existing installations. Without it no voiceprints are extracted, saved or compared; saved ones are kept. You can delete the voiceprint of your own voice.
- Before text is first sent to an AI provider, Deban names the provider and says what is sent. This also applies once to connections saved earlier; AI features wait until you have read it. Servers on the same computer are not affected.
- AI requests include excerpts only from the documents selected for the meeting. Before, other documents in the library could be included.
- The log no longer contains meeting text, speaker names or AI answers. Logs written by earlier versions are deleted the first time this version starts.
- When every alert type is turned off, nothing is sent to the AI provider to judge alerts.
- Telemetry of the bundled Hugging Face library is turned off.
- A meeting that ends on its own without a single line of speech is no longer reported as saved. A warning to check system permissions and audio devices stays on screen; the macOS app adds a button that opens the Screen & System Audio Recording settings, also found in Settings.
- Quitting Deban during a meeting keeps it. Deban ends the meeting and writes the recording and the last lines before it exits, on ⌘Q, the menu and the tray; summaries not finished are made the next time it opens. The same happens when the app is force quit: its background service notices and saves before it exits.
- A forced end of the app no longer leaves its background service holding your data, which kept Deban from opening again.
- While an ended meeting is still being processed, a note stays on screen, and quitting asks first.
- When a meeting ends, its recording is now written first. Before, it was written only after part of the summary had come back from the AI provider, so quitting while a slow model was still working lost the whole recording.
- A web meeting no longer ends when the computer is busy for more than five seconds: the page keeps the audio and waits about 30 seconds. If it has to give up, or desktop audio capture stops, the reason stays on screen instead of “Previous meeting archived”.
- The first meeting after installing or starting Deban no longer waits for the speech detector to load, which in the web app could end that meeting right away. It now loads while the speech model is being prepared.
- Erasing from Recently deleted now overwrites the data in the database file and also removes what follow-up meetings carried over, quoted excerpts and saved meeting briefs. A brief that another meeting also uses is kept. The first start of this version clears what earlier erasing left behind, where that can be told for certain, and rewrites the database, which can take a few minutes with a lot of history. Imported meetings now point at the right documents and meetings in their sources.
- Meetings erased for good before the upgrade may have left their automatically saved meeting brief (named 会议简介 with date and time) in the document library. Deban cannot tell for certain which briefs those are, so it keeps them; delete them yourself.
- Erasing a document no longer deletes the file of the same document uploaded again, and restoring a meeting brings back your commitments and missed alerts.
- Erasing now deletes recordings and document files in the current data folder only, also after the folder has been copied or moved. Before, it deleted them where they were first saved. If a file cannot be deleted, is outside the data folder or cannot be found, Deban says which one.
- **A backup made after moving or copying the data folder now contains the recordings and document files.** In 1.0.2 and earlier, if the data folder had been moved, or copied and the old one deleted, **Download .deban archive** left out every recording and original document file without saying so; transcripts, minutes and the text of documents were included. If you made a backup that way, export again with this version, while the files are still there. When a file is really gone, Deban now says how many were left out and which meetings they concern, at export and at import, and after an import it shows the numbers the archive lists and says when they do not match. Importing skips meetings that are already there, so importing a complete backup over an incomplete one does not add the recordings. This changes export and import only: in a moved data folder the app itself still cannot play those recordings or open those files.
- Nothing is sent to an AI provider before you have read the notice, including the check at start-up and “Test connection”.
- The speaker recognition model is downloaded only after you agree to speaker recognition.
- The AI notice also names the file names or titles of selected documents and what is taken from earlier meetings.
- When the interface language differs from the meeting language, alerts say in your language what is being asked, suggested replies show their meaning, and meeting summaries include your language. These are model-written; check them before relying on them.
- Those explanations are shown only when they are in your language. When the AI model leaves one out or answers in the meeting language, Deban asks it once more for a translation, which is one more request to your AI provider with that text, and leaves the line out if that does not work either. A meeting is saved with its summary first; missing translations are added a little later.
- The notice shown before text is sent to an AI provider also names decisions, to-dos and the questions you ask.
- Deban now tells the AI not to make up dates, numbers or promises in suggested replies, and to suggest a short holding reply when your answer is not known. This changes what is sent to the AI provider in every language.
- The status shown during a meeting now reads “In meeting” (会议中, 会議中) instead of wording that suggested people were being monitored.
- When the AI model is too slow or returns nothing, this is now said: the meeting screen notes once that an alert may be missing, a name-call card says the reply could not be generated instead of that none is needed, a failed connection check gives its reason, and AI settings warn about models that think for a long time.
- Reply points that the AI model sends as a list are shown as text. Before, they could appear as ['…', '…']. Alerts already saved are not changed.
- An AI answer with a missing or unexpected field no longer loses the alert, the summary, decisions, to-dos or a translation: the field is left out. A fault of the app while handling an alert is reported as that, not as a slow model.
- Before this version first changes data written by an earlier one, it keeps a copy of the database, settings, glossary and profile in `backups/before-1.0.3-<date>-<time>/` inside the data folder. With a lot of data, the first start takes several minutes; please do not close the app (the window says when it is copying or tidying your data). If the earlier database is already damaged, the copy is made byte for byte, as it is, Settings says so and Deban starts; what is damaged may still fail to open. If the meetings cannot be read at all, Deban does not open the database and says where the copy is. If the copy cannot be made, for example because the disk is full, Deban changes nothing and stops on a screen that says why, with **Retry** and **Open data folder**. The copy stays until you delete it (Settings → Data & backup → Delete backups). Erasing something from Recently deleted does not change the copy; the confirmation says when the copy still has it.
- 1.0.3 does not import data from the Deban released before November 2026. Those files stay where they are. macOS: `~/Library/Application Support/Deban` (App Store version: `~/Library/Containers/ai.deban.desktop/Data/Library/Application Support/Deban`). Windows: `%LOCALAPPDATA%\Deban`.
- On Windows the app now keeps its log in `%LOCALAPPDATA%\Deban-Desktop\logs`. The log earlier builds wrote to `%LOCALAPPDATA%\Deban\logs` is cleared at the first start, unless that folder also holds data of the Deban released before November 2026; then Deban leaves it alone, and you can delete it yourself.
- Settings shows the space used by database backups and can delete them. After you confirm once, only the two newest copies made before a database upgrade are kept.
- Text and Markdown files saved as UTF-8, UTF-16 with a byte order mark, Shift_JIS or GB18030 are read the same way on macOS and Windows. A file whose encoding cannot be told is not added; save it as UTF-8. If a file added earlier shows garbled characters, delete it and add it again.
- Western European, Traditional Chinese and Korean text files that are not UTF-8 are now asked to be saved as UTF-8 first. Very short files can still be read wrongly without a message.
- Text files in ISO-2022-JP, an older Japanese email encoding, are not detected: they are added with unreadable text and no message. Save them as UTF-8 first.

### Known issues

- macOS app: clicking a cited document on an alert card during a meeting still does nothing, because the card asks for a new window. The same citation in History opens inside the app.

## 1.0.2

- Fix missing topic summary cards during a meeting. The live view now shows all saved topics, including after reconnecting.
- Update PyAV to 18.1.1 to include upstream audio-decoding fixes.

## 1.0.1

- macOS and Windows: Confirming an input method candidate with Enter no longer submits the field.
- macOS: Restore Command shortcuts for cut, copy, paste, and select all.
- macOS: Closing the window keeps Deban running. Click its Dock icon to reopen the window, or press Command–Q to quit.

## 1.0.0

### Initial release

- Run Deban locally in a web browser or as a desktop app for Apple Silicon macOS and Windows x64. Desktop apps include the local backend.
- Capture meeting audio, optionally include the microphone, and transcribe English, Japanese and Chinese locally.
- Manage participants, identify speakers and correct transcript speaker assignments.
- Connect a supported AI provider to translate speech, receive meeting prompts, generate suggested replies and summaries, and ask questions about the current meeting.
- Add meeting context, reference materials and notes; review and search meeting history; and export transcripts.
- Store recordings and meeting data locally, import and export `.deban` backups, and recover deleted items for 30 days.
- Use the interface in English, Japanese, Simplified Chinese or Traditional Chinese.
- Set up microphone access on Windows, and view the app version, website and GitHub links in Settings.
