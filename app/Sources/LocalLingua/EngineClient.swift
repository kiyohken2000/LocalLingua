import AppKit
import Foundation
import UserNotifications

/// Runs `locallingua serve` as a child process and talks JSON Lines over stdio (docs/protocol.md).
/// The UI holds no processing logic: it only sends commands and shows events.
@MainActor
final class EngineClient: ObservableObject {
    @Published var connected = false
    @Published var engineVersion = ""
    @Published var jobs: [JobItem] = []
    @Published var logs: [LogLine] = []
    @Published var paused = false
    @Published var watching = false
    @Published var watchFolders: (inbox: String, outbox: String)? = nil
    @Published var models: [String: Any] = [:]
    @Published var translationLanguages: [String] = []
    @Published var plamoLanguages: [String] = []
    @Published var ttsLanguages: Set<String> = []
    @Published var config: [String: Any] = [:]
    @Published var lastError: String?

    private var process: Process?
    private var stdinPipe: Pipe?
    private var buffer = Data()
    private var nextId = 1
    private var restartCount = 0
    private var stopping = false

    static let enginePathKey = "enginePath"

    /// Python runtime bundled inside the app (release builds).
    var bundledPython: String? {
        guard let res = Bundle.main.resourceURL else { return nil }
        let p = res.appendingPathComponent("python/bin/python3").path
        return FileManager.default.isExecutableFile(atPath: p) ? p : nil
    }

    /// Engine executable: user setting > bundled Python > path baked into Info.plist (development builds).
    var enginePath: String {
        if let p = UserDefaults.standard.string(forKey: Self.enginePathKey), !p.isEmpty { return p }
        if let b = bundledPython { return b }
        return Bundle.main.object(forInfoDictionaryKey: "LLEnginePath") as? String ?? ""
    }

    @Published var catalog: [[String: Any]] = []
    @Published var hfCliLogin = false
    @Published var hfTokenSaved = KeychainStore.has(EngineClient.hfAccount)
    static let hfAccount = "huggingface-token"
    @Published var downloads: [String: (done: Int64, total: Int64)] = [:]

    // MARK: process lifecycle

