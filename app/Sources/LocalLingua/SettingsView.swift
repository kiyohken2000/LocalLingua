import AppKit
import SwiftUI

struct SettingsView: View {
    @AppStorage("settingsTab") private var tab = "models"

    var body: some View {
        TabView(selection: $tab) {
            WatchSettings().tabItem { Label("フォルダ監視", systemImage: "folder.badge.gearshape") }.tag("watch")
            ModelSettings().tabItem { Label("モデル", systemImage: "cpu") }.tag("models")
            EngineSettings().tabItem { Label("エンジン", systemImage: "gearshape") }.tag("engine")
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
    @State private var agreedPlamo = false

    var body: some View {
        Form {
            Section {
                Text("使うモデルを選んでダウンロードしてください。ダウンロードのときだけインターネットに接続し、以後の処理はすべてオフラインです。保存先：~/Library/Application Support/LocalLingua/models")
                    .font(.caption).foregroundStyle(.secondary)
                Toggle(isOn: $agreedPlamo) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("PLaMo Community License を確認した")
                        Link("ライセンスと商用利用登録（受託業務は商用利用）", destination: URL(string: "https://plamo.preferredai.jp/info/plamo-community-license")!)
                            .font(.caption)
                    }
                }
            }
            Section("モデル") {
                ForEach(Array(engine.catalog.enumerated()), id: \.offset) { _, m in
                    ModelRow(model: m, agreedPlamo: $agreedPlamo)
                }
            }
            HFTokenSection()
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
    @Binding var agreedPlamo: Bool
    @State private var confirmDelete = false
    @State private var askToken = false

    private var id: String { model["id"] as? String ?? "" }
    private var installed: Bool { model["installed"] as? Bool ?? false }
    private var gated: Bool { model["gated"] as? Bool ?? false }
    private var isPlamo: Bool { id.hasPrefix("plamo") }
    private var sizeText: String {
        let gb = model["size_gb"] as? Double ?? 0
        return gb < 1 ? "\(Int((gb * 1000).rounded())) MB" : String(format: "%.1f GB", gb)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Image(systemName: installed ? "checkmark.circle.fill" : "arrow.down.circle")
                    .foregroundStyle(installed ? .green : .secondary)
                VStack(alignment: .leading, spacing: 1) {
                    Text(model["title"] as? String ?? id).font(.body.weight(.medium))
                    Text("\(model["purpose"] as? String ?? "")・\(sizeText)・\(model["license"] as? String ?? "")\((model["recommended"] as? Bool ?? false) ? "・推奨" : "")")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                action
            }
            if let note = model["note"] as? String, !note.isEmpty {
                Text(note).font(.caption).foregroundStyle(.orange)
            }
            if !installed && engine.downloads[id] == nil {
                if isPlamo && !agreedPlamo {
                    Text("ダウンロードするには、上の「PLaMo Community License を確認した」をオンにしてください。")
                        .font(.caption).foregroundStyle(.secondary)
                }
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
                Button("削除（\(sizeText) を解放）", role: .destructive) {
                    engine.removeModel(id)
                }
                Button("キャンセル", role: .cancel) {}
            } message: {
                Text("このモデルを使う機能は、再度ダウンロードするまで使えなくなります。")
            }
        } else if engine.downloads[id] != nil {
            Button("中止") { engine.cancelDownload(id) }.controlSize(.small)
        } else {
            Button(gated ? "ダウンロード…" : "ダウンロード") {
                if gated { askToken = true } else { engine.downloadModel(id) }
            }
            .controlSize(.small)
            .disabled(!engine.connected || (isPlamo && !agreedPlamo))
            .help(isPlamo && !agreedPlamo ? "PLaMoのライセンス確認をオンにしてください" : "")
            .sheet(isPresented: $askToken) { TokenSheet(modelId: id, isPresented: $askToken).environmentObject(engine) }
        }
    }
}

enum TokenSource: String { case saved, cli, manual }

struct TokenSheet: View {
    @EnvironmentObject var engine: EngineClient
    let modelId: String
    @Binding var isPresented: Bool
    @State private var source: TokenSource = .manual
    @State private var token = ""
    @State private var save = true

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Hugging Face のアクセストークン").font(.headline)
            Text("このモデルは、Hugging Faceで利用規約に同意したアカウントでのみダウンロードできます。")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Link("利用規約のページを開く", destination: URL(string: "https://huggingface.co/pyannote/speaker-diarization-community-1")!)
                .font(.caption)
            Picker("トークン", selection: $source) {
                if engine.hfTokenSaved { Text("キーチェーンに保存したトークン").tag(TokenSource.saved) }
                if engine.hfCliLogin { Text("Hugging Face CLI のログイン情報（hf auth login）").tag(TokenSource.cli) }
                Text("トークンを入力する").tag(TokenSource.manual)
            }
            .pickerStyle(.radioGroup)
            if source == .manual {
                SecureField("hf_…", text: $token)
                Toggle("キーチェーンに保存する", isOn: $save)
                    .help("macOSのキーチェーンに保存し、次回から入力を省けます。設定画面から削除できます。")
            }
            HStack {
                Spacer()
                Button("キャンセル", role: .cancel) { isPresented = false }
                Button("ダウンロード") { start() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(source == .manual && token.isEmpty)
            }
        }
        .padding(20)
        .frame(width: 460)
        .onAppear {
            source = engine.hfTokenSaved ? .saved : (engine.hfCliLogin ? .cli : .manual)
        }
    }

