import Foundation

/// Turns engine log events (English, machine-oriented) into short Japanese lines for the log pane.
enum LogText {
    static func japanese(_ e: [String: Any], fileName: (String) -> String?) -> String {
        let msg = e["message"] as? String ?? ""
        let file = (e["job_id"] as? String).flatMap(fileName) ?? (e["file"] as? String)
        let prefix = file.map { "\($0)：" } ?? ""
        func v(_ k: String) -> String { e[k].map { "\($0)" } ?? "" }

        let engineName: (String) -> String = {
            switch $0 { case "plamo": return "PLaMo 3 Translate"; case "hymt": return "Hy-MT3"; default: return $0 }
        }
        let text: String
        switch msg {
        case "translation engine selected":
            let why = ["plamo-pair": "日英のため", "default": "PLaMo非対応の言語のため", "ocr-text": "OCR由来の文のため",
                       "explicit": "指定どおり", "fallback": "PLaMoが使えないため代替"][v("reason")] ?? v("reason")
            text = "翻訳エンジン：\(engineName(v("engine")))（\(why)）"
        case "resuming translation": text = "翻訳を再開（\(v("done"))/\(v("total")) 区間は完了済み）"
        case "glossary term not reflected": text = "用語集の訳語が反映されていない区間があります（\(v("segment"))）"
        case "translation finished": text = "翻訳が完了：\(v("output"))"
        case "OCR used for image pages": text = "画像のページをOCRしました（\(v("pages")) ページ）"
        case "subtitle lines over the length limit": text = "1行の文字数が上限を超えた字幕があります（\(v("blocks")) ブロック）"
        case "repeated sentences detected": text = "同じ文の繰り返しを検出しました（\(v("count")) 件）。要確認"
        case "transcription finished": text = "文字起こしが完了（\(v("segments")) 区間、要確認 \(v("needs_review")) 件）"
        case "tts voice selected":
            text = "音声：\(v("engine") == "kokoro" ? "Kokoro" : "macOSの音声") \(v("voice"))"
        case "tts finished": text = "音声化が完了：\(v("output"))（\(v("seconds")) 秒）"
        case "recovered interrupted jobs": text = "中断していたジョブを再開します（\(v("count")) 件）"
        case "watching": text = "フォルダ監視中"
        case "file already processed; skipped": text = "処理済みのファイルのためスキップしました"
        case "no default job for this file type; skipped": text = "この種類のファイルは自動処理の対象外のためスキップしました"
        case "giving up on file after retries": text = "ファイルを読み込めないため、処理をあきらめました"
        default:
            if msg.hasPrefix("speaker diarization skipped") { text = "話者分けをスキップしました（話者ラベルなしで出力）" }
            else if msg.hasPrefix("PLaMo unavailable") { text = "PLaMoが使えないため、Hy-MT3で翻訳します" }
            else if msg.hasPrefix("cannot read file from inbox") { text = "ファイルを読み込めません。再試行します（\(v("attempt")) 回目）" }
            else if msg.hasPrefix("could not move file") { text = "_processed に移動できませんでした（ハッシュで二重処理を防ぎます）" }
            else if msg.hasPrefix("watch error") { text = "フォルダ監視でエラー：\(msg)" }
            else { text = msg }
        }
        return prefix + text
    }
}