    func start() {
        guard process == nil else { return }
        let path = enginePath
        guard FileManager.default.isExecutableFile(atPath: path) else {
            lastError = "処理エンジンが見つかりません: \(path)（設定で場所を指定してください）"
            appendLog("error", lastError!)
            return
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        // a python interpreter runs the engine module; a `locallingua` script takes the command directly
        let isPython = URL(fileURLWithPath: path).lastPathComponent.hasPrefix("python")
        p.arguments = isPython ? ["-m", "locallingua.cli", "serve"] : ["serve"]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
        env["PYTHONUNBUFFERED"] = "1"
        let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("LocalLingua")
        try? FileManager.default.createDirectory(at: caches, withIntermediateDirectories: true)
        // nothing may be written inside the signed app bundle at run time
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["NUMBA_CACHE_DIR"] = caches.appendingPathComponent("numba").path
        env["MPLCONFIGDIR"] = caches.appendingPathComponent("matplotlib").path
        env["XDG_CACHE_HOME"] = caches.path
        if bundledPython != nil, path == bundledPython {
            env["PYTHONNOUSERSITE"] = "1"
            env.removeValue(forKey: "PYTHONPATH")
            env.removeValue(forKey: "PYTHONHOME")
            if let ocr = Bundle.main.resourceURL?.appendingPathComponent("bin/ll-ocr").path,
               FileManager.default.isExecutableFile(atPath: ocr) {
                env["LOCALLINGUA_OCR_BINARY"] = ocr
            }
        }
        p.environment = env
        let inPipe = Pipe(), outPipe = Pipe(), errPipe = Pipe()
        p.standardInput = inPipe
        p.standardOutput = outPipe
        p.standardError = errPipe
        outPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            Task { @MainActor in self?.receive(data) }
        }
        errPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            guard !data.isEmpty, let s = String(data: data, encoding: .utf8) else { return }
            Task { @MainActor in
                for line in s.split(separator: "\n") where !line.trimmingCharacters(in: .whitespaces).isEmpty {
                    self?.appendLog("debug", String(line))
                }
            }
        }
        p.terminationHandler = { [weak self] proc in
            Task { @MainActor in self?.engineExited(code: proc.terminationStatus) }
        }
        do {
            try p.run()
            process = p
            stdinPipe = inPipe
            appendLog("info", "処理エンジンを起動しました")
        } catch {
            lastError = "処理エンジンを起動できません: \(error.localizedDescription)"
            appendLog("error", lastError!)
        }
    }

    func stop() {
        stopping = true
        send(["cmd": "shutdown"])
        try? stdinPipe?.fileHandleForWriting.close()
    }

    func restart() {
        stopping = true
        process?.terminate()
        process = nil
        stopping = false
        restartCount = 0
        start()
    }

    private func engineExited(code: Int32) {
        connected = false
        process = nil
        stdinPipe = nil
        if stopping { return }
        appendLog("error", "処理エンジンが終了しました（コード \(code)）")
        // UI keeps running; restart the engine with a back-off (spec 2.1)
        if restartCount < 5 {
            restartCount += 1
            let delay = Double(restartCount) * 2
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in self?.start() }
        }
    }

    // MARK: commands

    @discardableResult
    func send(_ cmd: [String: Any]) -> Int {
        var c = cmd
        let id = nextId
        nextId += 1
        c["id"] = id
        guard let h = stdinPipe?.fileHandleForWriting,
              let data = try? JSONSerialization.data(withJSONObject: c) else { return id }
        h.write(data + Data([0x0A]))
        return id
    }

    func enqueue(task: TaskKind, files: [URL], params: [String: Any], outputDir: String?) {
        var p = params
        if task.isPipeline { p["preset"] = task.rawValue }
        var cmd: [String: Any] = ["cmd": "enqueue", "kind": task.engineKind, "files": files.map { $0.path }, "params": p]
        if let o = outputDir, !o.isEmpty { cmd["output_dir"] = o }
        send(cmd)
    }

    func refresh() { send(["cmd": "get_status"]) }
    func cancel(_ id: String) { send(["cmd": "cancel", "job_id": id]) }
    func retry(_ id: String) { send(["cmd": "retry", "job_id": id]) }
    func remove(_ id: String) { send(["cmd": "remove", "job_id": id]) }
    func clearFinished() { send(["cmd": "clear_finished"]) }
    func pause() { send(["cmd": "pause"]) }
    func resume() { send(["cmd": "resume"]) }
    func setConfig(_ c: [String: Any]) { send(["cmd": "set_config", "config": c]) }
    func startWatch(inbox: String, outbox: String) { send(["cmd": "start_watch", "inbox": inbox, "outbox": outbox]) }
    func refreshModels() { send(["cmd": "get_models"]) }
    func downloadModel(_ id: String, token: String? = nil, useCliToken: Bool = false) {
        var c: [String: Any] = ["cmd": "download_model", "model": id]
        if let t = token, !t.isEmpty { c["token"] = t } else if useCliToken { c["use_cli_token"] = true }
        downloads[id] = (0, 0)
        send(c)
    }
    func cancelDownload(_ id: String) { send(["cmd": "cancel_download", "model": id]) }
    func removeModel(_ id: String) { send(["cmd": "remove_model", "model": id]) }

    /// Recommended models that are not installed yet (first-run prompt).
    var missingRecommended: [[String: Any]] {
        catalog.filter { ($0["recommended"] as? Bool ?? false) && !($0["installed"] as? Bool ?? false) }
    }
    func stopWatch() { send(["cmd": "stop_watch"]) }

    // MARK: events

    private func receive(_ data: Data) {
        guard !data.isEmpty else { return }
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<nl]
            buffer.removeSubrange(buffer.startIndex...nl)
            guard let obj = try? JSONSerialization.jsonObject(with: line) as? [String: Any],
                  let event = obj["event"] as? String else { continue }
            handle(event, obj)
        }
    }

    private func handle(_ event: String, _ e: [String: Any]) {
        let jobId = e["job_id"] as? String
        switch event {
        case "ready":
            connected = true
            restartCount = 0
            engineVersion = e["version"] as? String ?? ""
            send(["cmd": "get_capabilities"])
            send(["cmd": "get_config"])
            refreshModels()
            refresh()
        case "capabilities":
            models = e["models"] as? [String: Any] ?? [:]
            if let tl = e["translation_languages"] as? [String: [String]] {
                translationLanguages = Array(Set((tl["hymt"] ?? []) + (tl["plamo"] ?? []))).sorted()
                plamoLanguages = tl["plamo"] ?? []
            }
            if let tts = e["tts_languages"] as? [String: [String]] {
                ttsLanguages = Set((tts["kokoro"] ?? []) + (tts["say"] ?? []))
            }
        case "models":
            catalog = e["models"] as? [[String: Any]] ?? []
            hfCliLogin = e["hf_cli_login"] as? Bool ?? false
            hfTokenSaved = KeychainStore.has(Self.hfAccount)
        case "model_download_started", "model_download_progress":
            if let m = e["model"] as? String {
                let done = (e["done"] as? NSNumber)?.int64Value ?? 0
                let total = (e["total"] as? NSNumber)?.int64Value ?? 0
                downloads[m] = (done, total)
            }
        case "model_download_done":
            let m = e["model"] as? String ?? ""
            downloads.removeValue(forKey: m)
            appendLog("info", "モデルを配置しました: \(m)")
            refreshModels()
            send(["cmd": "get_capabilities"])
        case "model_download_failed":
            let m = e["model"] as? String ?? ""
            downloads.removeValue(forKey: m)
            let reason = e["reason"] as? String ?? ""
            lastError = "モデルのダウンロードに失敗しました（\(m)）：\(reason)"
            appendLog("error", lastError!)
            refreshModels()
        case "model_removed":
            appendLog("info", "モデルを削除しました: \(e["model"] as? String ?? "")")
            send(["cmd": "get_capabilities"])
        case "model_download_cancelled":
            if let m = e["model"] as? String { downloads.removeValue(forKey: m) }
            refreshModels()
        case "config":
            config = e["config"] as? [String: Any] ?? [:]
        case "status":
            paused = e["paused"] as? Bool ?? false
            watching = e["watching"] as? Bool ?? false
            let list = e["jobs"] as? [[String: Any]] ?? []
            let old = Dictionary(uniqueKeysWithValues: jobs.map { ($0.id, $0) })
            jobs = list.map { j in
                let id = j["id"] as? String ?? ""
                var item = JobItem(id: id, kind: j["kind"] as? String ?? "", file: j["file"] as? String ?? "",
                                   status: j["status"] as? String ?? "", error: j["error"] as? String,
                                   preset: j["preset"] as? String, outputDir: j["output_dir"] as? String)
                if let o = old[id] {
                    item.stage = o.stage; item.done = o.done; item.total = o.total; item.outputs = o.outputs
                }
                return item
            }
        case "job_queued", "enqueued", "job_cancelled", "job_requeued", "job_removed", "cleared":
            refresh()
        case "job_started":
            update(jobId) { $0.status = "running"; $0.stage = nil; $0.done = 0; $0.total = 0 }
            if !jobs.contains(where: { $0.id == jobId }) { refresh() }
        case "progress":
            update(jobId) {
                $0.status = "running"
                $0.stage = e["stage"] as? String
                $0.done = e["done"] as? Int ?? 0
                $0.total = e["total"] as? Int ?? 0
            }
        case "job_done":
            let outs = e["outputs"] as? [String] ?? []
            update(jobId) { $0.status = "done"; $0.outputs = outs; $0.outputDir = e["output_dir"] as? String ?? $0.outputDir }
            let file = jobs.first { $0.id == jobId }?.file ?? ""
            notify(title: "処理が完了しました", body: file)
            appendLog("info", "完了: \(file) → \(outs.joined(separator: ", "))")
            refresh()
        case "job_failed":
            let reason = e["reason"] as? String ?? ""
            update(jobId) { $0.status = "failed"; $0.error = reason }
            let file = jobs.first { $0.id == jobId }?.file ?? ""
            notify(title: "処理に失敗しました", body: "\(file)：\(reason)")
            appendLog("error", "失敗: \(file)：\(reason)")
            refresh()
        case "job_stopped":
            refresh()
        case "log":
            let level = e["level"] as? String ?? "info"
            appendLog(level, LogText.japanese(e, fileName: { id in self.jobs.first { $0.id == id }?.file }))
        case "watch_started":
            watching = true
            watchFolders = (e["inbox"] as? String ?? "", e["outbox"] as? String ?? "")
            appendLog("info", "フォルダ監視を開始しました")
        case "watch_stopped":
            watching = false
            appendLog("info", "フォルダ監視を停止しました")
        case "watch_ingested":
            appendLog("info", "監視フォルダから取り込み: \(e["file"] as? String ?? "")")
        case "paused":
            paused = true
            refresh()
        case "resumed":
            paused = false
            refresh()
        case "error":
            let msg = e["message"] as? String ?? ""
            lastError = msg
            appendLog("error", msg)
        default:
            break
        }
    }

    private func update(_ id: String?, _ f: (inout JobItem) -> Void) {
        guard let id, let i = jobs.firstIndex(where: { $0.id == id }) else { return }
        f(&jobs[i])
    }

    func appendLog(_ level: String, _ text: String) {
        logs.append(LogLine(date: Date(), level: level, text: text))
        if logs.count > 2000 { logs.removeFirst(logs.count - 2000) }
    }

    private func notify(title: String, body: String) {
        guard Bundle.main.bundleIdentifier != nil else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        let req = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(req)
    }

    // MARK: helpers for views

    func modelAvailable(_ key: String) -> Bool {
        if let b = models[key] as? Bool { return b }
        if let d = models[key] as? [String: Bool] { return d.values.contains(true) }
        return false
    }

    func configValue(_ path: [String]) -> Any? {
        var cur: Any? = config
        for k in path { cur = (cur as? [String: Any])?[k] }
        return cur
    }
}
