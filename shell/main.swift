// Aster — native macOS shell.
//
// A thin AppKit window hosting a WKWebView, plus supervision of the local
// Python engine. No Electron, no Rust: one small signed-able binary that
// starts the sidecar, waits for it to answer, and shows the UI.

import AppKit
import WebKit

let enginePort = 8765
let engineURL = URL(string: "http://127.0.0.1:\(enginePort)")!

// MARK: - Engine supervision

final class Engine {
    private var process: Process?
    private let root: URL

    init(root: URL) { self.root = root }

    /// Python interpreter inside the bundled virtualenv.
    private var python: URL { root.appendingPathComponent(".venv/bin/python") }
    private var backend: URL { root.appendingPathComponent("backend") }

    func alreadyRunning(completion: @escaping (Bool) -> Void) {
        var request = URLRequest(url: engineURL.appendingPathComponent("v1/health"))
        request.timeoutInterval = 1.5
        URLSession.shared.dataTask(with: request) { data, _, _ in
            completion(data != nil)
        }.resume()
    }

    func start() throws {
        guard FileManager.default.fileExists(atPath: python.path) else {
            throw NSError(domain: "Aster", code: 1, userInfo: [
                NSLocalizedDescriptionKey:
                    "The Aster engine is missing.\n\nExpected a virtualenv at:\n\(python.path)",
            ])
        }
        let task = Process()
        task.executableURL = python
        task.arguments = [
            "-m", "uvicorn", "aster.main:app",
            "--app-dir", backend.path,
            "--host", "127.0.0.1", "--port", String(enginePort),
        ]
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        task.environment = environment

        let logURL = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/Aster.log")
        try? FileManager.default.createDirectory(
            at: logURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: logURL.path) {
            FileManager.default.createFile(atPath: logURL.path, contents: nil)
        }
        if let handle = try? FileHandle(forWritingTo: logURL) {
            handle.seekToEndOfFile()
            task.standardOutput = handle
            task.standardError = handle
        }
        try task.run()
        process = task
    }

    /// Poll /v1/health until the engine answers or we give up.
    func waitUntilReady(attempts: Int = 90, onReady: @escaping (Bool) -> Void) {
        var remaining = attempts
        func poll() {
            var request = URLRequest(url: engineURL.appendingPathComponent("v1/health"))
            request.timeoutInterval = 1.5
            URLSession.shared.dataTask(with: request) { data, _, _ in
                if data != nil {
                    DispatchQueue.main.async { onReady(true) }
                    return
                }
                remaining -= 1
                if remaining <= 0 {
                    DispatchQueue.main.async { onReady(false) }
                } else {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5, execute: poll)
                }
            }.resume()
        }
        poll()
    }

    func stop() {
        process?.terminate()
        process = nil
    }
}

// MARK: - Web view

