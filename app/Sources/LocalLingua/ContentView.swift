import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @EnvironmentObject var engine: EngineClient
    @AppStorage("task") private var taskRaw = TaskKind.translate.rawValue
    @AppStorage("src") private var src = "ja"
    @AppStorage("tgt") private var tgt = "en"
    @AppStorage("form") private var form = "polite"
    @AppStorage("glossary") private var glossary = ""
    @AppStorage("bilingual") private var bilingual = true
    @AppStorage("pdfOutput") private var pdfOutput = "txt"
    @AppStorage("whisperModel") private var whisperModel = "large-v3-turbo"
    @AppStorage("fmtTxt") private var fmtTxt = true
    @AppStorage("fmtTs") private var fmtTs = false
    @AppStorage("fmtSrt") private var fmtSrt = true
    @AppStorage("fmtVtt") private var fmtVtt = false
    @AppStorage("diarize") private var diarize = false
    @AppStorage("numSpeakers") private var numSpeakers = 0  // 0 = auto
    @AppStorage("ttsSpeed") private var ttsSpeed = 1.0
    @AppStorage("audioFormat") private var audioFormat = "mp3"
    @AppStorage("outputDir") private var outputDir = ""
    @AppStorage("hideModelBanner") private var hideModelBanner = false
    @Environment(\.openSettings) private var openSettings
    @State private var dropTargeted = false
    @State private var showLog = true

    private var task: TaskKind { TaskKind(rawValue: taskRaw) ?? .translate }

    var body: some View {
        HSplitView {
            VStack(spacing: 12) {
                if engine.connected && !hideModelBanner && !engine.catalog.isEmpty && !engine.missingRecommended.isEmpty {
                    modelBanner
                }
                dropZone
                ScrollView { settingsForm.padding(.horizontal, 4) }
            }
            .padding(12)
            .frame(minWidth: 330, idealWidth: 360, maxWidth: 440)

            VSplitView {
                QueueView()
                    .frame(minHeight: 200)
                if showLog {
                    LogView()
                        .frame(minHeight: 120, idealHeight: 180)
                }
            }
            .frame(minWidth: 460)
        }
        .toolbar {
            ToolbarItemGroup {
                statusBadge
                Button {
                    engine.paused ? engine.resume() : engine.pause()
                } label: {
                    Label(engine.paused ? "再開" : "一時停止", systemImage: engine.paused ? "play.fill" : "pause.fill")
                }
                .help(engine.paused ? "キューの処理を再開" : "実行中の処理を区切りで止め、キューを一時停止")
                Button { engine.clearFinished() } label: { Label("完了を消去", systemImage: "checkmark.circle.badge.xmark") }
                    .help("完了・取消したジョブを一覧から消す")
                Toggle(isOn: $showLog) { Label("ログ", systemImage: "text.alignleft") }
                    .help("ログの表示切り替え")
            }
        }
        // developer control channel (ControlServer): same code paths as the real UI
        .onReceive(NotificationCenter.default.publisher(for: .llControlDrop)) { note in
            if let urls = note.object as? [URL] { submit(urls) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .llControlOpenSettings)) { _ in openSettings() }
        .alert("エラー", isPresented: Binding(get: { engine.lastError != nil }, set: { if !$0 { engine.lastError = nil } })) {
            Button("OK") { engine.lastError = nil }
        } message: {
            Text(engine.lastError ?? "")
        }
    }

    // MARK: first-run model prompt

    private var modelBanner: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("使いたいモデルを選んでダウンロードしてください", systemImage: "arrow.down.circle").font(.headline)
            Text("未配置：" + engine.missingRecommended.compactMap { $0["title"] as? String }.joined(separator: "、"))
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                SettingsLink { Text("モデルの管理…") }.controlSize(.small)
                Spacer()
                Button("今後表示しない") { hideModelBanner = true }.buttonStyle(.borderless).font(.caption)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.orange.opacity(0.12)))
    }

    // MARK: status

    private var statusBadge: some View {
        HStack(spacing: 6) {
            Circle().fill(engine.connected ? Color.green : Color.red).frame(width: 8, height: 8)
            Text(engine.connected ? (engine.watching ? "接続中・フォルダ監視中" : "接続中") : "エンジン未接続")
                .font(.caption).foregroundStyle(.secondary)
        }
        .help(engine.connected ? "処理エンジン v\(engine.engineVersion)" : "処理エンジンに接続していません")
    }

    // MARK: drop zone

    private var dropZone: some View {
        VStack(spacing: 8) {
            Image(systemName: "arrow.down.doc")
                .font(.system(size: 34, weight: .light))
                .foregroundStyle(dropTargeted ? Color.accentColor : .secondary)
            Text("ここにファイルをドロップ").font(.headline)
            Text("\(task.title)：\(task.hint)").font(.caption).foregroundStyle(.secondary)
            Button("ファイルを選択…") { chooseFiles() }
                .controlSize(.small)
        }
        .frame(maxWidth: .infinity, minHeight: 150)
        .background(
            RoundedRectangle(cornerRadius: 12)
                .strokeBorder(style: StrokeStyle(lineWidth: 2, dash: [7, 5]))
                .foregroundStyle(dropTargeted ? Color.accentColor : Color.secondary.opacity(0.4))
        )
        .background(RoundedRectangle(cornerRadius: 12).fill(dropTargeted ? Color.accentColor.opacity(0.08) : .clear))
        .onDrop(of: [.fileURL], isTargeted: $dropTargeted) { providers in
            loadURLs(providers) { submit($0) }
            return true
        }
        .disabled(!engine.connected)
        .opacity(engine.connected ? 1 : 0.5)
    }

    private func loadURLs(_ providers: [NSItemProvider], completion: @escaping ([URL]) -> Void) {
        var urls: [URL] = []
        let group = DispatchGroup()
        for p in providers {
            group.enter()
            _ = p.loadObject(ofClass: URL.self) { url, _ in
                if let url { DispatchQueue.main.async { urls.append(url) } }
                group.leave()
            }
        }
        group.notify(queue: .main) { completion(urls) }
    }

    private func chooseFiles() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        if panel.runModal() == .OK { submit(panel.urls) }
    }

    private func submit(_ urls: [URL]) {
        var files: [URL] = []
        let fm = FileManager.default
        for u in urls {
            var isDir: ObjCBool = false
            if fm.fileExists(atPath: u.path, isDirectory: &isDir), isDir.boolValue {
                let items = (try? fm.contentsOfDirectory(at: u, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? []
                files += items.filter { !$0.hasDirectoryPath }.sorted { $0.lastPathComponent < $1.lastPathComponent }
            } else {
                files.append(u)
            }
        }
        guard !files.isEmpty else { return }
        engine.enqueue(task: task, files: files, params: params(), outputDir: outputDir)
    }

    private func params() -> [String: Any] {
        var p: [String: Any] = [:]
        if task.usesTranslation {
            p["src"] = src
            p["tgt"] = tgt
            p["engine"] = "auto"
            p["bilingual"] = bilingual
            p["pdf_output"] = pdfOutput
            if tgt == "ja" { p["form"] = form }
            if !glossary.isEmpty { p["glossary"] = glossary }
        }
        if task.usesTranscription {
            p["language"] = src
            p["model"] = whisperModel
            var f: [String] = []
            if fmtTxt { f.append("txt") }
            if fmtTs { f.append("ts") }
            if fmtSrt { f.append("srt") }
            if fmtVtt { f.append("vtt") }
            if task == .transcribe { p["formats"] = f.isEmpty ? ["txt"] : f }
            let useDiarize = task == .meeting ? true : diarize
            p["diarize"] = useDiarize
            if useDiarize && numSpeakers > 0 { p["num_speakers"] = numSpeakers }
        }
        if task.usesTTS {
            p["lang"] = task == .tts ? src : tgt
            p["speed"] = ttsSpeed
            p["audio_format"] = audioFormat
        }
        return p
    }

    // MARK: settings form

    private var settingsForm: some View {
        Form {
            Section("処理") {
                Picker("種類", selection: $taskRaw) {
                    Section("単機能") {
                        ForEach(TaskKind.single) { Text($0.title).tag($0.rawValue) }
                    }
                    Section("パイプライン") {
                        ForEach(TaskKind.pipelines) { Text($0.title).tag($0.rawValue) }
                    }
                }
            }

            Section("言語") {
                LanguagePicker(title: task.usesTranscription && !task.usesTranslation ? "音声の言語" : (task == .tts ? "読み上げ言語" : "原文"),
                               selection: $src, languages: engine.translationLanguages, allowAuto: task.allowsAutoSource)
                if task.needsTarget {
                    LanguagePicker(title: "訳文", selection: $tgt, languages: engine.translationLanguages, allowAuto: false)
                    Text("翻訳エンジン：\(engineName)").font(.caption).foregroundStyle(.secondary)
                }
                if task == .textToSpeech && !ttsSupported(tgt) {
                    Label("この訳文の言語は音声化できません", systemImage: "exclamationmark.triangle")
                        .foregroundStyle(.orange).font(.caption)
                }
                if task == .tts && !ttsSupported(src) {
                    Label("この言語は音声化できません", systemImage: "exclamationmark.triangle")
                        .foregroundStyle(.orange).font(.caption)
                }
            }

            if task.usesTranslation {
                Section("翻訳") {
                    if tgt == "ja" {
                        Picker("文体", selection: $form) {
                            Text("敬体（です・ます）").tag("polite")
                            Text("常体（だ・である）").tag("plain")
                        }
                    }
                    HStack {
                        Text("用語集")
                        Spacer()
                        Text(glossary.isEmpty ? "なし" : URL(fileURLWithPath: glossary).lastPathComponent)
                            .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                        Button("選択…") { chooseGlossary() }.controlSize(.small)
                        if !glossary.isEmpty {
                            Button { glossary = "" } label: { Image(systemName: "xmark.circle.fill") }
                                .buttonStyle(.borderless).help("用語集を外す")
                        }
                    }
                    Toggle("対訳ファイルも出力", isOn: $bilingual)
                    if task == .translate || task == .scanToText {
                        Picker("PDFの出力形式", selection: $pdfOutput) {
                            Text("txt").tag("txt")
                            Text("md").tag("md")
                        }
                    }
                }
            }

            if task.usesTranscription {
                Section("文字起こし") {
                    Picker("モデル", selection: $whisperModel) {
                        Text("large-v3-turbo（速い）").tag("large-v3-turbo")
                        Text("large-v3（品質重視）").tag("large-v3")
                    }
                    if task == .transcribe {
                        HStack {
                            Toggle("txt", isOn: $fmtTxt)
                            Toggle("時刻付きtxt", isOn: $fmtTs)
                            Toggle("srt", isOn: $fmtSrt)
                            Toggle("vtt", isOn: $fmtVtt)
                        }
                        .toggleStyle(.checkbox)
                    }
                    if task != .meeting {
                        Toggle("話者分け（ベストエフォート）", isOn: $diarize)
                            .disabled(!engine.modelAvailable("diarization"))
                    }
                    if diarize || task == .meeting {
                        Picker("話者数", selection: $numSpeakers) {
                            Text("自動判定").tag(0)
                            ForEach(2...8, id: \.self) { Text("\($0)人").tag($0) }
                        }
                        .disabled(!engine.modelAvailable("diarization"))
                        .help("人数が分かっている場合は指定すると精度が上がります")
                    }
                    if !engine.modelAvailable("diarization") && (diarize || task == .meeting) {
                        Text("話者分けモデルが未配置のため、話者ラベルなしで出力します").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }

            if task.usesTTS {
                Section("音声化") {
                    HStack {
                        Text("速度")
                        Slider(value: $ttsSpeed, in: 0.7...1.5, step: 0.05)
                        Text(String(format: "%.2f", ttsSpeed)).monospacedDigit().frame(width: 40)
                    }
                    Picker("形式", selection: $audioFormat) {
                        Text("mp3").tag("mp3")
                        Text("wav").tag("wav")
                    }
                }
            }

            Section("出力先") {
                HStack {
                    Text(outputDir.isEmpty ? "入力と同じフォルダの output" : outputDir)
                        .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Button("変更…") { chooseOutput() }.controlSize(.small)
                    if !outputDir.isEmpty {
                        Button { outputDir = "" } label: { Image(systemName: "arrow.uturn.backward") }
                            .buttonStyle(.borderless).help("既定に戻す")
                    }
                }
            }
        }
        .formStyle(.grouped)
    }

    private var engineName: String {
        let plamo = Set(engine.plamoLanguages)
        let s = src == "auto" ? "ja" : src
        if task == .scanToText { return "Hy-MT3（OCR由来の文）" }
        if plamo.contains(s) && plamo.contains(tgt) && (["ja", "en"].contains(s) || ["ja", "en"].contains(tgt)) {
            return "PLaMo 3 Translate"
        }
        return "Hy-MT3"
    }

    private func ttsSupported(_ lang: String) -> Bool {
        engine.ttsLanguages.isEmpty || engine.ttsLanguages.contains(lang) || engine.ttsLanguages.contains(String(lang.prefix(2)))
    }

    private func chooseGlossary() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.commaSeparatedText, .plainText]
        if panel.runModal() == .OK, let u = panel.url { glossary = u.path }
    }

    private func chooseOutput() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        if panel.runModal() == .OK, let u = panel.url { outputDir = u.path }
    }
}

