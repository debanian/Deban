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
    var report: (_ message: String, _ window: NSWindow?) -> Void = FilePanels.alert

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
        let window = download.webView?.window
        if let status = (response as? HTTPURLResponse)?.statusCode, !(200..<300).contains(status) {
            completionHandler(nil)
            report("\(suggestedFilename): HTTP \(status)", window)
            return
        }
        chooseDestination(suggestedFilename, window) { chosen in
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
                self.report(error.localizedDescription, window)
            }
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = unfinished.removeValue(forKey: ObjectIdentifier(download)) else { return }
        do {
            if FileManager.default.fileExists(atPath: file.chosen.path) {
                _ = try FileManager.default.replaceItemAt(file.chosen, withItemAt: file.partial)
            } else {
                try FileManager.default.moveItem(at: file.partial, to: file.chosen)
            }
        } catch {
            report(error.localizedDescription, download.webView?.window)
        }
        discard(file.partial)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        // Not listed: the user cancelled, or the reason has been given already.
        guard let file = unfinished.removeValue(forKey: ObjectIdentifier(download)) else { return }
        discard(file.partial)
        report(error.localizedDescription, download.webView?.window)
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

    static func alert(_ message: String, _ window: NSWindow?) {
        let alert = NSAlert()
        alert.messageText = "The file could not be saved."
        alert.informativeText = message
        if let window { alert.beginSheetModal(for: window) } else { alert.runModal() }
    }
}
