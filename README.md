<p align="center">
  <img src="assets/icon/AppIcon-1024.png" width="128" alt="LocalLingua icon">
</p>

# LocalLingua

翻訳・文字起こし・音声化（TTS）の下処理を、Mac上のローカルモデルだけで行う制作支援アプリ。外部APIを呼ばず、モデルを配置したあとは完全オフラインで動作する。下処理（文字起こし・下訳・音声化）をこのアプリで行い、最終仕上げは別途（Claudeなど）で行う分担を想定している。

**[最新版をダウンロード](https://github.com/kiyohken2000/LocalLingua/releases/latest)**（Apple Silicon / macOS 14以降、署名・公証済み）

## できること

- **文字起こし**：mp3 / wav / m4a / mp4 / mov → txt / タイムスタンプ付きtxt / srt / vtt。無音検出（VAD）つきで長時間の音声も分割処理。区間ごとの確信度を残し、要確認の区間（低確信度・反復・典型的な幻覚フレーズなど）を判定する
- **翻訳**：txt / md / srt / pdf。Markdownの見出し・表・リンク・コード、srtの番号とタイムコードを保持し、テキストだけを訳す。スキャンPDFはOCRしてから訳す
  - 日英は **PLaMo 3 Translate**、それ以外の言語（102言語）は **Hy-MT3** に自動で振り分け
  - 用語集（CSV）、文体（常体／敬体）、前後の文脈を考慮した翻訳
  - 原文と下訳を区間IDつきで並べた**対訳ファイル**を同時に出力
- **音声化（TTS）**：txt / md → mp3 / wav。Kokoro-82M（日・英・中・西・仏・伊・葡・ヒンディー）、その他の言語は macOS の音声
- **話者分け**：pyannote による話者ラベル（ベストエフォート、任意）
- **パイプライン**：ワンクリックで複数工程を連続実行
  1. 動画→翻訳字幕　2. 音声→翻訳文　3. 文章→外国語音声　4. 議事録用起こし（話者分けつき）　5. スキャンPDF→翻訳文
- **キュー**：複数ファイルを順番に処理。一時停止・取り消し・中断からの再開（アプリを終了しても、次回は続きから）
- **フォルダ監視**：Googleドライブの同期フォルダなどを監視し、置かれたファイルを自動で処理（書き込み完了の待機、二重処理防止つき）
- **ジョブmanifest**：使用エンジン・モデル・言語ペア・警告の集計などを記録したjsonを出力に添える（フルパスや本文は含まない）

## インストール

1. [Releases](https://github.com/kiyohken2000/LocalLingua/releases/latest) から `LocalLingua-<version>-macos-arm64.zip` をダウンロードして展開し、`LocalLingua.app` を「アプリケーション」フォルダに移す
2. 起動して **設定 → モデル** を開き、使う機能のモデルを選んでダウンロードする（初回のみインターネット接続が必要）

Pythonや各ライブラリはアプリに同梱済みで、Homebrewなどの準備は不要。アプリの容量は約2.2GB。

### モデル

モデルは手動で選んでダウンロードする。不要になったモデルは同じ画面から削除できる。保存先は `~/Library/Application Support/LocalLingua/models/`。

| モデル | 用途 | サイズ | ライセンス |
|---|---|---|---|
| Whisper large-v3-turbo | 文字起こし（標準） | 1.6GB | MIT |
| Whisper large-v3 | 文字起こし（品質重視・任意） | 3.1GB | MIT |
| PLaMo 3 Translate 8B（MLX 4bit） | 翻訳（日英） | 6.1GB | PLaMo Community License |
| PLaMo 3 Translate 2B（MLX 4bit） | 翻訳（日英・軽量・任意） | 2.4GB | PLaMo Community License |
| Hy-MT3 7B（GGUF Q8_0） | 翻訳（その他の言語・OCR文） | 8.7GB | Apache-2.0 |
| Hy-MT3 1.8B（GGUF Q8_0） | 翻訳（その他の言語・軽量・任意。非推奨） | 1.9GB | Apache-2.0 |
| Kokoro-82M | 音声化 | 0.4GB | Apache-2.0 |
| pyannote speaker-diarization-community-1 | 話者分け（任意） | 0.03GB | CC-BY-4.0 |

- **PLaMo 3 Translate を商用利用（受託業務を含む）する場合は、事前に[利用登録](https://plamo.preferredai.jp/info/plamo-community-license)が必要**（直近の売上が10億円以下なら無料）。
- pyannote は、Hugging Face で[利用規約に同意](https://huggingface.co/pyannote/speaker-diarization-community-1)したアカウントのアクセストークンが必要。ダウンロード時に次のどれかを選ぶ。
  - その場で入力する（「キーチェーンに保存」にチェックすると次回から入力不要）
  - キーチェーンに保存済みのトークンを使う
  - ターミナルで `hf auth login` 済みなら、そのログイン情報を使う
- トークンは macOS のキーチェーンにだけ保存し、設定ファイルには書かない。削除は **設定 → モデル** の「Hugging Face のアクセストークン」から。
- 翻訳中は約8GBのメモリを使う。24GB以上のMacを推奨。
- 軽量モデルについて（[ベンチマーク](docs/benchmark-stage1.md)の結果）
  - **PLaMo 3 Translate 2B**：8Bの約2.7倍速く、メモリは約半分（約4GB）。品質は8Bに近く、メモリに余裕がないときの選択肢になる。
  - **Hy-MT3 1.8B は推奨しない**。前後の文脈を渡すとプロンプトの見出しや文脈の文が訳文に混ざり、文脈なしでは短い区間の誤訳が目立つ。その他の言語とスキャンPDFは 7B を使う。

## 使い方

1. 左側で処理の種類（翻訳／文字起こし／音声化／パイプライン①〜⑤）と言語・出力形式を選ぶ
2. ファイル（またはフォルダ）をドロップする
3. 右側のキューで進捗を確認する。処理中のジョブが一番上、その下に待機中（処理する順）、完了済み（新しい順）が並ぶ。完了すると通知が出る。行をダブルクリックすると出力フォルダが開く

出力先は既定で入力ファイルと同じフォルダの `output/`（変更可）。同名のファイルがある場合は上書きせず `_2`、`_3` … を付ける。

| 出力 | ファイル名の例 |
|---|---|
| 翻訳 | `manual_en.txt`、`talk_en.srt` |
| 対訳ファイル | `manual_bilingual_ja-en.md` |
| 文字起こし | `meeting.txt`、`meeting_ts.txt`（時刻付き）、`meeting.srt`、`meeting.vtt` |
| 音声化 | `script_en.mp3` |
| manifest | `manual.manifest.json` |
| 中間ファイル | `output/work/<ジョブID>/`（文字起こしの区間データ `segments.jsonl` など） |

**フォルダ監視**は **設定 → フォルダ監視** で入力（inbox）と出力（outbox）を指定して開始する。ファイルの種類ごとの既定動作は、mp4/mov→①動画→翻訳字幕、pdf→⑤スキャンPDF→翻訳文、音声→文字起こし、txt/md/srt→翻訳。処理したファイルは inbox 内の `_processed/` に移動する。Googleドライブを使う場合、inboxは「ミラーリング」または「オフラインで使用可能」に設定すること。

## 構成

| 層 | 技術 |
|---|---|
| UI | SwiftUI（`app/`）。処理ロジックは持たず、エンジンへの指示と進捗表示のみ |
| 処理エンジン | Python 3.13（`engine/`）。UIからは `locallingua serve` として子プロセスで起動し、標準入出力の JSON Lines で通信（[docs/protocol.md](docs/protocol.md)）。ジョブごとに別プロセスで実行するため、モデルのメモリは確実に解放され、エンジンが落ちてもUIは落ちない。ターミナルからCLIとしても使える |
| 文字起こし | mlx-whisper（Whisper large-v3-turbo / large-v3）＋ Silero VAD |
| 翻訳 | PLaMo 3 Translate（mlx-lm）と Hy-MT3（llama.cpp） |
| OCR | `ll-ocr`（Swift製の小さなCLI、macOS Vision framework。`tools/ll-ocr/`） |
| PDF | pypdfium2（ページごとにテキストの有無を判定し、ないページはOCR） |
| 音声の読み書き | PyAV（FFmpegライブラリ同梱） |
| TTS | Kokoro-82M（mlx-audio）、非対応言語は macOS `say` |
| 話者分け | pyannote.audio |

## 開発

### セットアップ

```sh
cd engine
python3.13 -m venv .venv
.venv/bin/pip install -e '.[mlx,llamacpp,dev]'
.venv/bin/python -m spacy download en_core_web_sm   # 英語TTSの発音処理用
.venv/bin/pytest                                    # モデル不要のテスト
cd .. && app/build.sh --install                     # 開発版アプリと ll-ocr をビルドして /Applications へ
```

開発版アプリは `engine/.venv` のエンジンを呼び出す（設定の「エンジン」タブで変更可）。モデルはアプリの設定画面か、`engine/.venv/bin/locallingua models download <ID>` で取得する（`locallingua models catalog` でID一覧）。

### エンジンCLI

```sh
cd engine
.venv/bin/locallingua models                      # モデルの配置状況
.venv/bin/locallingua translate ../testdata/01-manual-ja.txt --src ja --tgt en --glossary ../testdata/04-glossary.csv
.venv/bin/locallingua transcribe ../testdata/07-lecture-en.mp3 --formats txt,srt
.venv/bin/locallingua tts ../testdata/05-tts-ja.txt --lang ja
.venv/bin/locallingua pipeline 1 ../testdata/08-video-ja.mp4 --tgt en   # プリセット 1〜5
.venv/bin/locallingua watch --inbox ~/Drive/inbox --outbox ~/Drive/outbox
.venv/bin/locallingua queue list                  # 中断したジョブは queue run で再開
```

### 外部操作モード（開発者向け）

起動中のアプリを、ターミナルやClaudeなどのエージェントから操作するための仕組み。**既定はオフ**。`open -a LocalLingua --args --control` で起動するか、**設定 → エンジン** の「外部からの操作を許可」をオンにすると、`~/Library/Application Support/LocalLingua/control.sock`（本人のみ読み書き可）で待ち受ける。クライアントは `app/llctl`（v0.1.2 以降はアプリ内の `LocalLingua.app/Contents/Resources/bin/llctl` にも同梱）。

```sh
app/llctl state                                   # 画面の設定・キュー・モデルの状態（JSON）
app/llctl set task=translate src=ja tgt=en numSpeakers=2
app/llctl drop testdata/01-manual-ja.txt          # ファイルをドロップしたのと同じ
app/llctl snapshot main out.png                   # ウィンドウの画像（画面収録の許可は不要）
app/llctl open settings models                    # 設定画面を開く（watch / models / engine）
app/llctl action download_model kokoro            # pause / resume / cancel_job / remove_model など
```

変更できる設定やアクションの一覧は `app/llctl`（引数なし）で表示される。使わないときはオフにしておくこと。

#### Claude Code から操作する

このリポジトリには、Claude Code 用の操作ガイド（スキル）[.claude/skills/locallingua/SKILL.md](.claude/skills/locallingua/SKILL.md) が入っている。リポジトリを clone してそのフォルダで Claude Code を起動し、アプリ側で外部操作をオンにしておけば、次のように頼むだけでよい。設定の選び方、完了の待ち方、結果の報告、確認が必要な操作（モデルのダウンロード・削除など）、設定を元に戻すことは、スキルに書いてある。

```
~/Downloads/meeting.m4a を議事録用に文字起こしして。話者は3人。
```

```
~/Downloads/talk.mp4 を英語字幕にして、仕上げた字幕を talk_en_final.srt で保存して。
```

- 処理の種類（翻訳／文字起こし／音声化／パイプライン①〜⑤）、言語、出力形式、話者数を書いておくと、推測で設定を変えずに済む。
- 確認の表示が多い場合は、`.claude/settings.json` の許可に `Bash(app/llctl:*)` と `Bash(/Applications/LocalLingua.app/Contents/Resources/bin/llctl:*)` を加える。

### 配布用ビルド

```sh
app/release.sh             # Python同梱 → 署名 → 公証 → build/release/LocalLingua-<version>-macos-arm64.zip
app/release.sh --publish   # さらに GitHub リリース v<version> を作成（本文は app/RELEASE_NOTES.md）
LL_SKIP_PYTHON=1 app/release.sh   # 同梱Pythonを作り直さない（エンジンは再インストールする）
```

必要なもの（Macごとに1回）：キーチェーンの「Developer ID Application」証明書と、`xcrun notarytool store-credentials LocalLingua` で登録した公証用の認証情報。バージョンは `engine/pyproject.toml` の `version` と `engine/src/locallingua/__init__.py`。

### リポジトリ構成

```
app/          macOSアプリ（SwiftUI）とビルド・配布スクリプト
engine/       処理エンジン（Python、CLI／serveモード）とテスト
tools/ll-ocr/ OCR用CLI（Swift、Vision framework）
docs/         仕様書・通信仕様・ベンチマーク
testdata/     受け入れ条件・ベンチマーク用のサンプル（合成音声・架空の文書）
assets/icon/  アプリアイコン
```

ドキュメント：[仕様書](docs/local-tool-spec.md) ／ [通信仕様](docs/protocol.md) ／ [ベンチマーク](docs/benchmark-stage1.md)

## 注意

- このアプリ自体は外部に送信しないが、仕上げ工程で出力をクラウドのAIに渡す場合は、案件ごとにNDAや受注プラットフォームの規約を確認すること。
- 話者分けはベストエフォートで、精度は保証しない。文字起こしの「要確認」判定もヒントであり、判定がない区間が正しいとは限らない。
- `testdata/` には実際の業務ファイルを置かないこと。

## ライセンス

[MIT License](LICENSE)

このライセンスはこのリポジトリのコードとドキュメントに適用される。配布版アプリに同梱しているソフトウェアのライセンスは [app/THIRD_PARTY_NOTICES.md](app/THIRD_PARTY_NOTICES.md) を参照（英語TTSの発音処理に使う espeak-ng は GPL-3.0）。各モデルにはそれぞれのライセンスが適用される。
