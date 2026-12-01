---
name: locallingua
description: 起動中の LocalLingua.app（Macのローカル翻訳・文字起こし・音声化アプリ）を llctl で操作して、ファイルの翻訳、文字起こし、音声化、パイプライン①〜⑤を実行し、結果を確認・仕上げる。ユーザーが LocalLingua での処理を頼んだときや、「この動画を英語字幕にして」「この音声を文字起こしして」「この文書を翻訳して」のように、手元のファイルの翻訳・文字起こし・読み上げ音声の作成を頼んだときに使う。
---

# LocalLingua を操作する

LocalLingua は、翻訳・文字起こし・音声化の下処理を Mac 上のローカルモデルだけで行うアプリ。このスキルでは、起動中のアプリを `llctl` で操作して処理を実行し、結果を報告する。仕上げ（下訳の推敲など）を頼まれたら、出力を読んで行う。

## llctl の場所

次の順に探して、最初に見つかったものを使う。

1. `/Applications/LocalLingua.app/Contents/Resources/bin/llctl`（v0.1.2 以降のアプリに同梱）
2. リポジトリの `app/llctl`

以下では `llctl` と書く。

## 0. 接続を確かめる

```sh
llctl ping
```

- `{"ok":true,"app":"0.1.2","engine_connected":true}` のように返れば接続できている。
- `control socket not found` と出た場合は、アプリが起動していないか、外部操作がオフになっている。自分で設定を変えず、ユーザーに次のどちらかを頼んで止まる。
  - 「設定 → エンジン →『外部からの操作を許可』をオンにする」
  - `open -a LocalLingua --args --control` で起動し直す
- `engine_connected` が false のときは、少し待ってからもう一度 `ping` する。続く場合は `llctl action restart_engine` を試す。

## 1. 今の状態を見る

```sh
llctl state
```

返る JSON の主な中身：

| キー | 内容 |
|---|---|
| `settings` | 画面の設定（下の表のキー）。未設定のキーは含まれない（既定値が使われる） |
| `jobs` | キューのジョブ。`id`、`file`、`status`、`done`／`total`、`stage`、`error`、`outputs`、`output_dir` |
| `models` | モデルごとの `installed` |
| `paused` | キューが一時停止中か |
| `last_error` | 画面に出ているエラー |
| `logs` | 直近30件のログ |

JSON 内のパスは `\/` のようにエスケープされている。

**処理を始める前に、今の `settings` を控えておく**（最後に元に戻すため）。

## 2. 設定する

```sh
llctl set task=translate src=ja tgt=en form=polite bilingual=true
```

数値と true／false はそのまま書けば型付きで送られる。返事の `rejected` にキーが入っていたら、キー名か型が間違っている。

### 処理の種類（`task`）

| 値 | 画面の名前 | 入力 | 使う設定 |
|---|---|---|---|
| `translate` | 翻訳 | txt / md / srt / pdf | 翻訳 |
| `transcribe` | 文字起こし | mp3 / wav / m4a / mp4 / mov | 文字起こし＋出力形式 |
| `tts` | 音声化 | txt / md | 音声化（言語は `src`） |
| `video_to_subtitles` | ① 動画→翻訳字幕 | mp4 / mov / 音声 | 文字起こし＋翻訳 |
| `audio_to_text` | ② 音声→翻訳文 | mp3 / wav / m4a | 文字起こし＋翻訳 |
| `text_to_speech` | ③ 文章→外国語音声 | txt / md | 翻訳＋音声化（言語は `tgt`） |
| `meeting` | ④ 議事録用起こし | 音声・動画 | 文字起こし。話者分けは常にオン |
| `scan_to_text` | ⑤ スキャンPDF→翻訳文 | pdf | 翻訳（OCR後、Hy-MT3 を使う） |

### 設定キー

| キー | 型 | 値 |
|---|---|---|
| `src` | 文字列 | 原文の言語コード（`ja`、`en`、`zh`、`ko` など）。文字起こしを含む処理では `auto`（自動判定）も可 |
| `tgt` | 文字列 | 訳文の言語コード |
| `form` | 文字列 | `polite`（です・ます）／`plain`（だ・である）。訳文が日本語のときだけ使われる |
| `glossary` | 文字列 | 用語集 CSV の絶対パス。`""` でなし |
| `bilingual` | 真偽 | 対訳ファイルも出すか |
| `pdfOutput` | 文字列 | PDF を訳したときの出力 `txt`／`md` |
| `whisperModel` | 文字列 | `large-v3-turbo`（速い）／`large-v3`（品質重視。モデルが必要） |
| `fmtTxt` `fmtTs` `fmtSrt` `fmtVtt` | 真偽 | 文字起こしの出力形式（`fmtTs` は時刻付き txt）。`transcribe` のときだけ使われる |
| `diarize` | 真偽 | 話者分け（pyannote のモデルが必要） |
| `numSpeakers` | 整数 | 話者数。`0` で自動判定、`2`〜`8` |
| `ttsSpeed` | 小数 | 読み上げ速度（`1.0` が標準） |
| `audioFormat` | 文字列 | `mp3`／`wav` |
| `outputDir` | 文字列 | 出力先の絶対パス。`""` なら入力ファイルと同じフォルダの `output/` |

