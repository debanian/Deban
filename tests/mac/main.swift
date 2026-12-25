// Drives native/mac/Files.swift in a real WKWebView against the local server of
// tests/test_mac_files.py. The two panels are answered here; the app shows them.
// Arguments: page address, folder to save into, file to choose.
import AppKit
import WebKit

let page = URL(string: CommandLine.arguments[1])!
let folder = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let input = URL(fileURLWithPath: CommandLine.arguments[3])

/// The part of the app's navigation delegate that concerns files.
final class Shell: NSObject, WKNavigationDelegate {
    let files = FilePanels()
    var loaded = false
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { loaded = true }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(FilePanels.policy(for: navigationAction))
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(FilePanels.policy(for: navigationResponse))
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = files
    }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = files
    }
}

var asked: [String] = []
var reports: [[String]] = []
var cancel = false

let application = NSApplication.shared
application.setActivationPolicy(.prohibited)

Task { @MainActor in
    let shell = Shell()
    shell.files.chooseDestination = { name, _, answer in
        asked.append(name)
        answer(cancel ? nil : folder.appendingPathComponent(name))
    }
    shell.files.chooseFiles = { _, _, _, answer in answer([input]) }
    shell.files.report = { title, detail, _ in reports.append([title, detail]) }
    let configuration = WKWebViewConfiguration()
    configuration.websiteDataStore = .nonPersistent()
    let webView = WKWebView(frame: NSRect(x: 0, y: 0, width: 800, height: 600), configuration: configuration)
    webView.navigationDelegate = shell
    webView.uiDelegate = shell.files

    func wait(_ what: String, _ done: () -> Bool) async {
        for _ in 0..<200 where !done() { try? await Task.sleep(nanoseconds: 50_000_000) }
        if !done() { print("timed out waiting for \(what)"); exit(1) }
    }
    func js(_ code: String) async -> Any? {
        try? await webView.callAsyncJavaScript(code, arguments: [:], in: nil, contentWorld: .page)
    }
    func text(_ name: String) -> String {
        (try? String(contentsOf: folder.appendingPathComponent(name), encoding: .utf8)) ?? "(no file)"
    }
    func click(_ id: String) async { _ = await js("document.getElementById('\(id)').click()") }
    var result: [String: Any] = [:]

    webView.load(URLRequest(url: page))
    await wait("the page") { shell.loaded }

    await click("marked")  // <a download>
    await wait("the marked link") { text("会議 notes.md") == "first\n" }
    result["marked"] = text("会議 notes.md")

    // Made and clicked by script, as "Export everything" does.
    _ = await js("const a = document.createElement('a'); a.href = '/zip'; a.download = 'all.deban'; document.body.appendChild(a); a.click(); a.remove()")
    await wait("the scripted link") { text("all.deban") == "archive" }
    result["scripted"] = text("all.deban")

    await click("plain")  // no download attribute, sent as an attachment
    await wait("the unmarked link") { text("plain.srt") == "subtitles" }
    result["unmarked"] = text("plain.srt")

    await click("changed")  // the same name again, over the file saved first
    await wait("the replacement") { text("会議 notes.md") == "second\n" }
    result["replaced"] = text("会議 notes.md")

    cancel = true
    let before = asked.count
    await click("marked")
    await wait("the cancelled question") { asked.count > before }
    try? await Task.sleep(nanoseconds: 1_000_000_000)
    result["after cancel"] = text("会議 notes.md")
    cancel = false

    await click("broken")  // the connection drops half way through
    await wait("the broken download") { reports.count == 1 }
    result["after a broken download"] = text("会議 notes.md")

    await click("missing")  // the server has no such file
    await wait("the missing file") { reports.count == 2 }

    let inside = folder.appendingPathComponent("予算.txt/keep.txt")  // a folder where the file would go
    try? FileManager.default.createDirectory(at: inside.deletingLastPathComponent(), withIntermediateDirectories: true)
    try? "keep me".write(to: inside, atomically: true, encoding: .utf8)
    await click("folder")
    await wait("the folder in the way") { reports.count == 3 }
    result["folder"] = (try? String(contentsOf: inside, encoding: .utf8)) ?? "(folder gone)"

    // The same failure in each interface language, as the interface stores its choice.
    for language in ["en", "ja", "zh", "zh-Hant"] {
        _ = await js("localStorage.setItem('mc_ui', '\(language)')")
        let count = reports.count
        await click("missing")
        await wait("the message in \(language)") { reports.count > count }
    }
    result["tags"] = ["ja-JP", "zh-Hans-CN", "zh-TW", "zh-Hant-HK", "en-US", "fr-FR"].map(FilePanels.language)

    await click("chooser")
    var chosen = ""
    for _ in 0..<200 where chosen.isEmpty {
        try? await Task.sleep(nanoseconds: 50_000_000)
        chosen = await js("return window.chosen || ''") as? String ?? ""
    }
    result["chosen"] = chosen

    result["asked"] = asked
    result["reports"] = reports
    result["shown in a frame"] = await js("return document.getElementById('frame').contentDocument.body.innerText") as? String ?? ""
    result["still on the page"] = await js("return !!document.getElementById('marked')") as? Bool ?? false
    result["files"] = ((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []).sorted()
    print(String(data: try! JSONSerialization.data(withJSONObject: result, options: [.sortedKeys]), encoding: .utf8)!)
    exit(0)
}

application.run()