struct LanguagePicker: View {
    let title: String
    @Binding var selection: String
    let languages: [String]
    let allowAuto: Bool

    var body: some View {
        let ordered = Languages.ordered(languages)
        Picker(title, selection: $selection) {
            if allowAuto { Text("自動判定").tag("auto") }
            Section("主要言語") {
                ForEach(ordered.major, id: \.self) { Text(Languages.name($0)).tag($0) }
            }
            Section("その他") {
                ForEach(ordered.others, id: \.self) { Text("\(Languages.name($0))（\($0)）").tag($0) }
            }
        }
        .onAppear { if !allowAuto && selection == "auto" { selection = "ja" } }
        .onChange(of: allowAuto) { _, now in if !now && selection == "auto" { selection = "ja" } }
    }
}

// MARK: queue

struct QueueView: View {
    @EnvironmentObject var engine: EngineClient

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("キュー").font(.headline)
                Spacer()
                Text("\(engine.jobs.filter { ["queued", "running", "paused", "interrupted"].contains($0.status) }.count) 件 未完了")
                    .font(.caption).foregroundStyle(.secondary)
            }
            .padding(.horizontal, 12).padding(.vertical, 8)
            Divider()
            if engine.jobs.isEmpty {
                VStack {
                    Spacer()
                    Text("ジョブはありません").foregroundStyle(.secondary)
                    Spacer()
                }.frame(maxWidth: .infinity)
            } else {
                List {
                    ForEach(orderedJobs) { job in
                        JobRow(job: job)
                    }
                }
                .listStyle(.inset)
            }
        }
    }
}

