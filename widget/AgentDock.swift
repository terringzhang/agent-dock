// Agent Dock 桌面挂件：把 http://127.0.0.1:8765/?widget 放进一个无边框、置顶、点击穿透的小窗。
// - 拖顶部「AGENTS」移动；松手时靠近屏幕左/右边就吸附上去
// - 吸附在边上、没有信息流、鼠标也不在上面 → 几秒后滑出屏幕，只留一条细边
// - 鼠标碰到那条边，或者有纸飞机要飞 → 滑回来
// - 后端没开就自己拉起 server.py；菜单栏有个小图标可以打开完整面板、换边、退出
import Cocoa
import WebKit
import ServiceManagement

let PORT = 8765
let WIN_W: CGFloat = 380          // 窗口宽：竖栏 + 给纸飞机弧线、悬停卡片和气泡留的透明区域
let DOCK_EDGE: CGFloat = 76       // 页面里竖栏外沿到窗口边的距离（8 边距 + 68 宽）
let PEEK: CGFloat = 5             // 隐藏时露出来的宽度
let SNAP: CGFloat = 40            // 离屏幕边多近算「靠边」
let IDLE: TimeInterval = 6        // 静默多久后隐藏

final class Panel: NSPanel {
    override var canBecomeKey: Bool { true }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var panel: Panel!
    var web: WKWebView!
    var statusItem: NSStatusItem!
    var server: Process?
    var timer: Timer?
    var dragMonitor: Any?
    var dragOffset = NSPoint.zero

    let defaults = UserDefaults.standard
    var side: String { get { defaults.string(forKey: "side") ?? "left" } set { defaults.set(newValue, forKey: "side") } }
    var docked: Bool { get { defaults.object(forKey: "docked") as? Bool ?? true } set { defaults.set(newValue, forKey: "docked") } }
    var autoHide: Bool { get { defaults.object(forKey: "autoHide") as? Bool ?? true } set { defaults.set(newValue, forKey: "autoHide") } }

    var hidden = false
    var dragging = false
    var lastActivity = Date()
    var activityUntil = Date()
    var contentH: CGFloat = 330

    var dockDir: String {
        Bundle.main.object(forInfoDictionaryKey: "AgentDockDir") as? String
            ?? (Bundle.main.bundlePath as NSString).deletingLastPathComponent
    }

