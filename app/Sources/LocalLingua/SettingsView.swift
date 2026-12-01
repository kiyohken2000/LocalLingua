import AppKit
import SwiftUI

struct SettingsView: View {
    var body: some View {
        TabView {
            WatchSettings().tabItem { Label("フォルダ監視", systemImage: "folder.badge.gearshape") }
            ModelSettings().tabItem { Label("モデル", systemImage: "cpu") }
            EngineSettings().tabItem { Label("エンジン", systemImage: "gearshape") }
        }
        .frame(width: 620, height: 560)
    }
}

struct WatchSettings: View {
    @EnvironmentObject var engine: EngineClient
    @AppStorage("watchInbox") private var inbox = ""
    @AppStorage("watchOutbox") private var outbox = ""
    @AppStorage("watchSrc") private var src = "ja"
    @AppStorage("watchTgt") private var tgt = "en"
    @AppStorage("watchAutoStart") private var autoStart = false

    var body: some View {
        Form {
            Section {
                folderRow("入力（inbox）", $inbox)
                folderRow("出力（outbox）", $outbox)
                if let err = validation {
                    Label(err, systemImage: "exclamationmark.triangle").foregroundStyle(.red).font(.caption)
                }
                Text("Googleドライブを使う場合、inboxフォルダは「ミラーリング」または「オフラインで使用可能」にしてください。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("自動処理の言語") {
                LanguagePicker(title: "原文", selection: $src, languages: engine.translationLanguages, allowAuto: false)
                LanguagePicker(title: "訳文", selection: $tgt, languages: engine.translationLanguages, allowAuto: false)
                Text("mp4/mov→①動画→翻訳字幕、pdf→⑤スキャンPDF→翻訳文、音声→文字起こし、txt/md/srt→翻訳")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section {
                Toggle("アプリ起動時に監視を開始", isOn: $autoStart)
                HStack {
                    Circle().fill(engine.watching ? Color.green : Color.secondary).frame(width: 8, height: 8)
                    Text(engine.watching ? "監視中" : "停止中")
                    Spacer()
                    if engine.watching {
                        Button("監視を停止") { engine.stopWatch() }
                    } else {
                        Button("監視を開始") { start() }
                            .disabled(validation != nil || !engine.connected)
                    }
                }
            }
        }
        .formStyle(.grouped)
    }

    private var validation: String? {
        if inbox.isEmpty || outbox.isEmpty { return "入力と出力のフォルダを指定してください" }
        let i = URL(fileURLWithPath: inbox).standardizedFileURL.path
        let o = URL(fileURLWithPath: outbox).standardizedFileURL.path
        if i == o { return "入力と出力に同じフォルダは指定できません" }
        if o.hasPrefix(i + "/") { return "出力フォルダを入力フォルダの中に置くことはできません" }
        return nil
    }

    private func start() {
        engine.setConfig(["watch": ["inbox": inbox, "outbox": outbox, "src": src, "tgt": tgt]])
        engine.startWatch(inbox: inbox, outbox: outbox)
    }

    private func folderRow(_ title: String, _ value: Binding<String>) -> some View {
        HStack {
            Text(title)
            Spacer()
            Text(value.wrappedValue.isEmpty ? "未設定" : value.wrappedValue)
                .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            Button("選択…") {
                let p = NSOpenPanel()
                p.canChooseDirectories = true
                p.canChooseFiles = false
                p.canCreateDirectories = true
                if p.runModal() == .OK, let u = p.url { value.wrappedValue = u.path }
            }.controlSize(.small)
        }
    }
}

struct ModelSettings: View {
    @EnvironmentObject var engine: EngineClient
    @State private var hfToken = ""
    @State private var agreedPlamo = false

    var body: some View {
        Form {
            Section {
                Text("モデルは初回だけインターネットからダウンロードします。以後の処理はすべてオフラインです。保存先：~/Library/Application Support/LocalLingua/models")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("モデル") {
                ForEach(Array(engine.catalog.enumerated()), id: \.offset) { _, m in
                    ModelRow(model: m, hfToken: $hfToken, agreedPlamo: $agreedPlamo)
                }
            }
            Section("話者分けのアクセストークン（任意）") {
                SecureField("Hugging Face のアクセストークン（hf_…）", text: $hfToken)
                Text("pyannoteのページで利用規約に同意したアカウントのトークンを入力してください。トークンは保存されません。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("PLaMo 3 Translate のライセンス") {
                Toggle("PLaMo Community License を確認した（商用利用は事前登録が必要）", isOn: $agreedPlamo)
                Link("ライセンスと商用利用登録", destination: URL(string: "https://plamo.preferredai.jp/info/plamo-community-license")!)
            }
            Section {
                HStack {
                    Button("モデルフォルダを開く") {
                        let url = FileManager.default.homeDirectoryForCurrentUser
                            .appendingPathComponent("Library/Application Support/LocalLingua/models")
                        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
                        NSWorkspace.shared.open(url)
                    }
                    Spacer()
                    Button("再読み込み") { engine.refreshModels() }
                }
            }
        }
        .formStyle(.grouped)
        .onAppear { engine.refreshModels() }
    }
}

struct ModelRow: View {
    @EnvironmentObject var engine: EngineClient
    let model: [String: Any]
    @Binding var hfToken: String
    @Binding var agreedPlamo: Bool
    @State private var confirmDelete = false

    private var id: String { model["id"] as? String ?? "" }
    private var installed: Bool { model["installed"] as? Bool ?? false }
    private var gated: Bool { model["gated"] as? Bool ?? false }
    private var isPlamo: Bool { id.hasPrefix("plamo") }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Image(systemName: installed ? "checkmark.circle.fill" : "arrow.down.circle")
                    .foregroundStyle(installed ? .green : .secondary)
                VStack(alignment: .leading, spacing: 1) {
                    Text(model["title"] as? String ?? id).font(.body.weight(.medium))
                    Text("\(model["purpose"] as? String ?? "")・\(String(format: "%.1f", model["size_gb"] as? Double ?? 0)) GB・\(model["license"] as? String ?? "")\((model["recommended"] as? Bool ?? false) ? "・推奨" : "")")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                action
            }
            if let note = model["note"] as? String, !note.isEmpty {
                Text(note).font(.caption).foregroundStyle(.orange)
            }
            if let d = engine.downloads[id] {
                if d.total > 0 {
                    ProgressView(value: min(Double(d.done) / Double(d.total), 1.0)) {
                        Text("\(ByteCountFormatter.string(fromByteCount: d.done, countStyle: .file)) / \(ByteCountFormatter.string(fromByteCount: d.total, countStyle: .file))")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                } else {
                    ProgressView().progressViewStyle(.linear)
                }
            }
        }
        .padding(.vertical, 2)
    }

    @ViewBuilder private var action: some View {
        if installed {
            HStack(spacing: 8) {
                Text("配置済み").foregroundStyle(.secondary).font(.caption)
                Button("削除…", role: .destructive) { confirmDelete = true }
                    .controlSize(.small)
                    .disabled(!engine.connected)
            }
            .confirmationDialog("\(model["title"] as? String ?? id) を削除しますか？", isPresented: $confirmDelete) {
                Button("削除（\(String(format: "%.1f", model["size_gb"] as? Double ?? 0)) GB を解放）", role: .destructive) {
                    engine.removeModel(id)
                }
                Button("キャンセル", role: .cancel) {}
            } message: {
                Text("このモデルを使う機能は、再度ダウンロードするまで使えなくなります。")
            }
        } else if engine.downloads[id] != nil {
            Button("中止") { engine.cancelDownload(id) }.controlSize(.small)
        } else {
            Button("ダウンロード") { engine.downloadModel(id, token: gated ? hfToken : nil) }
                .controlSize(.small)
                .disabled(!engine.connected || (gated && hfToken.isEmpty) || (isPlamo && !agreedPlamo))
                .help(gated && hfToken.isEmpty ? "アクセストークンを入力してください" :
                      (isPlamo && !agreedPlamo ? "PLaMoのライセンス確認にチェックしてください" : ""))
        }
    }
}

struct EngineSettings: View {
    @EnvironmentObject var engine: EngineClient
    @AppStorage(EngineClient.enginePathKey) private var enginePath = ""

    var body: some View {
        Form {
            Section("処理エンジン") {
                HStack {
                    Text("場所")
                    Spacer()
                    Text(engine.enginePath).foregroundStyle(.secondary).lineLimit(1).truncationMode(.head)
                    Button("変更…") {
                        let p = NSOpenPanel()
                        p.canChooseFiles = true
                        p.showsHiddenFiles = true
                        if p.runModal() == .OK, let u = p.url { enginePath = u.path; engine.restart() }
                    }.controlSize(.small)
                }
                HStack {
                    Text("状態")
                    Spacer()
                    Text(engine.connected ? "接続中（v\(engine.engineVersion)）" : "未接続").foregroundStyle(.secondary)
                    Button("再起動") { engine.restart() }.controlSize(.small)
                }
            }
            Section {
                Text("エンジンは `locallingua serve` を子プロセスとして起動します。ターミナルからも同じエンジンをCLIとして使えます。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
    }
}