extension QueueView {
    /// Running job first, then waiting jobs in processing order, then finished jobs newest first.
    var orderedJobs: [JobItem] {
        let active = ["running": 0, "paused": 1, "interrupted": 1, "queued": 2]
        let pending = engine.jobs.filter { active[$0.status] != nil }
            .enumerated().sorted { (a, b) in
                let ra = active[a.element.status]!, rb = active[b.element.status]!
                return ra != rb ? ra < rb : a.offset < b.offset
            }.map { $0.element }
        let finished = engine.jobs.filter { active[$0.status] == nil }.reversed()
        return pending + finished
    }
}

struct JobRow: View {
    @EnvironmentObject var engine: EngineClient
    let job: JobItem

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            icon.frame(width: 18)
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(job.file).font(.body.weight(.medium)).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Text(job.statusTitle).font(.caption).foregroundStyle(statusColor)
                }
                Text(job.taskTitle).font(.caption).foregroundStyle(.secondary)
                if job.status == "running" {
                    if let f = job.fraction {
                        ProgressView(value: f) {
                            Text("\(job.stageTitle) \(job.done)/\(job.total)").font(.caption2).foregroundStyle(.secondary)
                        }
                    } else {
                        ProgressView { Text(job.stageTitle.isEmpty ? "準備中" : job.stageTitle).font(.caption2) }
                            .progressViewStyle(.linear)
                    }
                }
                if let err = job.error, job.status == "failed" {
                    Text(err).font(.caption).foregroundStyle(.red).textSelection(.enabled).lineLimit(3)
                }
                if job.status == "done" && !job.outputs.isEmpty {
                    Text(job.outputs.joined(separator: "、")).font(.caption2).foregroundStyle(.secondary).lineLimit(2)
                }
            }
        }
        .padding(.vertical, 3)
        .contextMenu {
            if let dir = job.outputDir {
                Button("出力フォルダを開く") { NSWorkspace.shared.open(URL(fileURLWithPath: dir)) }
            }
            if ["queued", "running", "paused", "interrupted"].contains(job.status) {
                Button("取り消す") { engine.cancel(job.id) }
            }
            if ["failed", "cancelled", "interrupted", "paused"].contains(job.status) {
                Button("再実行（続きから）") { engine.retry(job.id) }
            }
            if job.status != "running" {
                Button("一覧から削除") { engine.remove(job.id) }
            }
        }
        .onTapGesture(count: 2) {
            if let dir = job.outputDir { NSWorkspace.shared.open(URL(fileURLWithPath: dir)) }
        }
    }

    private var icon: some View {
        let name: String
        switch job.status {
        case "done": name = "checkmark.circle.fill"
        case "failed": name = "xmark.octagon.fill"
        case "running": name = "gearshape.2.fill"
        case "paused", "interrupted": name = "pause.circle"
        case "cancelled": name = "minus.circle"
        default: name = "clock"
        }
        return Image(systemName: name).foregroundStyle(statusColor)
    }

    private var statusColor: Color {
        switch job.status {
        case "done": return .green
        case "failed": return .red
        case "running": return .accentColor
        case "paused", "interrupted": return .orange
        default: return .secondary
        }
    }
}

