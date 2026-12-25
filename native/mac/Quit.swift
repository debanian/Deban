import AppKit
import WebKit

/// Quitting waits for the service to write what it holds only in memory. Quit from
/// the menu, ⌘Q, logging out, restarting and shutting down all come this way.
///
/// The app keeps a pipe open to the service. A line on it asks the service to save
/// and exit; the pipe closing, when the app is gone by any other road, does the same.
/// The service is never killed.
final class QuitAfterSaving {
    private let service: Process
    private let line = Pipe()
    private let statusKey: String  // reads only what decides the question
    private var quitting = false
    private var answered = false
    /// A service that never finishes must not hold up logging out for ever.
    static let patience: TimeInterval = 300
    private var panel: NSPanel?

    // What is put to the user. A check can answer these itself.
    var confirm: (_ words: [String], _ answer: @escaping (Bool) -> Void) -> Void = QuitAfterSaving.ask
    var reply: (Bool) -> Void = { NSApp.reply(toApplicationShouldTerminate: $0) }

    // Still working: the question, what happens if you quit, quit, cancel. Then: saving,
    // and what is added to the question when another meeting is running.
    static let wording = [
        "en": ["The meeting is still being processed", "If you quit now, the recording and transcript are kept. The summary will be made the next time Deban opens.", "Quit", "Cancel", "Saving the recording…", "The meeting now in progress will also end."],
        "ja": ["会議の処理がまだ終わっていません", "今終了しても、録音と文字起こしは保存されます。要約は次に Deban を開いたときに作成します。", "終了", "キャンセル", "録音を保存しています…", "現在進行中の会議も終了します。"],
        "zh": ["会议还在整理", "现在退出，录音和转写会保留；总结在下次打开 Deban 时补做。", "退出", "取消", "正在保存录音…", "正在开的这场会也会结束。"],
        "zh-Hant": ["會議還在整理", "現在結束，錄音和逐字稿會保留；摘要在下次開啟 Deban 時補做。", "結束", "取消", "正在儲存錄音…", "正在開的這場會議也會結束。"],
    ]

    /// Call before the process starts: it gives the service its end of the pipe.
    init(service: Process, environment: inout [String: String], statusKey: String) {
        self.statusKey = statusKey
        self.service = service
        service.standardInput = line
        environment["MC_PARENT_PIPE"] = "1"
        _ = fcntl(line.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
    }

    /// Call once the process has started: the lines it reads before anything else.
    /// The pipe stays open afterwards.
    func send(_ lines: [String]) throws {
        try line.fileHandleForWriting.write(contentsOf: Data(lines.map { $0 + "\n" }.joined().utf8))
    }

    func shouldTerminate(port: UInt16) -> NSApplication.TerminateReply {
        if quitting { return .terminateLater }
        guard service.isRunning else { return .terminateNow }
        quitting = true
        status(port) { [weak self] archiving, inMeeting, language in
            guard let self else { return }
            var words = Self.wording[FilePanels.language(language)]!
            guard archiving else { self.save(words[4]); return }
            if inMeeting { words[1] += "\n" + words[5] }
            self.confirm(words) { quit in
                if quit { self.save(words[4]) } else { self.quitting = false; self.reply(false) }
            }
        }
        return .terminateLater
    }

    private func status(_ port: UInt16, _ answer: @escaping (_ archiving: Bool, _ inMeeting: Bool, _ language: String) -> Void) {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/shell/status")!)
        request.timeoutInterval = 2
        request.setValue("Deban-Shell \(statusKey)", forHTTPHeaderField: "Authorization")
        URLSession.shared.dataTask(with: request) { data, _, _ in
            let fields = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
            let chosen = fields["ui_lang"] as? String
            let language = (chosen?.isEmpty == false ? chosen : nil) ?? Locale.preferredLanguages.first ?? "en"
            let archiving = !((fields["archiving"] as? [Any]) ?? []).isEmpty
            let inMeeting = ["recording", "paused"].contains(fields["state"] as? String ?? "")
            Self.onMain { answer(archiving, inMeeting, language) }
        }.resume()
    }

    private func save(_ saving: String) {
        // Only said when there is something to wait for.
        Self.after(0.7) { [weak self] in
            guard let self, self.service.isRunning, !self.answered else { return }
            self.show(saving)
        }
        try? line.fileHandleForWriting.write(contentsOf: Data("quit\n".utf8))
        DispatchQueue.global(qos: .userInitiated).async { [service, weak self] in
            service.waitUntilExit()
            Self.onMain { self?.leave() }
        }
        Self.after(Self.patience) { [weak self] in self?.leave() }
    }

    private func leave() {
        if answered { return }
        answered = true
        reply(true)
    }

    // Not the main dispatch queue: a quit asked for from a block on that queue would
    // wait for blocks that cannot run until it returns.
    static func onMain(_ block: @escaping () -> Void) {
        CFRunLoopPerformBlock(CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue, block)
        CFRunLoopWakeUp(CFRunLoopGetMain())
    }

    private static func after(_ seconds: TimeInterval, _ block: @escaping () -> Void) {
        onMain { RunLoop.main.add(Timer(timeInterval: seconds, repeats: false) { _ in block() }, forMode: .common) }
    }

    private func show(_ text: String) {
        let panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 320, height: 90), styleMask: [.titled],
                            backing: .buffered, defer: false)
        panel.title = "Deban"
        let spinner = NSProgressIndicator(frame: NSRect(x: 24, y: 33, width: 24, height: 24))
        spinner.style = .spinning
        spinner.startAnimation(nil)
        let label = NSTextField(wrappingLabelWithString: text)
        label.frame = NSRect(x: 60, y: 27, width: 240, height: 36)
        panel.contentView?.addSubview(spinner)
        panel.contentView?.addSubview(label)
        panel.center()
        panel.level = .floating
        panel.makeKeyAndOrderFront(nil)
        self.panel = panel
    }

    static func ask(_ words: [String], _ answer: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = words[0]
        alert.informativeText = words[1]
        alert.addButton(withTitle: words[2])
        alert.addButton(withTitle: words[3])
        NSApp.activate(ignoringOtherApps: true)
        answer(alert.runModal() == .alertFirstButtonReturn)
    }
}