    // MARK: lifecycle
    func applicationDidFinishLaunching(_ n: Notification) {
        NSApp.setActivationPolicy(.accessory)
        buildPanel()
        buildMenu()
        ensureServer { [weak self] in self?.loadPage() }
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 30, repeats: true) { [weak self] _ in self?.tick() }
        RunLoop.main.add(timer!, forMode: .common)
        // 调试：AgentDock --snapshot /path.png 会在 5 秒后把挂件画面存成 PNG（不需要录屏权限）
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--snapshot"), i + 1 < args.count {
            let out = args[i + 1]
            DispatchQueue.main.asyncAfter(deadline: .now() + 5) { [weak self] in
                self?.web.takeSnapshot(with: nil) { img, _ in
                    if let img = img, let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
                       let png = rep.representation(using: .png, properties: [:]) {
                        try? png.write(to: URL(fileURLWithPath: out))
                    }
                }
            }
        }
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            self?.place(animated: false)
        }
    }

    func applicationWillTerminate(_ n: Notification) {
        server?.terminate()
    }

    // MARK: window
    func buildPanel() {
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "dock")
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: WIN_W, height: contentH), configuration: cfg)
        web.setValue(false, forKey: "drawsBackground")
        web.navigationDelegate = self
        web.autoresizingMask = [.width, .height]

        panel = Panel(contentRect: NSRect(x: 0, y: 0, width: WIN_W, height: contentH),
                      styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        panel.hidesOnDeactivate = false
        panel.isMovable = false
        panel.acceptsMouseMovedEvents = true
        panel.contentView = web
        place(animated: false)
        panel.orderFrontRegardless()
    }

    var screen: NSScreen { panel?.screen ?? NSScreen.main ?? NSScreen.screens[0] }

    func x(hidden h: Bool) -> CGFloat {
        let f = screen.frame
        if side == "right" { return h ? f.maxX - WIN_W + (DOCK_EDGE - PEEK) : f.maxX - WIN_W }
        return h ? f.minX - (DOCK_EDGE - PEEK) : f.minX
    }

    func clampY(_ y: CGFloat) -> CGFloat {
        let v = screen.visibleFrame
        return min(max(y, v.minY), v.maxY - contentH)
    }

    func place(animated: Bool) {
        let savedY = defaults.object(forKey: "y") as? CGFloat
        let y = clampY(panel.frame.height > 10 && panel.frame.origin.y != 0 ? panel.frame.origin.y
                       : (savedY ?? screen.visibleFrame.midY - contentH / 2))
        let xx = docked ? x(hidden: hidden) : panel.frame.origin.x
        setFrame(NSRect(x: xx, y: y, width: WIN_W, height: contentH), animated: animated)
    }

    func setFrame(_ r: NSRect, animated: Bool) {
        if animated {
            NSAnimationContext.runAnimationGroup { ctx in
                ctx.duration = 0.22
                ctx.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                panel.animator().setFrame(r, display: true)
            }
        } else {
            panel.setFrame(r, display: true)
        }
    }

    func show() {
        guard hidden else { return }
        hidden = false
        lastActivity = Date()
        place(animated: true)
    }

    func hide() {
        guard !hidden, docked else { return }
        hidden = true
        place(animated: true)
    }

    // 竖栏在屏幕上的矩形（只有这块接鼠标，其他透明区域点击穿透）
    var dockRect: NSRect {
        let f = panel.frame
        let x0 = side == "right" ? f.maxX - DOCK_EDGE : f.minX + 8
        return NSRect(x: x0, y: f.minY + 8, width: DOCK_EDGE - 8, height: max(0, f.height - 16))
    }

    func tick() {
        guard panel != nil else { return }
        let m = NSEvent.mouseLocation
        let now = Date()
        if dragging { panel.ignoresMouseEvents = false; return }

        let over = !hidden && dockRect.contains(m)
        panel.ignoresMouseEvents = !over
        if over {
            lastActivity = now
            if !panel.isKeyWindow { panel.makeKey() }    // 让悬停卡片在不抢焦点的情况下也能出来
        }

        if hidden {
            let f = screen.frame, pf = panel.frame
            let atEdge = side == "right" ? m.x >= f.maxX - 2 : m.x <= f.minX + 1
            if atEdge && m.y >= pf.minY && m.y <= pf.maxY { show() }
            return
        }
        if docked && autoHide && !over && now > lastActivity.addingTimeInterval(IDLE) && now > activityUntil {
            hide()
        }
    }

    // MARK: page <-> native
    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let d = message.body as? [String: Any], let type = d["type"] as? String else { return }
        switch type {
        case "activity":
            let ms = (d["ms"] as? Double) ?? 6000
            activityUntil = max(activityUntil, Date().addingTimeInterval(ms / 1000))
            show()
        case "size":
            if let h = d["h"] as? Double, abs(CGFloat(h) - contentH) > 1 {
                contentH = max(120, CGFloat(h))
                place(animated: false)
            }
        case "dragStart":
            startDrag()
        case "open":
            NSWorkspace.shared.open(URL(string: "http://127.0.0.1:\(PORT)/")!)
        default: break
        }
    }

    func startDrag() {
        dragging = true
        hidden = false
        let m = NSEvent.mouseLocation
        dragOffset = NSPoint(x: m.x - panel.frame.minX, y: m.y - panel.frame.minY)
        dragMonitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDragged, .leftMouseUp]) { [weak self] e in
            guard let self = self else { return e }
            let p = NSEvent.mouseLocation
            if e.type == .leftMouseDragged {
                self.panel.setFrameOrigin(NSPoint(x: p.x - self.dragOffset.x, y: p.y - self.dragOffset.y))
            } else {
                self.endDrag()
            }
            return e
        }
    }

    func endDrag() {
        if let mon = dragMonitor { NSEvent.removeMonitor(mon) }
        dragMonitor = nil
        dragging = false
        let f = panel.frame, s = screen.frame
        let dockMinX = side == "right" ? f.maxX - DOCK_EDGE : f.minX + 8
        let dockMaxX = dockMinX + (DOCK_EDGE - 8)
        if dockMinX <= s.minX + SNAP {
            setSide("left"); docked = true
        } else if dockMaxX >= s.maxX - SNAP {
            setSide("right"); docked = true
        } else {
            docked = false
        }
        defaults.set(clampY(f.minY), forKey: "y")
        lastActivity = Date()
        place(animated: true)
        refreshMenu()
    }

    func setSide(_ s: String) {
        side = s
        web.evaluateJavaScript("window.agentDockSetSide && agentDockSetSide('\(s)')")
    }

    // MARK: server + page
    func ping(_ done: @escaping (Bool) -> Void) {
        var req = URLRequest(url: URL(string: "http://127.0.0.1:\(PORT)/api/info")!)
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            DispatchQueue.main.async { done(ok) }
        }.resume()
    }

    func ensureServer(then: @escaping () -> Void) {
        ping { [weak self] ok in
            guard let self = self else { return }
            if ok { then(); return }
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            p.arguments = [(self.dockDir as NSString).appendingPathComponent("server.py"), "--port", "\(PORT)"]
            p.currentDirectoryURL = URL(fileURLWithPath: self.dockDir)
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "\(NSHomeDirectory())/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
            p.environment = env
            let log = (NSHomeDirectory() as NSString).appendingPathComponent("Library/Logs/AgentDock-server.log")
            FileManager.default.createFile(atPath: log, contents: nil)
            if let h = FileHandle(forWritingAtPath: log) { p.standardOutput = h; p.standardError = h }
            do { try p.run(); self.server = p } catch { NSLog("AgentDock: cannot start server: \(error)") }
            self.waitForServer(tries: 40, then: then)
        }
    }

    func waitForServer(tries: Int, then: @escaping () -> Void) {
        ping { [weak self] ok in
            if ok || tries <= 0 { then() }
            else { DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self?.waitForServer(tries: tries - 1, then: then) } }
        }
    }

    func loadPage() {
        web.load(URLRequest(url: URL(string: "http://127.0.0.1:\(PORT)/?widget&side=\(side)")!))
    }

    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { retry() }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { retry() }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { retry() }
    func retry() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.ensureServer { self?.loadPage() } }
    }

    // MARK: menu bar
    var autoHideItem: NSMenuItem!
    var loginItem: NSMenuItem!

    func buildMenu() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let b = statusItem.button {
            b.image = NSImage(systemSymbolName: "paperplane", accessibilityDescription: "Agent Dock")
        }
        let menu = NSMenu()
        menu.addItem(withTitle: "打开完整面板", action: #selector(openFull), keyEquivalent: "o").target = self
        menu.addItem(withTitle: "显示挂件", action: #selector(showNow), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "停靠到左边", action: #selector(dockLeft), keyEquivalent: "").target = self
        menu.addItem(withTitle: "停靠到右边", action: #selector(dockRight), keyEquivalent: "").target = self
        autoHideItem = menu.addItem(withTitle: "静默时自动隐藏", action: #selector(toggleAutoHide), keyEquivalent: "")
        autoHideItem.target = self
        loginItem = menu.addItem(withTitle: "登录时启动", action: #selector(toggleLogin), keyEquivalent: "")
        loginItem.target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "重新载入", action: #selector(reload), keyEquivalent: "r").target = self
        menu.addItem(withTitle: "退出 Agent Dock", action: #selector(quit), keyEquivalent: "q").target = self
        statusItem.menu = menu
        refreshMenu()
    }

    func refreshMenu() {
        autoHideItem?.state = autoHide ? .on : .off
        loginItem?.state = SMAppService.mainApp.status == .enabled ? .on : .off
    }

    @objc func openFull() { NSWorkspace.shared.open(URL(string: "http://127.0.0.1:\(PORT)/")!) }
    @objc func showNow() { lastActivity = Date(); show() }
    @objc func dockLeft() { setSide("left"); docked = true; hidden = false; lastActivity = Date(); place(animated: true) }
    @objc func dockRight() { setSide("right"); docked = true; hidden = false; lastActivity = Date(); place(animated: true) }
    @objc func toggleAutoHide() { autoHide.toggle(); if !autoHide { show() }; refreshMenu() }
    @objc func toggleLogin() {
        do {
            if SMAppService.mainApp.status == .enabled { try SMAppService.mainApp.unregister() }
            else { try SMAppService.mainApp.register() }
        } catch { NSLog("AgentDock: login item: \(error)") }
        refreshMenu()
    }
    @objc func reload() { ensureServer { [weak self] in self?.loadPage() } }
    @objc func quit() { NSApp.terminate(nil) }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
