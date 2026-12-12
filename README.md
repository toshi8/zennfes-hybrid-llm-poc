# Zennfes Autumn 2026: Closed-Network VLM Gateway & Hybrid LLM PoC

業務画面の「AI化・自動化余地の発見」において、生スクリーンショットや個人情報（PII）を外部へ一切出さずに構造化・匿名圧縮し、後段の高性能LLMへ安全に繋ぐハイブリッドゲートウェイの検証用 PoC リポジトリです。

- **解説記事（Zennfes Autumn 2026）**: [画面は外に出さない：閉域VLMで業務画面を99%匿名圧縮しクラウドLLMへ繋ぐハイブリッド設計とメモリの壁](https://zenn.dev/toshi888/articles/07e74c7ce71d1e)

## 主な検証機能

1. **オプトイン画面観察 ＋ フレーム差分スキップ**（`screencapture -x`、輝度差 `3.0` 未満は推論スキップ）
2. **Pydantic Structured Outputs ＋ Context Compression**（`qwen3-vl:8b` で PII を `[MASKED]` に伏せつつ、業務上の入力規則・エラーコード等の非機密コンテキストを保持）
3. **二段マスキング**（Stage 1: VLM 文脈マスク ＋ Stage 2: 正規表現によるメール・電話・郵便番号・口座番号・クレカ番号の決定論的遮断）
4. **解像度×トークン数検証 ＆ 大型モデル切替時のメモリ/VRAMオフロード計測**
5. **ハイブリッド後段連携ゲートウェイ**（元画像から約 99.4% 削減した画像ゼロ・定型PII残存ゼロの JSON 抽出と改善案生成）

## ディレクトリ構成

```text
zennfes-hybrid-llm-poc/
├── setup_check.py            # 閉域設定・接続形態(ローカル/SSHトンネル)・モデル確認
├── poc_screen_observer.py    # オプトイン画面観察・構造化抽出・二段マスキング
├── generate_dummy_screens.py # 再現テスト用ダミー業務画面PNG（4シナリオ）生成
├── run_benchmark.py          # 一括ベンチマーク（解像度比較・Stage2検証・モデル切替検証）
├── poc_hybrid_handover.py    # 匿名化JSON抽出・定型PII監査・後段プランナー連携
├── requirements.txt          # 依存Pythonパッケージ
├── LICENSE                   # MIT License
├── samples/                  # ダミー業務画面PNG（4枚）＆ 同梱サンプルログ
└── reports/                  # ベンチマーク実測結果・ハイブリッド連携レポート
```

## 動作要件

- **Python**: Python 3.10 以上推奨（Python 3.9 でも動作確認済み）
- **Ollama**: `v0.30+`（`qwen3-vl:8b` 対応バージョン）
- **OS**:
  - 実画面キャプチャ（`screencapture -x`）および `vm_stat` 圧縮メモリ計測は **macOS** 専用です。
  - Linux / Windows 環境でも、同梱済みの `samples/*.png` を用いた画像解析（`--image`）やベンチマーク（`run_benchmark.py`）、ゲートウェイ監査（`poc_hybrid_handover.py --dry-run`）はそのまま実行できます。

## セットアップ手順

### 1. Ollama サーバー側の閉域設定とモデル取得

`OLLAMA_NO_CLOUD=1` はクライアント側ではなく **Ollama サーバープロセス側** で有効化してください（SSH ポートフォワード経由で閉域サーバーへ繋ぐ場合は、接続先サーバー側で設定します）。

```bash
# CLI起動時の例
OLLAMA_NO_CLOUD=1 ollama serve

# 画面状態解析用VLMの取得
ollama pull qwen3-vl:8b
```

※ `--test-memory-wall` や大型プランナー比較も実行する場合は、サーバー側に 30B クラスの比較モデル（例: `gemma4:31b`, `qwen2.5-coder:32b`, `qwen3:32b` 等）が必要です。

### 2. Python 仮想環境と依存パッケージの導入

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## 実行コマンド

### 1. 環境・閉域・接続チェック

```bash
.venv/bin/python setup_check.py
```

### 2. ダミー業務画面の再生成（macOS / 日本語フォント環境のみ・任意）

`samples/*.png` はリポジトリに同梱済みのため、通常はそのまま手順 3 へ進めます。

```bash
.venv/bin/python generate_dummy_screens.py
```

### 3. 一括ベンチマーク実行

```bash
# 基本ベンチマーク（4シナリオ）
.venv/bin/python run_benchmark.py

# フル検証（解像度4段階比較 + Stage2安全網検証 + 大型モデル切替計測）
.venv/bin/python run_benchmark.py --compare-resolutions 1280 960 768 512 --verify-stage2 --test-memory-wall
```

結果は `reports/benchmark_result.md`、実行ログは `logs/experiment_log.jsonl` に出力されます。

### 4. ハイブリッド境界ゲートウェイ監査 ＆ 改善提案生成

```bash
# モデル推論なしで匿名化JSON抽出・データ削減率・定型PII検査のみ試す場合（同梱サンプルログでも動作）
.venv/bin/python poc_hybrid_handover.py --dry-run

# 後段プランナーモデルを指定して改善提案まで生成する場合
.venv/bin/python poc_hybrid_handover.py --planner-model gemma4:31b
```

結果は `reports/hybrid_handover_demo.md` に出力されます。

### 5. 実画面でのオプトイン観察（macOS のみ・要「画面収録」権限）

```bash
.venv/bin/python poc_screen_observer.py
```

## License

MIT License（詳細は [LICENSE](LICENSE) を参照してください）。
