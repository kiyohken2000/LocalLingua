# UI ⇄ エンジン 通信仕様（protocol v1）

SwiftUIアプリはエンジンを子プロセスとして `locallingua serve` で起動し、標準入出力の **JSON Lines**（1行1メッセージ、UTF-8）でやり取りする。ポートは開かない。

- UI → エンジン：stdin に「コマンド」を書く
- エンジン → UI：stdout に「イベント」が流れる。stderr は診断用（UIはログとして表示してよい）
- エンジンはジョブごとに子プロセス（`locallingua run-job <ID>`）を起動する。モデルのメモリはジョブ終了時に確実に解放され、ジョブが異常終了してもエンジン本体とUIは落ちない
- stdin が閉じられる（UI終了）と、実行中のジョブは次の区切り（チャンク／段落／文）で止まり、`interrupted` になる。次回起動時に続きから再開する

## コマンド（UI → エンジン）

すべてのコマンドは `cmd` を持つ。`id`（任意の数値または文字列）を付けると、対応する応答イベントに `request_id` として返る。

| cmd | 引数 | 応答イベント |
|---|---|---|
| `get_capabilities` | — | `capabilities` |
| `enqueue` | `kind`（`translate` / `transcribe` / `tts` / `pipeline`）、`files`（絶対パスの配列）、`params`（下記）、`output_dir`（省略時は設定値または入力と同じフォルダの `output/`） | `enqueued`（`job_ids`） |
| `get_status` | — | `status` |
| `cancel` | `job_id`、`force`（真なら実行中プロセスに割り込み） | `job_cancelled` |
| `retry` | `job_id` | `job_requeued` |
| `remove` | `job_id`（実行中は不可） | `job_removed` |
| `clear_finished` | — | `cleared`（`count`） |
| `pause` | — | `paused`（実行中ジョブは次の区切りで止まり `paused` になる） |
| `resume` | — | `resumed`（`paused` のジョブは `queued` に戻る） |
| `get_config` | — | `config` |
| `set_config` | `config`（変更したい項目だけの入れ子オブジェクト。`config.toml` に保存） | `config` |
| `start_watch` | `inbox`、`outbox`（省略時は設定値） | `watch_started` または `error` |
| `stop_watch` | — | `watch_stopped` |
| `shutdown` | — | `shutdown` |

### `params`

| kind | 主な項目 |
|---|---|
| `translate` | `src`、`tgt`（BCP 47）、`engine`（`auto`/`plamo`/`hymt`）、`form`（`plain`/`polite`）、`glossary`（CSVの絶対パス）、`context`、`bilingual`（真偽）、`pdf_output`（`txt`/`md`） |
| `transcribe` | `language`（`auto` または言語コード）、`model`（`large-v3-turbo`/`large-v3`）、`formats`（`txt`/`ts`/`srt`/`vtt` の配列）、`word_timestamps`、`diarize`、`num_speakers` |
| `tts` | `lang`、`voice`、`speed`、`audio_format`（`mp3`/`wav`）、`tts_engine`（`auto`/`kokoro`/`say`） |
| `pipeline` | `preset`（下表）＋ 上記の該当項目（`src` は `auto` 可） |

| preset | 番号 | 内容 |
|---|---|---|
| `video_to_subtitles` | 1 | 文字起こし（srt）→ 翻訳 → 翻訳済みsrt |
| `audio_to_text` | 2 | 文字起こし（txt）→ 翻訳 → 翻訳済みtxt |
| `text_to_speech` | 3 | 翻訳 → TTS（訳先言語がTTS非対応なら開始前に失敗） |
| `meeting` | 4 | 文字起こし（タイムスタンプ付き＋話者分け） |
| `scan_to_text` | 5 | PDF抽出（OCR）→ 翻訳 → txt/md |

## イベント（エンジン → UI）

すべてのイベントは `event` と `ts`（UNIX時刻）を持つ。

| event | 主な項目 | 説明 |
|---|---|---|
| `ready` | `version`、`protocol`、`pid` | 起動完了 |
| `job_queued` | `job_id`、`kind`、`file` | キューに追加された |
| `job_started` | `job_id`、`kind`、`file`、`preset` | 実行開始 |
| `progress` | `job_id`、`stage`、`done`、`total` | 工程の進捗。`stage` は `load_audio` / `vad` / `transcribe` / `diarize` / `extract` / `translate` / `tts` |
| `log` | `level`（`info`/`warning`/`error`）、`message`、`job_id` ほか | ログ。原文・訳文の本文は含まない |
| `job_done` | `job_id`、`outputs`（ファイル名）、`output_dir` | 成功 |
| `job_failed` | `job_id`、`reason` | 失敗（理由つき） |
| `job_stopped` | `job_id`、`reason`（`cancelled`/`paused`/`interrupted`） | 区切りで停止 |
| `watch_ingested` | `file`、`job_id`、`kind` | フォルダ監視でファイルを取り込んだ |
| `status` | `jobs`（`id`/`kind`/`file`/`status`/`error`/`preset`/`output_dir`/…）、`paused`、`running`、`watching` | `get_status` の応答 |
| `capabilities` | `version`、`models`（各モデルの有無）、`translation_languages`、`tts_languages`、`presets`、`models_dir` | `get_capabilities` の応答 |
| `config` | `config` | 現在の設定（既定値とマージ済み） |
| `error` | `message`、`cmd` | コマンドの誤り |

ジョブの状態：`queued` → `running` → `done` / `failed` / `cancelled`。`running` から `paused`（一時停止）・`interrupted`（終了・異常終了。次回起動時に再開）にもなる。

## 例

```
→ {"id":1,"cmd":"enqueue","kind":"pipeline","files":["/Users/me/in/talk.mp4"],"params":{"preset":"video_to_subtitles","src":"auto","tgt":"en"}}
← {"event":"job_queued","job_id":"20261201-153012-ab12","kind":"pipeline","file":"talk.mp4","ts":...}
← {"event":"enqueued","job_ids":["20261201-153012-ab12"],"request_id":1,"ts":...}
← {"event":"job_started","job_id":"20261201-153012-ab12","kind":"pipeline","file":"talk.mp4","preset":"video_to_subtitles","ts":...}
← {"event":"progress","job_id":"20261201-153012-ab12","stage":"transcribe","done":3,"total":12,"ts":...}
← {"event":"job_done","job_id":"20261201-153012-ab12","outputs":["talk_en.srt","talk_bilingual_ja-en.md","talk.manifest.json"],"output_dir":"/Users/me/in/output","ts":...}
```
