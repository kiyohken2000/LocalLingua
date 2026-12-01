import AppKit
import SwiftUI

struct SettingsView: View {
    var body: some View {
        TabView {
            WatchSettings().tabItem { Label("フォルダ監視", systemImage: "folder.badge.gearshape") }
            ModelSettings().tabItem { Label("モデル", systemImage: "cpu") }
            EngineSettings().tabItem { Label("エンジン", systemImage: "gearshape") }
        }
        .frame(width: 560, height: 420)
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

    var body: some View {
        Form {
            Section("配置済みのモデル") {
                row("文字起こし（Whisper）", engine.modelAvailable("whisper"))
                row("翻訳（PLaMo 3 Translate）", engine.modelAvailable("plamo"))
                row("翻訳（Hy-MT3）", engine.modelAvailable("hymt"))
                row("音声化（Kokoro）", engine.modelAvailable("kokoro"))
                row("話者分け（pyannote）", engine.modelAvailable("diarization"))
                row("OCR（ll-ocr / Vision）", engine.modelAvailable("ocr"))
            }
            Section {
                Text("モデルの配置先：~/Library/Application Support/LocalLingua/models").font(.caption)
                Button("モデルフォルダを開く") {
                    let url = FileManager.default.homeDirectoryForCurrentUser
                        .appendingPathComponent("Library/Application Support/LocalLingua/models")
                    NSWorkspace.shared.open(url)
                }
            }
        }
        .formStyle(.grouped)
    }

    private func row(_ title: String, _ ok: Bool) -> some View {
        HStack {
            Image(systemName: ok ? "checkmark.circle.fill" : "xmark.circle").foregroundStyle(ok ? .green : .secondary)
            Text(title)
            Spacer()
            Text(ok ? "利用可能" : "未配置").foregroundStyle(.secondary)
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