翻訳エンジンは自動で選ばれる（日英は PLaMo 3 Translate、その他の言語とOCR由来の文は Hy-MT3）。

### 必要なモデル

`state` の `models` で、処理に必要なモデルが `installed: true` か確かめる。

| 処理 | モデルID |
|---|---|
| 文字起こし | `whisper-large-v3-turbo`（`whisperModel=large-v3` なら `whisper-large-v3`） |
| 日英の翻訳 | `plamo-3-translate-8b` |
| その他の言語の翻訳・スキャンPDF | `hy-mt3-7b` |
| 音声化 | `kokoro`（非対応の言語は macOS の音声を使うので不要） |
| 話者分け・④ | `pyannote-community-1` |

足りないモデルがあれば、**ダウンロードする前にユーザーに確認する**（数GBあり、PLaMo には商用利用の登録条件、pyannote には Hugging Face のトークンが要る）。了承を得たら：

```sh
llctl action download_model hy-mt3-7b
llctl raw '{"cmd":"action","name":"download_model","arg":"pyannote-community-1","use_cli_token":true}'  # hf auth login 済みの場合
```

進み具合は `state` の `downloads` で見る。

## 3. ファイルを渡す

```sh
llctl drop ~/Downloads/meeting.m4a
llctl drop ~/Desktop/docs        # フォルダを渡すと、中のファイルを名前順にすべて登録する
```

ファイルは、**その時点の設定で**キューに入る。複数のファイルで設定を変えたいときは、`set` と `drop` を交互に行う。

## 4. 完了を待つ

`state` の `jobs[].status` を見る。値は `queued`、`running`、`done`、`failed`、`cancelled`、`interrupted`。`running` のあいだは `done`／`total` と `stage` で進み具合が分かる。

長い処理は、短い間隔で何度も `state` を呼ばずに、待機用の仕組み（Monitor など）で次のように待つ：

```sh
until ! llctl state | grep -qE '"status":"(queued|running)"'; do sleep 20; done
```

失敗したジョブは `error` をそのままユーザーに伝える。ユーザーに頼まれたら `llctl action retry_job <id>` でやり直す。

## 5. 結果を確かめて報告する

`jobs[].outputs`（ファイル名）と `output_dir` で出力の場所が分かる。同じフォルダに、次のファイルがある。

- `<元の名前>.manifest.json`：使ったエンジン・モデル・言語と、`warnings` の集計
  - `needs_review.segments`／`by_reason`：文字起こしで要確認と判定された区間の数と理由
  - `speakers`：話者分けで見つかった人数
  - `ocr_pages`：OCR したページ数
- `work/<ジョブID>/segments.jsonl`：文字起こしの区間ごとの記録（`needs_review` と `review_reasons` 付き）
- 対訳ファイル `*_bilingual_<src>-<tgt>.md`：原文と下訳を区間IDつきで並べたもの

報告には次を含める：出力ファイルのパス、要確認の区間の数と主な理由、失敗やエラーがあればその内容。全文を貼り付けない。

## 6. 仕上げを頼まれたとき

- 下訳は**区間ID・見出し・表・リンク・コード・srt の番号とタイムコードを崩さずに**直す。
- 要確認の区間は、`segments.jsonl` の理由を見て重点的に確かめる（判定がない区間が正しいとは限らない）。
- 用語集があれば、その訳語を優先する。
- 仕上げた結果は別名（例：`talk_en_final.srt`）で保存し、アプリの出力は上書きしない。

## 7. 後片付け

- 手順1で控えた設定に `set` で戻す。
- 終わったジョブの一覧を消すのは、ユーザーが望んだときだけ（`llctl action clear_finished`）。

## してはいけないこと・確認が要ること

- **確認してから行う**：モデルのダウンロード・削除（`download_model`、`remove_model`）、`outputDir` の変更、ジョブの削除（`remove_job`）、フォルダ監視の開始・停止。
- 外部操作のオン／オフや、Hugging Face のトークンをユーザーの代わりに設定しない。トークンをコマンドに書いたり、表示したりしない。
- 処理したファイルの中身を、ユーザーが頼んでいない外部サービスに送らない（このアプリの目的は、処理をMacの中で完結させること）。
- 画面の様子を確かめたいときは `llctl snapshot main /tmp/ll.png` で画像を撮れる（画面収録の許可は不要）。