    private func start() {
        switch source {
        case .saved:
            engine.downloadModel(modelId, token: KeychainStore.get(EngineClient.hfAccount))
        case .cli:
            engine.downloadModel(modelId, useCliToken: true)
        case .manual:
            if save {
                KeychainStore.set(token, for: EngineClient.hfAccount)
                engine.hfTokenSaved = true
            }
            engine.downloadModel(modelId, token: token)
        }
        isPresented = false
    }
}

struct HFTokenSection: View {
    @EnvironmentObject var engine: EngineClient
    @State private var confirm = false

    var body: some View {
        Section("Hugging Face のアクセストークン（話者分けモデルのダウンロード用）") {
            HStack {
                Image(systemName: engine.hfTokenSaved ? "key.fill" : "key").foregroundStyle(engine.hfTokenSaved ? .green : .secondary)
                Text(engine.hfTokenSaved ? "キーチェーンに保存済み" : "保存していません")
                Spacer()
                if engine.hfTokenSaved {
                    Button("削除…", role: .destructive) { confirm = true }.controlSize(.small)
                }
            }
            .confirmationDialog("保存したトークンを削除しますか？", isPresented: $confirm) {
                Button("削除", role: .destructive) {
                    KeychainStore.delete(EngineClient.hfAccount)
                    engine.hfTokenSaved = false
                }
                Button("キャンセル", role: .cancel) {}
            }
            HStack {
                Image(systemName: engine.hfCliLogin ? "terminal.fill" : "terminal").foregroundStyle(engine.hfCliLogin ? .green : .secondary)
                Text(engine.hfCliLogin ? "Hugging Face CLI のログイン情報があります（hf auth login）" : "Hugging Face CLI のログイン情報はありません")
                    .foregroundStyle(engine.hfCliLogin ? .primary : .secondary)
            }
        }
    }
}

struct EngineSettings: View {
    @EnvironmentObject var engine: EngineClient
    @AppStorage(EngineClient.enginePathKey) private var enginePath = ""
    @AppStorage(ControlServer.enabledKey) private var controlEnabled = false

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
            Section("開発者向け") {
                Toggle("外部からの操作を許可（app/llctl）", isOn: $controlEnabled)
                    .onChange(of: controlEnabled) { _, on in
                        if on { ControlServer.shared.start(engine: engine) } else { ControlServer.shared.stop() }
                    }
                Text("オンにすると、このMacの同じユーザーのスクリプトから画面の操作とスクリーンショットができます。通常はオフのままにしてください。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section {
                Text("エンジンは `locallingua serve` を子プロセスとして起動します。ターミナルからも同じエンジンをCLIとして使えます。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
    }
}
