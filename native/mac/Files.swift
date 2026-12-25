import AppKit
import WebKit

/// Saving and choosing files. WKWebView does neither unless the app does it: a
/// download link showed the file in place of the app, and a file button did nothing.
///
/// Nothing here looks at an address. A link marked as a download and a response
/// sent as an attachment are files to keep, wherever they come from.
final class FilePanels: NSObject, WKUIDelegate, WKDownloadDelegate {
    typealias Destination = (_ suggestedName: String, _ window: NSWindow?, _ answer: @escaping (URL?) -> Void) -> Void
    typealias Selection = (_ multiple: Bool, _ folders: Bool, _ window: NSWindow?, _ answer: @escaping ([URL]?) -> Void) -> Void

    // What is put to the user. The check in tests/mac answers these itself.
    var chooseDestination: Destination = FilePanels.savePanel
    var chooseFiles: Selection = FilePanels.openPanel
    var report: (_ title: String, _ detail: String, _ window: NSWindow?) -> Void = FilePanels.alert

    // What can go wrong, said in the interface's language: a title, then one line each.
    private enum Failure: Int { case fetch = 1, folder, write }
    private static let wording = [
        "en": ["The file was not saved", "This file could not be fetched. Please try again.", "A folder with this name is already there. Choose another name.", "It could not be written there. Check the free space, or choose another place."],
        "ja": ["ファイルは保存されませんでした", "このファイルを取得できませんでした。もう一度お試しください。", "同じ名前のフォルダがあります。別の名前で保存してください。", "その場所に書き込めませんでした。空き容量を確認するか、別の場所を選んでください。"],
        "zh": ["文件没有保存", "没能取到这个文件，请再试一次。", "那里已经有一个同名的文件夹，请换一个名字。", "没能写到那个位置。请检查剩余空间，或换一个位置。"],
        "zh-Hant": ["檔案沒有儲存", "沒能取得這個檔案，請再試一次。", "那裡已經有同名的資料夾，請換一個名稱。", "沒能寫到那個位置。請檢查剩餘空間，或換一個位置。"],
    ]

    private var unfinished: [ObjectIdentifier: (partial: URL, chosen: URL)] = [:]

    static func policy(for action: WKNavigationAction) -> WKNavigationActionPolicy {
        action.shouldPerformDownload ? .download : .allow
    }

    static func policy(for response: WKNavigationResponse) -> WKNavigationResponsePolicy {
        let disposition = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")
        let attachment = disposition?.lowercased().hasPrefix("attachment") ?? false
        return attachment || !response.canShowMIMEType ? .download : .allow
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        chooseFiles(parameters.allowsMultipleSelection, parameters.allowsDirectories, webView.window, completionHandler)
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        if let status = (response as? HTTPURLResponse)?.statusCode, !(200..<300).contains(status) {
            completionHandler(nil)
            fail(.fetch, "", download.webView)  // the name made up for an error page means nothing
            return
        }
        chooseDestination(suggestedFilename, download.webView?.window) { chosen in
            guard let chosen else { completionHandler(nil); return }
            do {
                // WebKit does not write over a file, and a file being replaced, such as an
                // older backup, must survive a download that fails: write elsewhere first.
                let folder = try FileManager.default.url(for: .itemReplacementDirectory, in: .userDomainMask,
                                                         appropriateFor: chosen, create: true)
                let partial = folder.appendingPathComponent(chosen.lastPathComponent)
                self.unfinished[ObjectIdentifier(download)] = (partial, chosen)
                completionHandler(partial)
            } catch {
                completionHandler(nil)
                self.fail(.write, chosen.lastPathComponent, download.webView)
            }
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = unfinished.removeValue(forKey: ObjectIdentifier(download)) else { return }
        var folder: ObjCBool = false
        let exists = FileManager.default.fileExists(atPath: file.chosen.path, isDirectory: &folder)
        do {
            if folder.boolValue {  // replacing it would delete everything in it
                fail(.folder, file.chosen.lastPathComponent, download.webView)
            } else if exists {
                _ = try FileManager.default.replaceItemAt(file.chosen, withItemAt: file.partial)
            } else {
                try FileManager.default.moveItem(at: file.partial, to: file.chosen)
            }
        } catch {
            fail(.write, file.chosen.lastPathComponent, download.webView)
        }
        discard(file.partial)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        // Not listed: the user cancelled, or the reason has been given already.
        guard let file = unfinished.removeValue(forKey: ObjectIdentifier(download)) else { return }
        discard(file.partial)
        fail(.fetch, file.chosen.lastPathComponent, download.webView)
    }

    /// The language the interface shows, chosen as ui/src/i18n.js chooses it.
    static func language(_ tag: String) -> String {
        let tag = tag.lowercased()
        if tag.hasPrefix("ja") { return "ja" }
        if tag.hasPrefix("zh") { return ["hant", "tw", "hk", "mo"].contains(where: tag.contains) ? "zh-Hant" : "zh" }
        return "en"
    }

    private func fail(_ failure: Failure, _ name: String, _ webView: WKWebView?) {
        let choice = "localStorage.getItem('mc_ui') || navigator.languages.find((t) => /^(ja|zh|en)/i.test(t)) || 'en'"
        let tell = { (tag: Any?) in
            let words = Self.wording[Self.language(tag as? String ?? "en")]!
            self.report(words[0], (name.isEmpty ? "" : "\(name)\n") + words[failure.rawValue], webView?.window)
        }
        if let webView { webView.evaluateJavaScript(choice) { value, _ in tell(value) } } else { tell(nil) }
    }

    private func discard(_ partial: URL) {
        try? FileManager.default.removeItem(at: partial.deletingLastPathComponent())
    }

    static func savePanel(_ suggestedName: String, _ window: NSWindow?, _ answer: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedName
        panel.canCreateDirectories = true
        panel.isExtensionHidden = false
        present(panel, window) { answer($0 == .OK ? panel.url : nil) }
    }

    static func openPanel(_ multiple: Bool, _ folders: Bool, _ window: NSWindow?, _ answer: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = multiple
        panel.canChooseDirectories = folders
        present(panel, window) { answer($0 == .OK ? panel.urls : nil) }
    }

    private static func present(_ panel: NSSavePanel, _ window: NSWindow?,
                                _ done: @escaping (NSApplication.ModalResponse) -> Void) {
        if let window { panel.beginSheetModal(for: window, completionHandler: done) } else { done(panel.runModal()) }
    }

    static func alert(_ title: String, _ detail: String, _ window: NSWindow?) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        if let window { alert.beginSheetModal(for: window) } else { alert.runModal() }
    }
}
