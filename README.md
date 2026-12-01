<p align="center">
  <img src="assets/icon/AppIcon-1024.png" width="128" alt="LocalLingua icon">
</p>

# LocalLingua

翻訳・文字起こし・音声化（TTS）の下処理を、Mac上のローカルモデルだけで行う制作支援アプリ。外部APIを呼ばず、モデル配置後は完全オフラインで動作する。

> **ステータス：全機能を実装済み・実機検証中**。仕様は [docs/local-tool-spec.md](docs/local-tool-spec.md)、UIとエンジンの通信仕様は [docs/protocol.md](docs/protocol.md)、ベンチマークは [docs/benchmark-stage1.md](docs/benchmark-stage1.md) を参照。

## ダウンロード（アプリ）

[Releases](https://github.com/kiyohken2000/LocalLingua/releases) から `LocalLingua-<version>-macos-arm64.zip` をダウンロードし、展開した `LocalLingua.app` を「アプリケーション」フォルダに移してください。Pythonや各ライブラリは同梱済みで、Homebrewなどの準備は不要です（Apple Silicon、macOS 14以降。署名・公証済み）。

起動後、**設定 → モデル** で使いたいモデルを選んでダウンロードします（初回のみインターネット接続が必要。不要になったモデルはそこから削除できます）。

## 開発用セットアップ

```sh
brew install ffmpeg espeak-ng
cd engine
python3.13 -m venv .venv
.venv/bin/pip install -e '.[mlx,llamacpp,dev]' pypdfium2 mlx-audio 'misaki[ja]' num2words phonemizer pyannote.audio
.venv/bin/python -m spacy download en_core_web_sm   # 英語TTS用
cd .. && app/build.sh --install                     # アプリと ll-ocr をビルドして /Applications へ
```

配布用（Python同梱・署名・公証）のビルドは `app/release.sh`（Developer ID 証明書と `notarytool` の認証情報が必要。手順はスクリプト冒頭のコメント参照）。

モデルは `~/Library/Application Support/LocalLingua/models/` に置く（`engine/.venv/bin/locallingua models` で配置状況を確認）。

| フォルダ名 | 取得元（Hugging Face） |
|---|---|
| `whisper-large-v3-turbo` | mlx-community/whisper-large-v3-turbo |
| `plamo-3-translate-8b-MLX-4bit` | pfnet/plamo-3-translate-8b-MLX-4bit |
| `Hy-MT3-7B-GGUF` | tencent/Hy-MT3-7B-GGUF（`Hy-MT3-7B-Q8_0.gguf`） |
| `Kokoro-82M-bf16` | mlx-community/Kokoro-82M-bf16 |
| `pyannote-speaker-diarization-community-1` | pyannote/speaker-diarization-community-1（利用規約への同意とトークンが必要。任意） |

## エンジンCLI

```sh
cd engine
.venv/bin/locallingua translate ../testdata/01-manual-ja.txt --src ja --tgt en --glossary ../testdata/04-glossary.csv
.venv/bin/locallingua transcribe ../testdata/07-lecture-en.mp3 --formats txt,srt
.venv/bin/locallingua tts ../testdata/05-tts-ja.txt --lang ja
.venv/bin/locallingua pipeline 1 ../testdata/08-video-ja.mp4 --tgt en   # 1〜5 のプリセット
.venv/bin/locallingua watch --inbox ~/Drive/inbox --outbox ~/Drive/outbox
.venv/bin/locallingua queue list                  # 中断したジョブは queue run で再開
.venv/bin/pytest                                  # モデル不要のテスト
```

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
docs/         仕様書・通信仕様・ベンチマーク
engine/       処理エンジン（Python、CLI／serveモード）
app/          macOSアプリ（SwiftUI。app/build.sh でビルド）
tools/ll-ocr/ OCR用の小さなCLI（Swift、Vision framework）
testdata/     受け入れ条件・ベンチマーク用のサンプル（合成音声・架空の文書）
assets/icon/  アプリアイコン（1024px PNG、.icns、Xcode用 AppIcon.appiconset）
```

## 注意

- モデルファイルはリポジトリに含まれません。初回に手動で配置します（上の表を参照）。
- 各モデルのライセンスに従ってください。PLaMo 3 Translate は商用利用に登録が必要です（PLaMo Community License）。
- `testdata/` には実際の業務ファイルを置かないでください。

## ライセンス

[MIT License](LICENSE)

このライセンスはこのリポジトリのコードとドキュメントに適用されます。アプリが使用する各モデル（Whisper、PLaMo 3 Translate、Hy-MT3、Kokoro など）にはそれぞれのライセンスが適用されます。
