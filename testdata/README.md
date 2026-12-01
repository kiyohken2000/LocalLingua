# LocalLingua テストデータ

仕様書（local-tool-spec.md）の受け入れ条件を確認するためのサンプル一式。

| ファイル | 用途 |
|---|---|
| 01-manual-ja.txt | 翻訳テスト（日→英）。用語集04と併用 |
| 02-guide-en.md | 翻訳テスト（英→日）。見出し・表・リンクの構造保持を確認 |
| 03-dialogue-ja.srt | 字幕翻訳テスト。タイムコード保持を確認 |
| 04-glossary.csv | 用語集（01の翻訳で反映されるか確認） |
| 05-tts-ja.txt | TTSテスト（約450字。長文分割の確認） |
| 06-meeting-ja.mp3 | 文字起こしテスト（2話者・約1分半） |
| 06-meeting-ja-groundtruth.txt | 06の正解テキスト（話者つき） |
| 07-lecture-en.mp3 | 英語の文字起こしテスト（約40秒） |
| 07-lecture-en-groundtruth.txt | 07の正解テキスト |
| 08-video-ja.mp4 | パイプライン「動画→翻訳字幕」テスト（音声は06と同じ） |
| 09-text-ja.pdf | テキスト抽出テスト（テキストレイヤーあり） |
| 10-scanned-ja.pdf | OCRテスト（画像だけのPDF。中身は09と同じ文面） |

音声は合成音声（gTTS、話者Bはピッチを下げて区別）で作成。正解テキストとの差分で起こし精度を測れる。
