// Built by tests/test_mac_menu.py together with the app's own installMainMenu().
// Presses the Command shortcuts through that menu and prints what arrived.
// The clipboard is never read or written.
import AppKit
import WebKit

final class Recorder: NSView {
    var received: [String] = []
    override var acceptsFirstResponder: Bool { true }
    @objc func cut(_ sender: Any?) { received.append("cut") }
    @objc func copy(_ sender: Any?) { received.append("copy") }
    @objc func paste(_ sender: Any?) { received.append("paste") }
    @objc override func selectAll(_ sender: Any?) { received.append("selectAll") }
}

func press(_ key: String, in window: NSWindow) -> Bool {
    guard let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: .command,
                                       timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                                       context: nil, characters: key, charactersIgnoringModifiers: key,
                                       isARepeat: false, keyCode: 0) else { return false }
    return NSApp.mainMenu?.performKeyEquivalent(with: event) ?? false
}

func finish(_ result: [String: Any]) -> Never {
    print(String(data: try! JSONSerialization.data(withJSONObject: result, options: [.sortedKeys]), encoding: .utf8)!)
    exit(0)
}

final class Check: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    var window: NSWindow!
    var webview: WKWebView!
    var recorded: [String] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMainMenu()
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 200, height: 80), styleMask: [.titled, .closable],
                          backing: .buffered, defer: false)
        let recorder = Recorder(frame: NSRect(x: 0, y: 0, width: 200, height: 80))
        window.contentView = recorder
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            self.window.makeFirstResponder(recorder)
            for key in ["x", "c", "v", "a"] { _ = press(key, in: self.window) }
            self.recorded = recorder.received
            self.webview = WKWebView(frame: NSRect(x: 0, y: 0, width: 200, height: 80))
            self.webview.navigationDelegate = self
            self.window.contentView = self.webview
            self.webview.loadHTMLString("<input id=f value=abcdef>", baseURL: nil)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        window.makeFirstResponder(webView)
        webView.evaluateJavaScript("f.focus(); f.setSelectionRange(0, 0)") { _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                _ = press("a", in: self.window)
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                    webView.evaluateJavaScript("[f.selectionStart, f.selectionEnd]") { selection, _ in
                        finish(["actions": self.recorded, "selected in the page": selection ?? [],
                                "key window": self.window.isKeyWindow])
                    }
                }
            }
        }
    }
}

let application = NSApplication.shared
let check = Check()
application.delegate = check
application.setActivationPolicy(.accessory)
DispatchQueue.main.asyncAfter(deadline: .now() + 60) { exit(2) }
application.run()
