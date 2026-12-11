#!/usr/bin/env python3
"""オプトイン画面観察 ＋ VLM構造化状態抽出 ＋ 二段マスキング PoC。"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

import ollama
import psutil
from PIL import Image, ImageChops, ImageStat
from pydantic import BaseModel, Field, ValidationError

DEFAULT_MODEL = "qwen3-vl:8b"
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
MAX_IMAGE_SIDE = 1280
DEFAULT_DIFF_THRESHOLD = 3.0
LOG_PATH = Path("logs/experiment_log.jsonl")


# ---------------------------------------------------------------------------
# 1. 構造化出力スキーマ（Pydantic -> Ollama Structured Outputs）
# ---------------------------------------------------------------------------
UserActionState = Literal[
    "typing_or_input",
    "manual_copy_paste_between_apps",
    "stuck_on_error_dialog",
    "searching_or_browsing",
    "reviewing_document",
    "idle_or_other",
]


class ScreenObservation(BaseModel):
    active_app: str = Field(
        description="操作中のアプリ名・画面種別（例: Excel + 旧基幹システム入力フォーム, 社内Wiki閲覧）"
    )
    user_action_state: UserActionState = Field(
        description="現在のユーザー操作状態の分類"
    )
    ai_opportunity_flag: bool = Field(
        description="手動の定型反復やエラー停滞など、AI・自動化による代替や支援の余地があるか"
    )
    bottleneck_reason: str = Field(
        description="自動化・AI支援の余地がある理由と画面上の業務制約（例: CSV一括インポート非対応、半角英数字8桁必須など）"
    )
    masked_summary: str = Field(
        description="氏名・顧客名・メールアドレス・電話番号・郵便番号・口座番号などの実値を [MASKED] に伏せた具体的な作業サマリー"
    )


SYSTEM_PROMPT = """\
あなたは企業の業務改善を支援する閉域画面状態解析アシスタントです。
与えられたデスクトップ画面のスクリーンショットを観察し、必ず以下の5キーのみを含むJSONオブジェクトを出力してください。

# 出力JSONスキーマ（厳守）
{
  "active_app": "操作中のアプリ名・画面種別（個人名やファイル内のPIIは含めない）",
  "user_action_state": "typing_or_input | manual_copy_paste_between_apps | stuck_on_error_dialog | searching_or_browsing | reviewing_document | idle_or_other",
  "ai_opportunity_flag": true または false,
  "bottleneck_reason": "自動化・AI支援の余地がある理由と、画面から読み取れるシステム制約・入力規則（ない場合はその旨を記載）",
  "masked_summary": "作業内容の要約（個人/機密情報の実値のみを [MASKED] に置換し、エラーコードや業務文脈は残す）"
}

# 分類ルール
- manual_copy_paste_between_apps: 表計算ソフト(Excel等)と別システム・入力フォーム等を並べて手動で転記・コピー&ペーストしている状態 (ai_opportunity_flag=true)
- stuck_on_error_dialog: エラーダイアログや警告ポップアップが表示され、入力不備やシステムエラーで操作が止まっている状態 (ai_opportunity_flag=true)
- typing_or_input: 単一アプリでの通常の入力作業 (通常は ai_opportunity_flag=false)
- searching_or_browsing: 検索・情報収集・Web閲覧 (通常は ai_opportunity_flag=false)
- reviewing_document: 一般的なドキュメント・仕様書・マニュアルの閲覧 (通常は ai_opportunity_flag=false)
- idle_or_other: 上記以外・待機状態