// MARK: log

struct LogView: View {
    @EnvironmentObject var engine: EngineClient
    @AppStorage("showDebugLog") private var showDebug = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("ログ").font(.headline)
                Spacer()
                Toggle("詳細", isOn: $showDebug).toggleStyle(.checkbox).font(.caption)
                Button("消去") { engine.logs.removeAll() }.controlSize(.small)
            }
            .padding(.horizontal, 12).padding(.vertical, 6)
            Divider()
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 2) {
                        ForEach(lines) { l in
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                Text(l.date, format: .dateTime.hour().minute().second())
                                    .foregroundStyle(.secondary)
                                Text(l.text).foregroundStyle(color(l.level)).textSelection(.enabled)
                            }
                            .font(.system(.caption, design: .monospaced))
                            .id(l.id)
                        }
                    }
                    .padding(8)
                }
                .onChange(of: engine.logs.count) { _, _ in
                    if let last = lines.last { proxy.scrollTo(last.id, anchor: .bottom) }
                }
            }
        }
    }

    private var lines: [LogLine] { showDebug ? engine.logs : engine.logs.filter { $0.level != "debug" } }

    private func color(_ level: String) -> Color {
        switch level {
        case "error": return .red
        case "warning": return .orange
        case "debug": return .secondary
        default: return .primary
        }
    }
}
