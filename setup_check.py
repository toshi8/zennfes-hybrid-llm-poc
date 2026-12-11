#!/usr/bin/env python3
"""閉域ローカルVLM環境（Ollama + Qwen3-VL）の事前チェックツール。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import ollama
import psutil

DEFAULT_VLM_MODEL = "qwen3-vl:8b"
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
SERVER_JSON_PATH = Path.home() / ".ollama" / "server.json"
SERVER_JSON_DISPLAY = "~/.ollama/server.json"


def _detect_listener_kind(port: int) -> str:
    """指定ポートをListenしているプロセス種別 ('ssh_tunnel' | 'local_ollama' | 'unknown') を返す。"""
    try:
        out = subprocess.check_output(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
        )
        lower = out.lower()
        if "\nssh " in lower or " ssh " in lower:
            return "ssh_tunnel"
        if "ollama" in lower:
            return "local_ollama"
    except Exception:
        pass
    return "unknown"


def _check_ollama_process_env() -> tuple[bool, str]:
    """ローカルで実行中の Ollama サーバープロセスに OLLAMA_NO_CLOUD=1 が設定されているか確認する。"""
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()
            if "ollama" not in name and "ollama" not in cmdline:
                continue
            if proc.pid == os.getpid() or "python" in name:
                continue
            env = proc.environ()
            val = env.get("OLLAMA_NO_CLOUD", "").strip().lower()
            if val in ("1", "true", "yes"):
                return True, f"ローカル Ollama サーバープロセス (PID={proc.pid}) に OLLAMA_NO_CLOUD=1 が適用されています"
        except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
            continue
    return False, ""


def check_no_cloud_setting(port: int) -> tuple[str, str]:
    """接続形態（ローカル起動 or SSHトンネル）に応じて閉域設定を診断する。"""
    listener = _detect_listener_kind(port)
    if listener == "ssh_tunnel":
        return (
            "INFO",
            f"ポート {port} は SSH ポートフォワード経由で閉域 Ollama サーバーへ接続されています。\n"
            "       ※ 閉域設定（`OLLAMA_NO_CLOUD=1` またはサーバー側のファイアウォール遮断）は、\n"
            "          手元 Mac ではなく **SSH 接続先の Ollama サーバー側** で有効化してください。",
        )

    if SERVER_JSON_PATH.exists():
        try:
            data = json.loads(SERVER_JSON_PATH.read_text(encoding="utf-8"))
            if data.get("disable_ollama_cloud") is True:
                return "OK", f"{SERVER_JSON_DISPLAY} で `disable_ollama_cloud: true` が有効です"
        except (OSError, json.JSONDecodeError) as exc:
            return "WARN", f"{SERVER_JSON_DISPLAY} の読み込みに失敗しました: {exc}"

    proc_ok, proc_msg = _check_ollama_process_env()
    if proc_ok:
        return "OK", proc_msg

    client_val = os.environ.get("OLLAMA_NO_CLOUD", "").strip().lower()
    if client_val in ("1", "true", "yes"):
        return (
            "WARN",
            "現在のシェルには OLLAMA_NO_CLOUD=1 がありますが、Ollama サーバー側の設定が確認できません。\n"
            "       ※ `OLLAMA_NO_CLOUD` はクライアントではなく Ollama サーバープロセス側で有効にする必要があります。\n"
            "       -> CLI版: `OLLAMA_NO_CLOUD=1 ollama serve` でサーバーを起動\n"
            f"       -> GUI版: `launchctl setenv OLLAMA_NO_CLOUD 1` 後に再起動、または {SERVER_JSON_DISPLAY} を確認",
        )

    return (
        "NG",
        "閉域設定が未検出です。Ollama サーバー側で `OLLAMA_NO_CLOUD=1` を設定して起動してください。",
    )


def check_ollama_models(target_model: str) -> tuple[bool, bool, list[dict]]:
    """Ollama APIへの疎通と対象モデルの存在を確認する。"""
    client = ollama.Client(host=OLLAMA_HOST)
    try:
        response = client.list()
    except Exception as exc:
        print(f"[NG] Ollama への接続に失敗しました ({OLLAMA_HOST}): {exc}")
        return False, False, []

    models = []
    for m in response.models:
        name = getattr(m, "model", None) or getattr(m, "name", "")
        size_gb = (getattr(m, "size", 0) or 0) / (1024**3)
        models.append({"name": name, "size_gb": round(size_gb, 2)})

    found = any(m["name"] == target_model for m in models)
    return True, found, models


def main() -> int:
    parser = argparse.ArgumentParser(description="閉域ローカルVLM環境のセットアップチェック")
    parser.add_argument(
        "--model",
        default=DEFAULT_VLM_MODEL,
        help=f"確認対象のVLMモデル名 (default: {DEFAULT_VLM_MODEL})",
    )
    args = parser.parse_args()

    parsed = urlparse(OLLAMA_HOST)
    port = parsed.port or 11434

    print("=== Zennfes Hybrid LLM PoC: 環境・閉域チェック ===")

    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    print(
        f"[INFO] クライアントメモリ: active/wired {vm.used / (1024**3):.2f} GB / "
        f"{vm.total / (1024**3):.2f} GB ({vm.percent:.1f}% 使用, Swap {swap.used / (1024**3):.2f} GB)"
    )

    cloud_status, cloud_msg = check_no_cloud_setting(port)
    print(f"[{cloud_status}] 閉域・接続診断: {cloud_msg}")

    connected, model_found, models = check_ollama_models(args.model)
    if not connected:
        return 1

    print(f"[OK] Ollama API に接続できました ({OLLAMA_HOST})")
    print(f"[INFO] サーバー上の利用可能モデル ({len(models)} 件):")
    for m in models:
        marker = " <-- 対象VLM" if m["name"] == args.model else ""
        print(f"       - {m['name']} ({m['size_gb']:.2f} GB){marker}")

    if model_found:
        print(f"[OK] 対象モデル `{args.model}` を確認しました。")
    else:
        print(f"[NG] 対象モデル `{args.model}` がサーバー上に存在しません (`ollama pull {args.model}`)。")

    return 0 if (connected and model_found and cloud_status in ("OK", "INFO", "WARN")) else 1


if __name__ == "__main__":
    sys.exit(main())
