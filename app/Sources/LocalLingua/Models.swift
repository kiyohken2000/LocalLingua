import Foundation

/// What the user wants to do with the dropped files.
enum TaskKind: String, CaseIterable, Identifiable {
    case translate, transcribe, tts
    case videoToSubtitles = "video_to_subtitles"
    case audioToText = "audio_to_text"
    case textToSpeech = "text_to_speech"
    case meeting
    case scanToText = "scan_to_text"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .translate: return "翻訳"
        case .transcribe: return "文字起こし"
        case .tts: return "音声化（TTS）"
        case .videoToSubtitles: return "① 動画→翻訳字幕"
        case .audioToText: return "② 音声→翻訳文"
        case .textToSpeech: return "③ 文章→外国語音声"
        case .meeting: return "④ 議事録用起こし"
        case .scanToText: return "⑤ スキャンPDF→翻訳文"
        }
    }

    var hint: String {
        switch self {
        case .translate: return "txt / md / srt / pdf"
        case .transcribe, .meeting: return "mp3 / wav / m4a / mp4 / mov"
        case .tts: return "txt / md"
        case .videoToSubtitles: return "mp4 / mov / 音声"
        case .audioToText: return "mp3 / wav / m4a"
        case .textToSpeech: return "txt / md"
        case .scanToText: return "pdf"
        }
    }

    /// kind sent to the engine
    var engineKind: String {
        switch self {
        case .translate: return "translate"
        case .transcribe: return "transcribe"
        case .tts: return "tts"
        default: return "pipeline"
        }
    }

    var isPipeline: Bool { engineKind == "pipeline" }
    var needsTarget: Bool { ![.transcribe, .tts, .meeting].contains(self) }
    var usesTranscription: Bool { [.transcribe, .videoToSubtitles, .audioToText, .meeting].contains(self) }
    var usesTranslation: Bool { needsTarget }
    var usesTTS: Bool { [.tts, .textToSpeech].contains(self) }
    var allowsAutoSource: Bool { [.transcribe, .videoToSubtitles, .audioToText, .meeting].contains(self) }

    static let single: [TaskKind] = [.translate, .transcribe, .tts]
    static let pipelines: [TaskKind] = [.videoToSubtitles, .audioToText, .textToSpeech, .meeting, .scanToText]

    static func from(kind: String, preset: String?) -> TaskKind? {
        if let p = preset, let t = TaskKind(rawValue: p) { return t }
        return TaskKind(rawValue: kind)
    }
}

struct JobItem: Identifiable, Equatable {
    let id: String
    var kind: String
    var file: String
    var status: String
    var error: String?
    var preset: String?
    var outputDir: String?
    var stage: String?
    var done: Int = 0
    var total: Int = 0
    var outputs: [String] = []

    var fraction: Double? { total > 0 ? Double(done) / Double(total) : nil }

    var taskTitle: String {
        TaskKind.from(kind: kind, preset: preset)?.title ?? kind
    }

    var statusTitle: String {
        switch status {
        case "queued": return "待機中"
        case "running": return "処理中"
        case "done": return "完了"
        case "failed": return "失敗"
        case "cancelled": return "取消"
        case "paused": return "一時停止"
        case "interrupted": return "中断（再開待ち）"
        default: return status
        }
    }

    var stageTitle: String {
        switch stage {
        case "load_audio": return "音声読み込み"
        case "vad": return "無音検出"
        case "transcribe": return "文字起こし"
        case "diarize": return "話者分け"
        case "extract": return "PDF抽出"
        case "translate": return "翻訳"
        case "tts": return "音声合成"
        default: return stage ?? ""
        }
    }
}

struct LogLine: Identifiable {
    let id = UUID()
    let date: Date
    let level: String
    let text: String
}

/// Language list: major languages first, the rest sorted by display name.
enum Languages {
    static let major = ["ja", "en", "zh-Hans", "zh-Hant", "ko", "es", "fr", "de", "pt", "it"]

    static func name(_ code: String) -> String {
        if code == "auto" { return "自動判定" }
        let loc = Locale(identifier: "ja_JP")
        return loc.localizedString(forIdentifier: code) ?? code
    }

    static func ordered(_ all: [String]) -> (major: [String], others: [String]) {
        let set = Set(all)
        let m = major.filter { set.contains($0) || all.isEmpty }
        let others = all.filter { !major.contains($0) }.sorted { name($0) < name($1) }
        return (m, others)
    }
}
