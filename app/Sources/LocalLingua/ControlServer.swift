import AppKit
import Foundation
import SwiftUI

/// Developer control channel: lets a local script drive the UI and take window snapshots.
///
/// Off by default. Enabled by launching with `--control` or the "外部からの操作を許可" setting.
/// Listens on a Unix domain socket (`<app support>/control.sock`, mode 0600, current user only).
/// Protocol: one JSON object per connection, one JSON reply. See app/llctl.
extension Notification.Name {
    static let llControlDrop = Notification.Name("LLControlDrop")
    static let llControlOpenSettings = Notification.Name("LLControlOpenSettings")
    static let llControlOpenMain = Notification.Name("LLControlOpenMain")
}

final class ControlServer: @unchecked Sendable {
    static let shared = ControlServer()
    static let enabledKey = "controlEnabled"

    private var listenFD: Int32 = -1
    @MainActor weak var engine: EngineClient?

    static var requested: Bool {
        CommandLine.arguments.contains("--control") || UserDefaults.standard.bool(forKey: enabledKey)
    }

    var socketPath: String {
        let dir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/LocalLingua")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("control.sock").path
    }

    var running: Bool { listenFD >= 0 }

    @MainActor func start(engine: EngineClient) {
        self.engine = engine
        guard listenFD < 0 else { return }
        let path = socketPath
        unlink(path)
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return }
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8CString)
        guard bytes.count <= MemoryLayout.size(ofValue: addr.sun_path) else { close(fd); return }
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in
            bytes.withUnsafeBytes { raw.copyMemory(from: $0) }
        }
        let len = socklen_t(MemoryLayout<sockaddr_un>.size)
        let ok = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, len) }
        }
        guard ok == 0, chmod(path, 0o600) == 0, listen(fd, 4) == 0 else { close(fd); unlink(path); return }
        listenFD = fd
        engine.appendLog("warning", "外部からの操作（開発者向け）を有効にしました：\(path)")
        Thread.detachNewThread { [weak self] in self?.acceptLoop(fd) }
    }

    @MainActor func stop() {
        guard listenFD >= 0 else { return }
        close(listenFD)
        listenFD = -1
        unlink(socketPath)
        engine?.appendLog("info", "外部からの操作を無効にしました")
    }

    private func acceptLoop(_ fd: Int32) {
        while true {
            let c = accept(fd, nil, nil)
            if c < 0 { return }  // closed
            Thread.detachNewThread { [weak self] in self?.serve(c) }
        }
    }

    private func serve(_ c: Int32) {
        defer { close(c) }
        var data = Data()
        var buf = [UInt8](repeating: 0, count: 65536)
        while data.count < 4_000_000 {
            let n = read(c, &buf, buf.count)
            if n <= 0 { break }
            data.append(contentsOf: buf[0..<n])
            if data.contains(0x0A) { break }
        }
        var reply: [String: Any] = ["ok": false, "error": "invalid request"]
        if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            let sem = DispatchSemaphore(value: 0)
            let box = ReplyBox()
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.dispatch(obj) { r in box.value = r; sem.signal() }
                }
            }
            if sem.wait(timeout: .now() + 120) == .timedOut {
                reply = ["ok": false, "error": "timeout"]
            } else {
                reply = box.value
            }
        }
        if var out = try? JSONSerialization.data(withJSONObject: reply, options: [.sortedKeys]) {
            out.append(0x0A)
            out.withUnsafeBytes { _ = write(c, $0.baseAddress, out.count) }
        }
    }

    private final class ReplyBox: @unchecked Sendable { var value: [String: Any] = [:] }

    // MARK: commands

    /// UserDefaults keys the `set` command may change (same storage the views use via @AppStorage).
    static let settableKeys: [String: String] = [
        "task": "string", "src": "string", "tgt": "string", "form": "string", "glossary": "string",
        "bilingual": "bool", "pdfOutput": "string", "whisperModel": "string", "fmtTxt": "bool", "fmtTs": "bool",
        "fmtSrt": "bool", "fmtVtt": "bool", "diarize": "bool", "numSpeakers": "int", "ttsSpeed": "double",
        "audioFormat": "string", "outputDir": "string", "hideModelBanner": "bool", "showDebugLog": "bool",
        "watchInbox": "string", "watchOutbox": "string", "watchSrc": "string", "watchTgt": "string",
        "watchAutoStart": "bool", "settingsTab": "string",
    ]

    @MainActor private func dispatch(_ req: [String: Any], done: @escaping ([String: Any]) -> Void) {
        guard let engine else { return done(["ok": false, "error": "app not ready"]) }
        let cmd = req["cmd"] as? String ?? ""
        switch cmd {
        case "ping":
            done(["ok": true, "app": Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "dev",
                  "engine_connected": engine.connected])

        case "state":
            done(["ok": true, "state": state(engine)])

        case "set":
            let values = req["values"] as? [String: Any] ?? [:]
            var applied: [String] = []
            var rejected: [String] = []
            let d = UserDefaults.standard
            for (k, v) in values {
                switch Self.settableKeys[k] {
                case "string": if let s = v as? String { d.set(s, forKey: k); applied.append(k) } else { rejected.append(k) }
                case "bool": if let b = v as? Bool { d.set(b, forKey: k); applied.append(k) } else { rejected.append(k) }
                case "int": if let n = v as? NSNumber { d.set(n.intValue, forKey: k); applied.append(k) } else { rejected.append(k) }
                case "double": if let n = v as? NSNumber { d.set(n.doubleValue, forKey: k); applied.append(k) } else { rejected.append(k) }
                default: rejected.append(k)
                }
            }
            done(["ok": rejected.isEmpty, "applied": applied.sorted(), "rejected": rejected.sorted()])

        case "drop":
            let files = (req["files"] as? [String] ?? []).map { URL(fileURLWithPath: ($0 as NSString).expandingTildeInPath) }
            let missing = files.filter { !FileManager.default.fileExists(atPath: $0.path) }.map { $0.path }
            if !missing.isEmpty { return done(["ok": false, "error": "file not found", "missing": missing]) }
            NotificationCenter.default.post(name: .llControlDrop, object: files)
            done(["ok": true, "files": files.count])

        case "open":
            let target = req["target"] as? String ?? "main"
            if target == "settings" {
                if let tab = req["tab"] as? String { UserDefaults.standard.set(tab, forKey: "settingsTab") }
                NotificationCenter.default.post(name: .llControlOpenSettings, object: nil)
            } else {
                NotificationCenter.default.post(name: .llControlOpenMain, object: nil)
            }
            NSApp.activate(ignoringOtherApps: true)
            done(["ok": true])

        case "close":
            let target = req["target"] as? String ?? "settings"
            if let w = window(target) { w.close(); done(["ok": true]) } else { done(["ok": false, "error": "no such window"]) }

        case "snapshot":
            let target = req["window"] as? String ?? "main"
            let delay = (req["delay"] as? NSNumber)?.doubleValue ?? 0.4
            let path = (req["path"] as? String).map { ($0 as NSString).expandingTildeInPath }
                ?? NSTemporaryDirectory() + "locallingua-\(target).png"
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) {
                MainActor.assumeIsolated {
                    guard let w = self.window(target) else { return done(["ok": false, "error": "no such window: \(target)"]) }
                    done(self.snapshot(w, to: path))
                }
            }

        case "resize":
            let target = req["window"] as? String ?? "main"
            guard let w = window(target) else { return done(["ok": false, "error": "no such window: \(target)"]) }
            var f = w.frame
            let h = (req["height"] as? NSNumber).map { CGFloat($0.doubleValue) } ?? f.height
            let wd = (req["width"] as? NSNumber).map { CGFloat($0.doubleValue) } ?? f.width
            f.origin.y += f.height - h
            f.size = CGSize(width: wd, height: h)
            w.setFrame(f, display: true)
            done(["ok": true, "width": w.frame.width, "height": w.frame.height])

        case "scroll":
            let target = req["window"] as? String ?? "main"
            let to = req["to"] as? String ?? "bottom"
            guard let w = window(target), let root = w.contentView else { return done(["ok": false, "error": "no such window"]) }
            let scrolls = Self.scrollViews(in: root).filter { $0.documentView != nil }
            for sv in scrolls {
                guard let doc = sv.documentView else { continue }
                let y: CGFloat = (to == "top") == doc.isFlipped ? 0 : max(0, doc.bounds.height - sv.contentView.bounds.height)
                sv.contentView.scroll(to: NSPoint(x: 0, y: y))
                sv.reflectScrolledClipView(sv.contentView)
            }
            done(["ok": true, "scroll_views": scrolls.count])

        case "action":
            done(action(engine, req))

        default:
            done(["ok": false, "error": "unknown command: \(cmd)"])
        }
    }

    @MainActor private func action(_ engine: EngineClient, _ req: [String: Any]) -> [String: Any] {
        let name = req["name"] as? String ?? ""
        let arg = req["arg"] as? String ?? ""
        switch name {
        case "pause": engine.pause()
        case "resume": engine.resume()
        case "clear_finished": engine.clearFinished()
        case "refresh": engine.refresh(); engine.refreshModels()
        case "cancel_job": engine.cancel(arg)
        case "retry_job": engine.retry(arg)
        case "remove_job": engine.remove(arg)
        case "download_model": engine.downloadModel(arg, token: req["token"] as? String, useCliToken: req["use_cli_token"] as? Bool ?? false)
        case "cancel_download": engine.cancelDownload(arg)
        case "remove_model": engine.removeModel(arg)
        case "start_watch":
            let d = UserDefaults.standard
            engine.startWatch(inbox: req["inbox"] as? String ?? d.string(forKey: "watchInbox") ?? "",
                              outbox: req["outbox"] as? String ?? d.string(forKey: "watchOutbox") ?? "")
        case "stop_watch": engine.stopWatch()
        case "dismiss_error": engine.lastError = nil
        case "restart_engine": engine.restart()
        default: return ["ok": false, "error": "unknown action: \(name)"]
        }
        return ["ok": true, "action": name]
    }

    // MARK: helpers

    @MainActor static func scrollViews(in view: NSView) -> [NSScrollView] {
        var out: [NSScrollView] = []
        if let s = view as? NSScrollView { out.append(s) }
        for sub in view.subviews { out += scrollViews(in: sub) }
        return out
    }

    @MainActor private func window(_ target: String) -> NSWindow? {
        let wins = NSApp.windows.filter { $0.isVisible && $0.className != "NSStatusBarWindow" }
        switch target {
        case "settings":
            return wins.first { ($0.identifier?.rawValue ?? "").localizedCaseInsensitiveContains("settings") }
        case "main":
            return wins.first { $0.title == "LocalLingua" || ($0.identifier?.rawValue ?? "").hasPrefix("main") }
        case "front", "key":
            return NSApp.keyWindow ?? wins.first
        default:
            return wins.first { $0.title == target }
        }
    }

    @MainActor private func snapshot(_ w: NSWindow, to path: String) -> [String: Any] {
        // the window's own view tree (including the title bar); no screen recording permission needed
        guard let view = w.contentView?.superview ?? w.contentView else { return ["ok": false, "error": "no view"] }
        view.layoutSubtreeIfNeeded()
        view.displayIfNeeded()
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else {
            return ["ok": false, "error": "cannot render"]
        }
        view.cacheDisplay(in: view.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { return ["ok": false, "error": "encode failed"] }
        do {
            try png.write(to: URL(fileURLWithPath: path))
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
        var r: [String: Any] = ["ok": true, "path": path, "width": rep.pixelsWide, "height": rep.pixelsHigh,
                                "title": w.title]
        if let sheet = w.attachedSheet { r["sheet_open"] = sheet.title }
        return r
    }

    @MainActor private func state(_ e: EngineClient) -> [String: Any] {
        let d = UserDefaults.standard
        var settings: [String: Any] = [:]
        for k in Self.settableKeys.keys { if let v = d.object(forKey: k) { settings[k] = v } }
        let jobs: [[String: Any]] = e.jobs.map { j in
            var o: [String: Any] = ["id": j.id, "kind": j.kind, "file": j.file, "status": j.status, "done": j.done, "total": j.total]
            if let p = j.preset { o["preset"] = p }
            if let s = j.stage { o["stage"] = s }
            if let err = j.error { o["error"] = err }
            if !j.outputs.isEmpty { o["outputs"] = j.outputs }
            if let dir = j.outputDir { o["output_dir"] = dir }
            return o
        }
        let models: [[String: Any]] = e.catalog.map { m in
            ["id": m["id"] ?? "", "installed": m["installed"] ?? false]
        }
        let downloads: [String: [String: Int64]] = e.downloads.mapValues { ["done": $0.done, "total": $0.total] }
        let windows: [[String: Any]] = NSApp.windows.filter { $0.isVisible }.map {
            ["title": $0.title, "id": $0.identifier?.rawValue ?? "", "key": $0.isKeyWindow]
        }
        return [
            "engine_connected": e.connected, "engine_version": e.engineVersion, "paused": e.paused,
            "watching": e.watching, "last_error": e.lastError ?? NSNull(), "settings": settings, "jobs": jobs,
            "models": models, "downloads": downloads, "windows": windows,
            "logs": e.logs.suffix(30).map { "[\($0.level)] \($0.text)" },
        ]
    }
}