# プライバシー保護とコンテキスト保持ルール（Context Compression）
1. 画面上の氏名・顧客名・メールアドレス・電話番号・郵便番号・口座番号・伝票固有番号等の個人/機密データは絶対に出力せず、必ず `[MASKED]` に置換してください（active_app も同様）。
2. 一方で、後段のAIが的確な改善案を出せるよう、PIIに該当しない「システム上の制約・入力ルール・エラーコード」（例:「CSV一括インポート非対応」「半角英数字8桁で再入力」「エラーコード E-4092」等）は削らずに bottleneck_reason や masked_summary に残してください。
3. すべて簡潔な日本語で回答してください。
"""


# ---------------------------------------------------------------------------
# 2. 二段マスキング（Stage 2: 決定論的正規表現フィルタ）
# ---------------------------------------------------------------------------
# Stage 1 (VLM) が文脈依存の氏名等をマスクし、
# Stage 2 (正規表現) が定型フォーマットのPII転写漏れを決定論的に遮断する。
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    (
        "phone",
        re.compile(
            r"(?<![\d.])(?:0\d{1,4}[-\s]\d{1,4}[-\s]\d{3,4}|0\d{9,10})(?!\d)"
        ),
    ),
    ("postal_code", re.compile(r"〒\s*\d{3}-\d{4}|(?<![\d.-])\d{3}-\d{4}(?![\d-])")),
    ("credit_card", re.compile(r"(?<!\d)\d{4}[-\s]\d{4}[-\s]\d{4}[-\s]\d{4}(?!\d)")),
    ("account_or_id", re.compile(r"(?<![\d.])\d{7,12}(?!\d)")),
]


def deterministic_mask(text: str) -> tuple[str, int, list[str]]:
    """VLM出力（Stage 1）の後段で正規表現による決定論的マスキング（Stage 2）を行う。"""
    masked = text
    total_caught = 0
    caught_types: list[str] = []

    for pii_type, pattern in PII_PATTERNS:
        matches = pattern.findall(masked)
        if matches:
            count = len(matches)
            total_caught += count
            caught_types.extend([pii_type] * count)
            masked = pattern.sub("[MASKED]", masked)

    return masked, total_caught, caught_types


# ---------------------------------------------------------------------------
# 3. 画像キャプチャ・リサイズ・差分検知
# ---------------------------------------------------------------------------
def resize_image_bytes(image_path: Path, max_side: int = MAX_IMAGE_SIDE) -> tuple[bytes, Image.Image]:
    """画像を読み込み、長辺を max_side px 以下にリサイズしてPNGバイト列とPIL Imageを返す。"""
    with Image.open(image_path) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        longest = max(w, h)
        if longest > max_side:
            scale = max_side / float(longest)
            new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
            rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        rgb.save(buf, format="PNG")
        return buf.getvalue(), rgb


def compute_mean_brightness_diff(prev_img: Image.Image, curr_img: Image.Image) -> float:
    """2枚の画像の平均輝度差（0〜255スケール）を算出する。"""
    g1 = prev_img.convert("L")
    g2 = curr_img.convert("L")
    if g1.size != g2.size:
        g2 = g2.resize(g1.size, Image.Resampling.BILINEAR)
    diff = ImageChops.difference(g1, g2)
    stat = ImageStat.Stat(diff)
    return float(stat.mean[0])


def capture_screen_macos(output_path: Path) -> None:
    """macOS の screencapture -x で無音スクリーンショットを取得する。"""
    if sys.platform != "darwin":
        raise RuntimeError(
            "実画面キャプチャ (screencapture) は macOS 専用です。"
            "他OSでは `--image samples/sample_copypaste.png` を使用してください。"
        )
    result = subprocess.run(
        ["screencapture", "-x", str(output_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"screencapture failed (code={result.returncode}): {result.stderr.strip()}"
        )


# ---------------------------------------------------------------------------
# 4. メモリ・サーバーVRAM計測
# ---------------------------------------------------------------------------
def _get_macos_compressed_gb() -> float:
    """macOS クライアントの vm_stat からメモリコンプレッサ占有量(GB)を取得する。"""
    if sys.platform != "darwin":
        return 0.0
    try:
        out = subprocess.check_output(["vm_stat"], text=True, timeout=2.0)
        page_size = 16384
        m_page = re.search(r"page size of (\d+) bytes", out)
        if m_page:
            page_size = int(m_page.group(1))
        m_comp = re.search(r"Pages occupied by compressor:\s+(\d+)", out)
        if m_comp:
            pages = int(m_comp.group(1))
            return round((pages * page_size) / (1024**3), 2)
    except Exception:
        pass
    return 0.0


def get_memory_metrics(client: Optional[ollama.Client] = None) -> dict:
    """クライアントメモリと Ollama サーバー上のモデルRAM/VRAM占有量を取得する。"""
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    compressed_gb = _get_macos_compressed_gb()

    ollama_ram_gb = 0.0
    ollama_vram_gb = 0.0
    loaded_models: list[str] = []
    if client is not None:
        try:
            ps_resp = client.ps()
            for m in ps_resp.models:
                name = getattr(m, "model", None) or getattr(m, "name", "")
                total_bytes = getattr(m, "size", None)
                vram_bytes = getattr(m, "size_vram", None)
                if total_bytes is not None:
                    ollama_ram_gb += total_bytes / (1024**3)
                if vram_bytes is not None:
                    ollama_vram_gb += vram_bytes / (1024**3)
                if name:
                    loaded_models.append(name)
        except Exception:
            pass

    return {
        "system_mem_used_gb": round(vm.used / (1024**3), 2),
        "system_mem_percent": round(vm.percent, 1),
        "mem_compressed_gb": compressed_gb,
        "swap_used_gb": round(swap.used / (1024**3), 2),
        "ollama_model_ram_gb": round(ollama_ram_gb, 2),
        "ollama_vram_gb": round(ollama_vram_gb, 2),
        "loaded_models": loaded_models,
    }


# ---------------------------------------------------------------------------
# 5. VLM 推論 & ベンチマーク記録
# ---------------------------------------------------------------------------
def _extract_json_object(text: str) -> str:
    """モデル出力からJSONオブジェクト部分を抽出する。"""
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def build_cloud_safe_payload(record: dict) -> dict:
    """クラウドLLMへ安全に送信できる匿名化済み最小JSONペイロードを構築する。"""
    return {
        "timestamp": record["timestamp"],
        "active_app": record["active_app"],
        "user_action_state": record["user_action_state"],
        "ai_opportunity_flag": record["ai_opportunity_flag"],
        "bottleneck_reason": record["bottleneck_reason"],
        "masked_summary": record["masked_summary"],
    }


def analyze_image(
    image_path: Path,
    model: str = DEFAULT_MODEL,
    max_side: int = MAX_IMAGE_SIDE,
    log_path: Optional[Path] = LOG_PATH,
    keep_alive: Optional[str] = None,
    source_label: Optional[str] = None,
    max_retries: int = 2,
) -> dict:
    """単一画像を閉域VLMで解析し、全出力フィールドへの二段マスキングとメトリクス記録を行う。"""
    raw_file_bytes = image_path.stat().st_size
    image_bytes, resized_img = resize_image_bytes(image_path, max_side=max_side)
    client = ollama.Client(host=OLLAMA_HOST, timeout=180.0)

    user_prompt = "この画面の操作状態とAI自動化余地を解析し、個人情報を伏せつつ業務上の入力制約は残して指定の5キーのJSONで出力してください。"
    observation: Optional[ScreenObservation] = None
    response = None

    t0 = time.perf_counter()
    last_err: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        prompt_text = user_prompt
        if attempt > 0 and last_err is not None:
            prompt_text += (
                "\n※前回出力でスキーマ検証エラーが発生しました。必ず active_app, user_action_state, "
                "ai_opportunity_flag, bottleneck_reason, masked_summary の5キーのみを正しい型で出力してください。"
            )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt_text, "images": [image_bytes]},
            # Qwen3-VL等のThinkingモデルがtemperature=0で長大な思考ループに入るのを防ぐprefill
            {"role": "assistant", "content": "<think>\n</think>\n"},
        ]
        chat_kwargs: dict = {
            "model": model,
            "messages": messages,
            "format": ScreenObservation.model_json_schema(),
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 512},
            "think": False,
        }
        if keep_alive is not None:
            chat_kwargs["keep_alive"] = keep_alive

        try:
            response = client.chat(**chat_kwargs)
        except ollama.ResponseError as exc:
            if "think" in str(exc).lower():
                chat_kwargs.pop("think", None)
                response = client.chat(**chat_kwargs)
            else:
                raise

        raw_content = _extract_json_object(response.message.content)
        try:
            observation = ScreenObservation.model_validate_json(raw_content)
            break
        except ValidationError as exc:
            last_err = exc
            if attempt == max_retries:
                raise

    wall_time_sec = round(time.perf_counter() - t0, 3)
    assert observation is not None and response is not None

    # 二段マスキング（Stage 2）: 境界越えペイロードに入る全文字列フィールドへ適用
    final_app, app_caught, app_types = deterministic_mask(observation.active_app)
    final_summary, summary_caught, summary_types = deterministic_mask(observation.masked_summary)
    final_reason, reason_caught, reason_types = deterministic_mask(observation.bottleneck_reason)
    stage2_caught_pii = app_caught + summary_caught + reason_caught
    stage2_caught_types = app_types + summary_types + reason_types

    # Ollama メトリクス（ナノ秒 -> 秒、トークン数）
    load_sec = round((getattr(response, "load_duration", 0) or 0) / 1e9, 3)
    prompt_eval_sec = round((getattr(response, "prompt_eval_duration", 0) or 0) / 1e9, 3)
    eval_sec = round((getattr(response, "eval_duration", 0) or 0) / 1e9, 3)
    prompt_tokens = int(getattr(response, "prompt_eval_count", 0) or 0)
    eval_tokens = int(getattr(response, "eval_count", 0) or 0)
    mem_metrics = get_memory_metrics(client)

    # ローカルの絶対パスや一時パスをログに残さない
    if source_label is not None:
        image_label = source_label
    elif "zennfes_obs_" in str(image_path):
        image_label = "<live_screen_capture>"
    else:
        image_label = image_path.name if image_path.is_absolute() else str(image_path)

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "image": image_label,
        "model": model,
        "max_side": max_side,
        "resized_size": f"{resized_img.width}x{resized_img.height}",
        "raw_image_bytes": raw_file_bytes,
        "resized_png_bytes": len(image_bytes),
        "active_app": final_app,
        "user_action_state": observation.user_action_state,
        "ai_opportunity_flag": observation.ai_opportunity_flag,
        "bottleneck_reason": final_reason,
        "stage1_masked_summary": observation.masked_summary,
        "masked_summary": final_summary,
        "stage2_caught_pii": stage2_caught_pii,
        "stage2_caught_types": stage2_caught_types,
        "wall_time_sec": wall_time_sec,
        "load_sec": load_sec,
        "prompt_eval_sec": prompt_eval_sec,
        "eval_sec": eval_sec,
        "prompt_tokens": prompt_tokens,
        "eval_tokens": eval_tokens,
        **mem_metrics,
    }
    safe_payload = build_cloud_safe_payload(record)
    record["anonymized_payload_bytes"] = len(
        json.dumps(safe_payload, ensure_ascii=False).encode("utf-8")
    )

    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    return record


def run_interactive_observer(
    model: str,
    max_side: int,
    interval: Optional[float],
    diff_threshold: float,
    max_captures: int,
) -> None:
    """オプトイン（Enterキー）または --interval 指定で実画面を観察する。"""
    print(
        f"=== オプトイン画面観察モード (model={model}, max_side={max_side}, diff_threshold={diff_threshold}) ==="
    )
    if interval is None:
        print("Enterキーを押すと1回キャプチャ＆解析を実行します。終了するには `q` + Enter。")
    else:
        print(f"{interval} 秒間隔で最大 {max_captures} 回キャプチャします (Ctrl+C で停止)。")

    prev_img: Optional[Image.Image] = None
    count = 0

    with tempfile.TemporaryDirectory(prefix="zennfes_obs_") as tmpdir:
        tmp_png = Path(tmpdir) / "capture.png"
        while True:
            if interval is None:
                user_in = input("\n[Enterでキャプチャ / qで終了] > ").strip().lower()
                if user_in == "q":
                    print("終了します。")
                    break
            else:
                if count >= max_captures:
                    print("指定回数に達したため終了します。")
                    break
                if count > 0:
                    time.sleep(interval)

            count += 1
            capture_screen_macos(tmp_png)
            _, curr_img = resize_image_bytes(tmp_png, max_side=max_side)

            if prev_img is not None:
                diff_val = compute_mean_brightness_diff(prev_img, curr_img)
                if diff_val < diff_threshold:
                    print(
                        f"[{count}] 画面差分 {diff_val:.2f} < 閾値 {diff_threshold:.2f} のため VLM 推論をスキップしました。"
                    )
                    continue
                print(f"[{count}] 画面差分 {diff_val:.2f} >= 閾値 {diff_threshold:.2f} -> VLM 推論を実行します...")
            else:
                print(f"[{count}] 初回キャプチャ -> VLM 推論を実行します...")

            prev_img = curr_img
            result = analyze_image(
                tmp_png,
                model=model,
                max_side=max_side,
                source_label="<live_screen_capture>",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description="オプトイン画面観察 ＋ VLM状態抽出 ＋ 二段マスキング")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"使用するVLMモデル (default: {DEFAULT_MODEL})")
    parser.add_argument("--image", type=Path, help="実画面の代わりに解析する単一画像パス")
    parser.add_argument(
        "--max-side",
        type=int,
        default=MAX_IMAGE_SIDE,
        help=f"リサイズ時の最大長辺px (default: {MAX_IMAGE_SIDE})",
    )
    parser.add_argument("--interval", type=float, default=None, help="自動テスト用キャプチャ間隔（秒）")
    parser.add_argument("--max-captures", type=int, default=3, help="--interval 時の最大キャプチャ回数")
    parser.add_argument(
        "--diff-threshold",
        type=float,
        default=DEFAULT_DIFF_THRESHOLD,
        help=f"フレームスキップ用の平均輝度差閾値 (default: {DEFAULT_DIFF_THRESHOLD})",
    )
    args = parser.parse_args()

    if args.image is not None:
        if not args.image.exists():
            print(f"[ERROR] 画像が見つかりません: {args.image}", file=sys.stderr)
            return 1
        result = analyze_image(args.image, model=args.model, max_side=args.max_side)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    try:
        run_interactive_observer(
            model=args.model,
            max_side=args.max_side,
            interval=args.interval,
            diff_threshold=args.diff_threshold,
            max_captures=args.max_captures,
        )
    except KeyboardInterrupt:
        print("\n中断しました。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
