# 第1段階ベンチマーク結果（2026-12-01）

測定環境：M1 Pro / 32GB、macOS、Python 3.13、mlx 0.32.5 / mlx-lm 0.32.2 / mlx-whisper 0.4.3 / llama-cpp-python 0.3.38（Metal）。
再実行：`engine/.venv/bin/python engine/bench/bench_translate.py`（結果は `engine/bench/results/`、git管理外）。

## 文字起こし（mlx-whisper large-v3-turbo、Silero VAD）

| ファイル | 長さ | 結果 |
|---|---|---|
| 07-lecture-en.mp3 | 約40秒 | 正解テキストと語句が完全一致 |
| 06-meeting-ja.mp3 | 約1分半 | 内容の誤りなし。表記差のみ（「12パーセント」→「12%」、「ですか。」→「ですか?」、「分かりました」→「わかりました」） |

- 2ファイル合計の処理時間は約22秒（モデル読み込み込み）。60分音声での速度目標（10分以内）は長尺サンプルで別途測る。
- `needs_review` は0件（誤りがないので妥当）。
- **注意**：mlx-whisperの `avg_logprob`・`compression_ratio`・`no_speech_prob` は30秒の窓単位の値で、窓内の区間はすべて同じ値になる。区間単位の判定には**単語確率（`min_word_prob`）が主な手がかり**になる。しきい値は誤りを含む音声で調整する（合成音声のtestdataでは誤りが出ないため、実案件に近い素材が必要）。

## 翻訳

| エンジン | モデル | 01 ja→en（22区間） | 02 en→ja（25区間） | メモリ |
|---|---|---|---|---|
| PLaMo 3 Translate | 8B MLX 4bit | 42.9秒 | 53.9秒 | ピーク約7.7〜8.0GB |
| Hy-MT3 | 7B GGUF Q8_0（llama.cpp） | 39.8秒 | 34.7秒 | 計測不可（※） |

- 処理時間はモデル読み込み（8〜10秒）を含む。周辺文脈あり（前600字・後200字）の値。
- ※llama.cppは重みをmmapしMetalに載せるため、`/usr/bin/time -l` のピーク値（約1.3GB）に重みが含まれない。重みファイルは8.7GB。

### 品質所見

- **ja→en**：両エンジンとも良好。用語集（04）の未反映は両エンジンとも0件。
- **en→ja**：PLaMoが上。Hy-MT3は同一文書内で訳語が揺れる（「配送業者」と「運送業者」）、固有名詞の扱いが弱い（「Sagawa」→「サガワ」、「e-Hiden」を未翻訳。PLaMoは「e-飛伝」）。
- **短い区間（見出し・表のセル）は文脈なしだと誤訳する**：PLaMoで「Carriers」→「航空会社」、「Yamato」→「大和」、「How to export」→「輸出の方法」。周辺の原文を `context` として渡すと解消した。これを既定動作にした（`translate.context_before_chars` / `context_after_chars`）。代償として処理時間が約1.3〜1.6倍。
- Hy-MT3は推奨設定（temperature 0.7）のため出力が毎回わずかに変わる。PLaMoは貪欲法で再現性がある。

### 動作確認できたこと（仕様書9章の未確定事項）

- **PLaMo 3 Translateはmlx-lmで動く**（`trust_remote_code=True` が必要。モデル同梱の `modeling_plamo_mlx.py` と独自トークナイザを使う。追加依存：numba）。エンジン側で組み立てるPFML3プロンプトは、モデル同梱の `chat_template.jinja` の出力（BOSを除く）と完全一致することを確認した。
- **Hy-MT3はllama.cppで動く**（GGUF Q8_0、llama-cpp-python 0.3.38）。ライセンスは同梱の `LICENSE.txt` でApache-2.0を確認。
- **振り分け**：ja→enはPLaMo、ja→pt（PLaMo非対応）はHy-MT3に自動で振り分けられ、ログに記録される（受け入れ条件9）。

## 話者分け（pyannote speaker-diarization-community-1）

- testdata/06（約1分半）で処理時間は約30秒（文字起こし込み）。オフラインで動作。
- 自動判定では1人と判定、話者数2を指定するとA/Bに分かれるが、正解との一致は9区間中4区間で偶然と同程度。
- testdata/06の2話者は同じ合成音声（gTTS）のピッチ違いなので、声の特徴による話者分けの評価には使えない。**実際の2人以上の録音で再評価が必要**。
- 人数が分かっている場合は指定できるようにした（CLI `--num-speakers`、アプリの「話者数」）。

## 結論（初期値）

- 振り分けは仕様どおり（ja/enを含むPLaMo対応ペアはPLaMo、それ以外はHy-MT3）で確定。
- PLaMoは8B MLX 4bit、Hy-MT3は7B Q8_0を標準とする。
- 未実施：PLaMo 31B・2B、Hy-MT3 1.8B・30B-A3Bの比較、Whisper large-v3との比較、60分音声での速度測定、M2 Air 24GBでの確認。
