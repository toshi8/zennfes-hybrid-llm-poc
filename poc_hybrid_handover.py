#!/usr/bin/env python3
"""ハイブリッドLLM後段連携ゲートウェイ: 匿名化JSONペイロードの抽出・監査・プロンプト生成。

エッジ側VLMが生成した観察ログから「画像ゼロ・定型PIIゼロ」の最小JSONのみを抽出し、
クラウド高性能LLMへ安全に渡すためのプロンプトバンドルを生成します。
オプションで、小型モデル(8B)と大型モデル(31B)での改善提案の質の違いをオフライン比較できます。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import ollama

from poc_screen_observer import (
    LOG_PATH,
    OLLAMA_HOST,
    build_cloud_safe_payload,
    deterministic_mask,
)

DEMO_OUTPUT_PATH = Path("reports/hybrid_handover_demo.md")
FALLBACK_SAMPLE_LOG = Path("samples/sample_experiment_log.jsonl")

PLANNER_SYSTEM_PROMPT = """\
あなたは企業の業務自動化アーキテクトです。
閉域VLMゲートウェイによって匿名化された業務観察ログ（JSON）のみを受け取り、
記録されているシステム制約（例: CSVインポート非対応、入力桁数・文字種ルール、エラーコード等）に
厳密に基づいた具体的な自動化・改善アクションを2点、簡潔な日本語で提案してください。
ログに書かれていない仕様（勝手な桁数や存在しないAPI）を推測で補わないでください。
"""


def _run_planner(model_name: str, payload_json: str) -> str:
    client = ollama.Client(host=OLLAMA_HOST, timeout=180.0)
    chat_kwargs: dict = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"以下の匿名化済み観察JSONに基づき、各ボトルネックへの具体的な改善・自動化案を提示してください:\n\n{payload_json}",
            },
        ],
        "options": {"temperature": 0.1, "num_ctx": 4096, "num_predict": 700},
        "think": False,
    }
    try:
        resp = client.chat(**chat_kwargs)
    except ollama.ResponseError as exc:
        if "think" in str(exc).lower():
            chat_kwargs.pop("think", None)
            resp = client.chat(**chat_kwargs)
        else:
            raise
    return resp.message.content.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="匿名化JSONを用いたハイブリッド後段連携ゲートウェイ")
    parser.add_argument("--log", type=Path, default=LOG_PATH, help="入力JSONLログパス")
    parser.add_argument(
        "--planner-model",
        default="gemma4:31b",
        help="後段プランナー役をオフライン検証する大型モデル名 (default: gemma4:31b)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="LLM推論を行わず、境界越えJSONペイロードと定型PII監査結果のみ出力する",
    )
    args = parser.parse_args()

    log_path = args.log
    if not log_path.exists() and log_path == LOG_PATH and FALLBACK_SAMPLE_LOG.exists():
        print(f"[INFO] {log_path} が未生成のため、同梱サンプルログ {FALLBACK_SAMPLE_LOG} を使用します。")
        log_path = FALLBACK_SAMPLE_LOG

    if not log_path.exists():
        print(f"[ERROR] ログファイルが見つかりません: {log_path}", file=sys.stderr)
        print("        先に `.venv/bin/python run_benchmark.py` を実行してください。", file=sys.stderr)
        return 1

    records = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    # 最新ログから逆順に走査し、AI自動化余地ありと判定された最新2シナリオを抽出する
    seen_states: set[str] = set()
    targets_rev: list[dict] = []
    for rec in reversed(records):
        if rec.get("ai_opportunity_flag") and rec["user_action_state"] not in seen_states:
            seen_states.add(rec["user_action_state"])
            targets_rev.append(rec)
        if len(targets_rev) >= 2:
            break
    targets = list(reversed(targets_rev))

    if not targets:
        print("[INFO] ai_opportunity_flag=true のログがありませんでした。")
        return 0

    safe_payloads = [build_cloud_safe_payload(r) for r in targets]
    compact_bytes = len(json.dumps(safe_payloads, ensure_ascii=False).encode("utf-8"))
    pretty_json = json.dumps(safe_payloads, ensure_ascii=False, indent=2)
    pretty_bytes = len(pretty_json.encode("utf-8"))
    raw_images_bytes = sum(r.get("raw_image_bytes", 0) for r in targets)

    # 境界越え直前の決定論的パターン最終検査
    _, residual_pii, residual_types = deterministic_mask(pretty_json)
    if residual_pii > 0:
        print(f"[BLOCK] 定型PIIパターンが検出されたため外部送信を遮断しました: {residual_types}", file=sys.stderr)
        return 1

    reduction_pct = (1 - compact_bytes / max(1, raw_images_bytes)) * 100
    print("=== ハイブリッド境界ゲートウェイ監査 ===")
    print(f"- 対象イベント数: {len(safe_payloads)} 件（最新ログから抽出）")
    print(
        f"- データ削減効果: 元画像合計 {raw_images_bytes / 1024:.1f} KB -> "
        f"送信JSON {compact_bytes} Bytes [整形時 {pretty_bytes} Bytes] ({reduction_pct:.2f}% 削減)"
    )
    print("- 定型PIIパターン残存検査: 0 件 (PASS)")
    print("  ※非定型の固有名詞等については、実運用時は送信前プレビュー確認を推奨")

    if args.dry_run:
        print("[OK] dry-run 完了（レポートファイルの上書きはスキップしました）")
        return 0

    print(f"\n[Planner] 匿名化JSONのみを入力として `{args.planner_model}` で改善提案を生成中...")
    proposal_text = _run_planner(args.planner_model, pretty_json)

    md_lines = [
        "# ハイブリッドLLM 境界越えペイロード ＆ 後段プランナー連携結果",
        "",
        "## 1. 境界ゲートウェイ監査サマリー",
        f"- **元画像サイズ合計（閉域内で破棄）**: {raw_images_bytes / 1024:.1f} KB",
        f"- **境界越え匿名化JSONサイズ**: {compact_bytes} Bytes（インデント整形時 {pretty_bytes} Bytes / **{reduction_pct:.2f}% 削減**）",
        "- **画像データ送信**: 0 Byte（一切送信しない）",
        "- **決定論的PIIパターン残存検査**: 0 件（PASS）",
        "",
        "## 2. クラウドLLMへ渡せる匿名化JSONペイロード実物（Context Compression適用後）",
        "```json",
        pretty_json,
        "```",
        "",
        f"## 3. 匿名化JSONのみから生成された業務改善・自動化提案（検証モデル: `{args.planner_model}`）",
        "",
        proposal_text,
        "",
    ]
    DEMO_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEMO_OUTPUT_PATH.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"[OK] デモ結果を出力しました: {DEMO_OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