final class WebController: NSObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = true
        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        webView.setValue(false, forKey: "drawsBackground")
        if webView.responds(to: Selector(("setInspectable:"))) {
            webView.setValue(true, forKey: "inspectable")
        }
    }

    func load() { webView.load(URLRequest(url: engineURL)) }

    /// Keep the app itself on localhost; send anything external to the browser.
    func webView(_ webView: WKWebView,
                 decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel); return
        }
        if url.host == "127.0.0.1" || url.host == "localhost" || url.scheme == "about" {
            decisionHandler(.allow)
        } else {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
        }
    }

    func webView(_ webView: WKWebView,
                 createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    /// WKWebView delegates `<input type="file">` to the embedding app. Without
    /// this callback, file inputs do not open a picker in the native shell.
    func webView(_ webView: WKWebView,
                 runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canCreateDirectories = false
        panel.prompt = "Choose"

        panel.begin { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }
}

// MARK: - App

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private let controller = WebController()
    private var engine: Engine!
    private var splash: NSView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let root = Self.projectRoot()
        engine = Engine(root: root)

        buildWindow()
        buildMenu()

        engine.alreadyRunning { running in
            if !running {
                do { try self.engine.start() } catch {
                    DispatchQueue.main.async { self.fail(error.localizedDescription) }
                    return
                }
            }
            self.engine.waitUntilReady { ready in
                if ready {
                    self.splash.isHidden = true
                    self.controller.load()
                } else {
                    self.fail("The Aster engine did not start.\n\nSee ~/Library/Logs/Aster.log")
                }
            }
        }
    }

    /// Resolve the project root whether running from Aster.app or from source.
    static func projectRoot() -> URL {
        if let override = ProcessInfo.processInfo.environment["ASTER_ROOT"] {
            return URL(fileURLWithPath: override)
        }
        let bundle = Bundle.main.bundleURL
        // Aster.app/Contents/Resources/app  -> bundled layout
        let bundled = bundle.appendingPathComponent("Contents/Resources/app")
        if FileManager.default.fileExists(atPath: bundled.appendingPathComponent(".venv").path) {
            return bundled
        }
        // Aster.app sitting next to the project (development build)
        return bundle.deletingLastPathComponent()
    }

    private func buildWindow() {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 780),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false)
        window.title = "Aster"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.minSize = NSSize(width: 860, height: 560)
        window.setFrameAutosaveName("AsterMainWindow")
        window.isReleasedWhenClosed = false

        // Vibrant background so the translucent sidebar reads as native.
        let vibrancy = NSVisualEffectView()
        vibrancy.material = .underWindowBackground
        vibrancy.blendingMode = .behindWindow
        vibrancy.state = .active
        vibrancy.autoresizingMask = [.width, .height]
        vibrancy.frame = window.contentView!.bounds
        window.contentView = vibrancy

        controller.webView.frame = vibrancy.bounds
        controller.webView.autoresizingMask = [.width, .height]
        vibrancy.addSubview(controller.webView)

        splash = Self.makeSplash(frame: vibrancy.bounds)
        splash.autoresizingMask = [.width, .height]
        vibrancy.addSubview(splash)

        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private static func makeSplash(frame: NSRect) -> NSView {
        let view = NSView(frame: frame)
        let label = NSTextField(labelWithString: "Starting Aster…")
        label.font = .systemFont(ofSize: 13, weight: .medium)
        label.textColor = .secondaryLabelColor
        label.alignment = .center
        label.frame = NSRect(x: 0, y: frame.height / 2 - 10, width: frame.width, height: 20)
        label.autoresizingMask = [.width, .minYMargin, .maxYMargin]
        view.addSubview(label)
        return view
    }

    private func fail(_ message: String) {
        splash.isHidden = true
        let alert = NSAlert()
        alert.messageText = "Aster could not start"
        alert.informativeText = message
        alert.alertStyle = .critical
        alert.addButton(withTitle: "Quit")
        alert.runModal()
        NSApp.terminate(nil)
    }

    private func buildMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Aster", action: #selector(about), keyEquivalent: "")
            .target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Reload", action: #selector(reload), keyEquivalent: "r").target = self
        appMenu.addItem(withTitle: "Open Data Folder", action: #selector(openData), keyEquivalent: "")
            .target = self
        appMenu.addItem(withTitle: "Open Engine Log", action: #selector(openLog), keyEquivalent: "")
            .target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide Aster", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit Aster", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)

        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Zoom", action: #selector(NSWindow.zoom(_:)), keyEquivalent: "")
        windowItem.submenu = windowMenu
        mainMenu.addItem(windowItem)

        NSApp.mainMenu = mainMenu
        NSApp.windowsMenu = windowMenu
    }

    @objc private func reload() { controller.webView.reload() }

    @objc private func about() {
        let alert = NSAlert()
        alert.messageText = "Aster"
        alert.informativeText = "Your personal AI, running entirely on this Mac.\n\nLocal MLX inference · local memory · local documents."
        alert.runModal()
    }

    @objc private func openData() {
        let path = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Aster")
        NSWorkspace.shared.open(path)
    }

    @objc private func openLog() {
        let path = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/Aster.log")
        NSWorkspace.shared.open(path)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) { engine.stop() }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
