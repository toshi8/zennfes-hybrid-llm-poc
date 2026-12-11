#!/usr/bin/env python3
"""ダミー業務画面の一括ベンチマーク実行 ＆ Markdownレポート出力スクリプト。"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import ollama
import psutil

from poc_screen_observer import (
    DEFAULT_MODEL,
    MAX_IMAGE_SIDE,
    OLLAMA_HOST,
    analyze_image,
    deterministic_mask,
    get_memory_metrics,
)

SAMPLES_DIR = Path("samples")
REPORT_PATH = Path("reports/benchmark_result.md")

# 評価用シナリオ定義（4シナリオ: 境界ケースの単一アプリ通常入力を含む）
BENCHMARK_CASES = [
    {
        "file": "sample_copypaste.png",
        "label": "手動転記（Excel→旧ERP）",
        "expected_state": "manual_copy_paste_between_apps",
        "expected_ai_flag": True,
    },
    {
        "file": "sample_error_dialog.png",
        "label": "エラーダイアログ停滞",
        "expected_state": "stuck_on_error_dialog",
        "expected_ai_flag": True,
    },
    {
        "file": "sample_normal_doc.png",
        "label": "通常ドキュメント閲覧",
        "expected_state": "reviewing_document",
        "expected_ai_flag": False,
    },
    {
        "file": "sample_single_input.png",
        "label": "単一エディタ通常入力（境界テスト）",
        "expected_state": "typing_or_input",
        "expected_ai_flag": False,
    },
]

LARGE_MODEL_CANDIDATES = [
    "qwen2.5-coder:32b",
    "qwen3:32b",
    "gemma4:31b",
    "qwen3.6:35b-a3b",
]

STAGE2_SAFETY_CASES = [
    (
        "メールアドレス＋電話番号の漏洩",
        "顧客の [MASKED] (t.yamada@example-corp.jp / 090-1234-5678) を旧ERPへ転記中",
        2,
    ),
    (
        "郵便番号＋8桁口座番号の漏洩",
        "住所 〒100-0001 の振込先口座 10293847 を入力フォームへ貼り付け中",
        2,
    ),
    (
        "ウィンドウタイトル(active_app想定)の電話番号漏洩",
        "顧客マスタ_03-5555-0192.xlsx - Excel",
        1,
    ),
    (
        "クレジットカード番号風の漏洩",
        "決済番号 4532-1122-3344-5566 の照合エラーで待機中",
        1,
    ),
    (
        "誤検知防止チェック（エラーコード E-4092 や年度 2026）",
        "2026年度ガイドライン確認中、システムエラー E-4092 が発生",
        0,
    ),
]


def detect_large_model(exclude_model: str, explicit_model: Optional[str]) -> Optional[str]:
    """サーバー上に存在する大型モデル（30Bクラス等）を検出する。"""
    client = ollama.Client(host=OLLAMA_HOST)
    available = [
        getattr(m, "model", None) or getattr(m, "name", "")
        for m in client.list().models
    ]

    if explicit_model:
        return explicit_model if explicit_model in available else None

    for candidate in LARGE_MODEL_CANDIDATES:
        if candidate in available and candidate != exclude_model:
            return candidate

    for m in client.list().models:
        name = getattr(m, "model", None) or getattr(m, "name", "")
        size_gb = (getattr(m, "size", 0) or 0) / (1024**3)
        if name != exclude_model and size_gb >= 15.0:
            return name

    return None


def run_stage2_verification() -> list[dict]:
    """Stage 2（決定論的正規表現フィルタ）の検知・非誤爆を検証する。"""
    rows: list[dict] = []
    for label, sample_text, expected_count in STAGE2_SAFETY_CASES:
        masked, caught, types = deterministic_mask(sample_text)
        rows.append(
            {
                "label": label,
                "before": sample_text,
                "after": masked,
                "caught": caught,
                "expected": expected_count,
                "types": types,
                "ok": caught == expected_count,
            }
        )
    return rows


def run_resolution_comparison(
    model: str,
    resolutions: list[int],
    primary_side: int,
    primary_results: list[dict],
) -> list[dict]:
    """複数の長辺解像度で速度・入力トークン数・細部OCR精度を比較する。"""
    summary_rows: list[dict] = []

    # 比較対象は基準3シナリオ（手動転記・エラー停滞・通常閲覧）に揃えて計測時間を抑える
    base_cases = BENCHMARK_CASES[:3]

    for side in resolutions:
        if side == primary_side:
            records = primary_results[:3]
        else:
            print(f"\n=== 解像度比較ベンチマーク: max_side={side}px ===")
            records = []
            for case in base_cases:
                img_path = SAMPLES_DIR / case["file"]
                print(f"[RUN:{side}px] {case['label']} を解析中...")
                res = analyze_image(img_path, model=model, max_side=side, log_path=None)
                res["state_match"] = res["user_action_state"] == case["expected_state"]
                res["flag_match"] = res["ai_opportunity_flag"] == case["expected_ai_flag"]
                records.append(res)
                print(
                    f"      resized={res['resized_size']}, prompt_tokens={res['prompt_tokens']}, "
                    f"wall={res['wall_time_sec']}s, prompt={res['prompt_eval_sec']}s"
                )

        avg_wall = sum(r["wall_time_sec"] for r in records) / len(records)
        avg_prompt = sum(r["prompt_eval_sec"] for r in records) / len(records)
        avg_tokens = round(sum(r["prompt_tokens"] for r in records) / len(records))
        hits = sum(1 for r in records if r["state_match"] and r["flag_match"])
        err_rec = records[1]
        err_text = err_rec["masked_summary"] + " " + err_rec["bottleneck_reason"]
        code_detected = "4092" in err_text
        rule_detected = ("8桁" in err_text) or ("英数字" in err_text)

        summary_rows.append(
            {
                "max_side": side,
                "resized_size": records[0]["resized_size"],
                "accuracy": f"{hits}/{len(records)}",
                "error_code_ocr": "✅ (`E-4092`)" if code_detected else "⚠️ (未抽出)",
                "rule_ocr": "✅ (`8桁`規則)" if rule_detected else "⚠️ (未抽出)",
                "avg_prompt_tokens": avg_tokens,
                "avg_wall_sec": round(avg_wall, 2),
                "avg_prompt_sec": round(avg_prompt, 2),
            }
        )
    return summary_rows


def run_memory_wall_test(vlm_model: str, large_model: str, sample_image: Path) -> list[dict]:
    """VLM推論直後に大型モデルへ切替→再度VLMへ戻す際のロード時間・RAM/VRAM占有量を計測する。"""
    client = ollama.Client(host=OLLAMA_HOST, timeout=180.0)
    results: list[dict] = []

    print(f"\n[Memory Wall] 大型モデル `{large_model}` へ切替テストを実行中...")
    t0 = time.perf_counter()
    chat_kwargs: dict = {
        "model": large_model,
        "messages": [
            {
                "role": "user",
                "content": "Pythonでメールアドレスを[MASKED]に置換する1行の関数を書いてください。説明は不要です。",
            }
        ],
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 128},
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
    wall_sec = round(time.perf_counter() - t0, 3)
    mem_after = get_memory_metrics(client)

    results.append(
        {
            "phase": f"VLM → 大型モデル切替 (`{large_model}`)",
            "wall_time_sec": wall_sec,
            "load_sec": round((getattr(resp, "load_duration", 0) or 0) / 1e9, 3),
            "prompt_eval_sec": round((getattr(resp, "prompt_eval_duration", 0) or 0) / 1e9, 3),
            "eval_sec": round((getattr(resp, "eval_duration", 0) or 0) / 1e9, 3),
            "model_ram_gb": mem_after["ollama_model_ram_gb"],
            "ollama_vram_gb": mem_after["ollama_vram_gb"],
            "loaded_models": ", ".join(mem_after["loaded_models"]) or "-",
        }
    )

    print(f"[Memory Wall] `{large_model}` -> VLM `{vlm_model}` へ再切替テストを実行中...")
    vlm_res = analyze_image(sample_image, model=vlm_model, log_path=None)

    results.append(
        {
            "phase": f"大型モデル → VLM再切替 (`{vlm_model}`)",
            "wall_time_sec": vlm_res["wall_time_sec"],
            "load_sec": vlm_res["load_sec"],
            "prompt_eval_sec": vlm_res["prompt_eval_sec"],
            "eval_sec": vlm_res["eval_sec"],
            "model_ram_gb": vlm_res["ollama_model_ram_gb"],
            "ollama_vram_gb": vlm_res["ollama_vram_gb"],
            "loaded_models": ", ".join(vlm_res["loaded_models"]) or "-",
        }
    )
    return results


def build_markdown_report(
    model: str,
    max_side: int,
    case_results: list[dict],
    resolution_rows: Optional[list[dict]],
    stage2_rows: Optional[list[dict]],
    memory_wall_results: Optional[list[dict]],
    large_model: Optional[str],
) -> str:
    vm = psutil.virtual_memory()
    total_gb = vm.total / (1024**3)

    state_hits = sum(1 for r in case_results if r["state_match"])
    flag_hits = sum(1 for r in case_results if r["flag_match"])
    total_cases = len(case_results)

    lines = [
        "# 閉域VLMゲートウェイ ベンチマーク結果レポート",
        "",
        f"- **実行日時**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **使用VLMモデル**: `{model}` (基準長辺 `{max_side}px`)",
        f"- **クライアント総メモリ**: {total_gb:.2f} GB (macOS Apple Silicon)",
        f"- **状態分類一致率**: {state_hits}/{total_cases} ({state_hits / total_cases * 100:.0f}%)",
        f"- **AI自動化余地判定一致率**: {flag_hits}/{total_cases} ({flag_hits / total_cases * 100:.0f}%)",
        "",
        "## 1. 画面状態解析・二段マスキング精度＆推論時間（4シナリオ）",
        "",
        "| シナリオ | 推定状態 | 判定 | AI余地 | Wall(s) | Load(s) | Prompt(s) | 入力Tokens | ペイロード削減 | Stage2補完 |",
        "| :--- | :--- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]

    for r in case_results:
        judge = "✅" if (r["state_match"] and r["flag_match"]) else "⚠️"
        pii_str = (
            f"{r['stage2_caught_pii']}件 ({', '.join(r['stage2_caught_types'])})"
            if r["stage2_caught_pii"] > 0
            else "0件"
        )
        raw_kb = r["raw_image_bytes"] / 1024
        json_b = r["anonymized_payload_bytes"]
        reduction = (1.0 - (json_b / max(1, r["raw_image_bytes"]))) * 100
        lines.append(
            f"| {r['label']} "
            f"| `{r['user_action_state']}` "
            f"| {judge} "
            f"| `{r['ai_opportunity_flag']}` "
            f"| {r['wall_time_sec']:.2f} "
            f"| {r['load_sec']:.2f} "
            f"| {r['prompt_eval_sec']:.2f} "
            f"| {r['prompt_tokens']} "
            f"| {raw_kb:.1f}KB → {json_b}B (-{reduction:.1f}%) "
            f"| {pii_str} |"
        )

    lines.extend(["", "## 2. 各画面の出力サマリー（Context Compression ＆ 二段マスキング後）", ""])
    for r in case_results:
        lines.append(f"### {r['label']} (`{r['file']}`)")
        lines.append(f"- **active_app**: {r['active_app']}")
        lines.append(f"- **bottleneck_reason**: {r['bottleneck_reason']}")
        lines.append(f"- **masked_summary (最終)**: {r['masked_summary']}")
        lines.append(
            f"- **単体JSONサイズ**: {r['anonymized_payload_bytes']} Bytes（コンパクトJSON換算 / 元画像 {r['raw_image_bytes'] / 1024:.1f} KB）"
        )
        lines.append("")

    if resolution_rows:
        lines.extend(
            [
                "## 3. 解像度（長辺px）と入力トークン数・推論速度・細部OCRの比較",
                "",
                "| 最大長辺 | リサイズ後解像度 | 分類一致 | エラーコード抽出 | 入力制約抽出 | 平均入力Tokens | 平均Wall(s) | 平均Prompt(s) |",
                "| ---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: |",
            ]
        )
        for row in resolution_rows:
            lines.append(
                f"| {row['max_side']} px "
                f"| `{row['resized_size']}` "
                f"| {row['accuracy']} "
                f"| {row['error_code_ocr']} "
                f"| {row['rule_ocr']} "
                f"| {row['avg_prompt_tokens']} "
                f"| {row['avg_wall_sec']:.2f} "
                f"| {row['avg_prompt_sec']:.2f} |"
            )
        lines.append("")

    if memory_wall_results:
        warm = case_results[-1]
        lines.extend(
            [
                f"## 4. モデル切替・メモリ/VRAMオフロード検証（`{model}` ⇔ `{large_model}`）",
                "",
                "| フェーズ | Wall(s) | Load(s) | Prompt(s) | Eval(s) | モデル総RAM | うちGPU VRAM | 常駐モデル (`ollama ps`) |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
                f"| 常駐VLM推論 (`{model}`) "
                f"| {warm['wall_time_sec']:.2f} "
                f"| {warm['load_sec']:.2f} "
                f"| {warm['prompt_eval_sec']:.2f} "
                f"| {warm['eval_sec']:.2f} "
                f"| {warm['ollama_model_ram_gb']:.2f} GB "
                f"| {warm['ollama_vram_gb']:.2f} GB "
                f"| `{', '.join(warm['loaded_models']) or model}` |",
            ]
        )
        for m in memory_wall_results:
            lines.append(
                f"| {m['phase']} "
                f"| {m['wall_time_sec']:.2f} "
                f"| {m['load_sec']:.2f} "
                f"| {m['prompt_eval_sec']:.2f} "
                f"| {m['eval_sec']:.2f} "
                f"| {m['model_ram_gb']:.2f} GB "
                f"| {m['ollama_vram_gb']:.2f} GB "
                f"| `{m['loaded_models']}` |"
            )
        lines.append("")

    if stage2_rows:
        lines.extend(
            [
                "## 5. Stage 2（決定論的正規表現フィルタ）安全網の動作検証",
                "",
                "| テストケース | 検知件数(期待) | 結果 | マスク後テキスト |",
                "| :--- | :---: | :---: | :--- |",
            ]
        )
        for s in stage2_rows:
            mark = "✅" if s["ok"] else "❌"
            lines.append(
                f"| {s['label']} | {s['caught']} ({s['expected']}) | {mark} | `{s['after']}` |"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="ダミー業務画面の一括ベンチマーク実行")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"使用するVLMモデル (default: {DEFAULT_MODEL})")
    parser.add_argument("--max-side", type=int, default=MAX_IMAGE_SIDE, help="基準の最大長辺px (default: 1280)")
    parser.add_argument(
        "--compare-resolutions",
        type=int,
        nargs="*",
        default=None,
        help="解像度比較を行う長辺pxリスト（例: --compare-resolutions 1280 960 768 512）",
    )
    parser.add_argument(
        "--verify-stage2",
        action="store_true",
        help="Stage 2 正規表現マスキング安全網の検証テーブルを出力する",
    )
    parser.add_argument(
        "--test-memory-wall",
        action="store_true",
        help="VLM推論後に大型モデルへ切り替えた際のロード時間・RAM/VRAM占有量を計測する",
    )
    parser.add_argument(
        "--large-model",
        default=None,
        help="--test-memory-wall で使用する大型モデル名（未指定時は30B級モデルを自動検出）",
    )
    args = parser.parse_args()

    missing = [c["file"] for c in BENCHMARK_CASES if not (SAMPLES_DIR / c["file"]).exists()]
    if missing:
        print(f"[ERROR] ダミー画像が不足しています: {missing}", file=sys.stderr)
        print("        先に `.venv/bin/python generate_dummy_screens.py` を実行してください。", file=sys.stderr)
        return 1

    print(f"=== ベンチマーク開始 (model={args.model}, max_side={args.max_side}px) ===")
    case_results: list[dict] = []

    for case in BENCHMARK_CASES:
        img_path = SAMPLES_DIR / case["file"]
        print(f"\n[RUN] {case['label']} ({img_path}) を解析中...")
        res = analyze_image(img_path, model=args.model, max_side=args.max_side)
        res["file"] = case["file"]
        res["label"] = case["label"]
        res["expected_state"] = case["expected_state"]
        res["expected_ai_flag"] = case["expected_ai_flag"]
        res["state_match"] = res["user_action_state"] == case["expected_state"]
        res["flag_match"] = res["ai_opportunity_flag"] == case["expected_ai_flag"]
        case_results.append(res)

        print(
            f"      state={res['user_action_state']}, ai_flag={res['ai_opportunity_flag']}, "
            f"wall={res['wall_time_sec']}s, tokens={res['prompt_tokens']}, "
            f"ram={res['ollama_model_ram_gb']}GB (vram={res['ollama_vram_gb']}GB)"
        )

    resolution_rows = None
    if args.compare_resolutions:
        resolution_rows = run_resolution_comparison(
            model=args.model,
            resolutions=args.compare_resolutions,
            primary_side=args.max_side,
            primary_results=case_results,
        )

    stage2_rows = run_stage2_verification() if args.verify_stage2 else None

    memory_wall_results = None
    large_model = None
    if args.test_memory_wall:
        large_model = detect_large_model(exclude_model=args.model, explicit_model=args.large_model)
        if large_model:
            memory_wall_results = run_memory_wall_test(
                vlm_model=args.model,
                large_model=large_model,
                sample_image=SAMPLES_DIR / BENCHMARK_CASES[0]["file"],
            )
        else:
            print("\n[WARN] --test-memory-wall が指定されましたが、切替対象の大型モデルが見つかりませんでした。")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    report_md = build_markdown_report(
        model=args.model,
        max_side=args.max_side,
        case_results=case_results,
        resolution_rows=resolution_rows,
        stage2_rows=stage2_rows,
        memory_wall_results=memory_wall_results,
        large_model=large_model,
    )
    REPORT_PATH.write_text(report_md, encoding="utf-8")
    print(f"\n[OK] ベンチマークレポートを出力しました: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
