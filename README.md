<p align="center">
  <img src="assets/icon/AppIcon-1024.png" width="128" alt="LocalLingua icon">
</p>

# LocalLingua

翻訳・文字起こし・音声化（TTS）の下処理を、Mac上のローカルモデルだけで行う制作支援アプリ。外部APIを呼ばず、モデル配置後は完全オフラインで動作する。

> **ステータス：第1段階（エンジンCLI）実装中**。仕様は [docs/local-tool-spec.md](docs/local-tool-spec.md) を参照。

## エンジンCLI（第1段階）

```sh
cd engine
python3.13 -m venv .venv && .venv/bin/pip install -e '.[mlx,dev]'
.venv/bin/locallingua models                      # モデルの配置状況
.venv/bin/locallingua translate ../testdata/01-manual-ja.txt --src ja --tgt en --glossary ../testdata/04-glossary.csv
.venv/bin/locallingua transcribe ../testdata/07-lecture-en.mp3 --formats txt,srt
.venv/bin/locallingua queue list                  # 中断したジョブは queue run で再開
.venv/bin/pytest                                  # モデル不要のテスト
```

文字起こしには ffmpeg（`brew install ffmpeg`）が必要。

## できること（予定）

- **文字起こし**：音声・動画から txt / タイムスタンプ付きtxt / srt / vtt を出力。区間ごとの確信度を残し、要確認箇所を判定する
- **翻訳**：txt / md / srt / pdf（スキャンPDFはOCR）。md・srtの構造とタイムコードを保持し、用語集に対応。原文と下訳を並べた対訳ファイルも出力する
- **TTS**：txt / md を音声化（wav / mp3）
- **パイプライン**：「動画→翻訳字幕」「スキャンPDF→翻訳文」などをワンクリックで連続実行
- **フォルダ監視**：Googleドライブの同期フォルダを監視し、置かれたファイルを自動処理
- **ジョブmanifest**：使用エンジン・モデル・言語ペアなどを記録したjsonを出力に添える

## 構成（予定）

| 層 | 技術 |
|---|---|
| UI | SwiftUI |
| 処理エンジン | Python 3.11+（UIなしでもCLIとして単体動作。UIとは標準入出力のJSON Linesで通信） |
| 文字起こし | mlx-whisper（Whisper large-v3-turbo / large-v3）＋ Silero VAD |
| 翻訳 | PLaMo 3 Translate（日英）と Hy-MT3（その他の言語）を言語ペアで振り分け |
| OCR | macOS Vision framework |
| TTS | Kokoro-82M（mlx-audio）、非対応言語は macOS `say` |

対象マシン：Apple Silicon Mac（M1 Pro 32GB / M2 Air 24GB で動作確認予定）

## リポジトリ構成

```
docs/         仕様書
engine/       処理エンジン（Python、CLI）
testdata/     受け入れ条件・ベンチマーク用のサンプル（合成音声・架空の文書）
assets/icon/  アプリアイコン（1024px PNG、.icns、Xcode用 AppIcon.appiconset）
```

## 注意

- モデルファイルはリポジトリに含まれません。初回に手動で配置します（配置先・手順は実装時に記載）。
- 各モデルのライセンスに従ってください。PLaMo 3 Translate は商用利用に登録が必要です（PLaMo Community License）。
- `testdata/` には実際の業務ファイルを置かないでください。

## ライセンス

[MIT License](LICENSE)

このライセンスはこのリポジトリのコードとドキュメントに適用されます。アプリが使用する各モデル（Whisper、PLaMo 3 Translate、Hy-MT3、Kokoro など）にはそれぞれのライセンスが適用されます。
