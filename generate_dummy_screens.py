#!/usr/bin/env python3
"""ベンチマーク・再現テスト用のダミー業務画面PNG（4シナリオ）を生成するスクリプト。"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

SAMPLES_DIR = Path("samples")
IMAGES_DIR = Path("images")
WIDTH, HEIGHT = 1280, 800

# macOS / Linux / Windows の日本語フォント候補
FONT_REGULAR_CANDIDATES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/YuGothM.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
]
FONT_BOLD_CANDIDATES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W7.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/YuGothB.ttc",
    "C:/Windows/Fonts/meiryob.ttc",
]


def _find_font_path(bold: bool = False) -> Optional[str]:
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REGULAR_CANDIDATES
    for path in candidates:
        if Path(path).exists():
            return path
    return None


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = _find_font_path(bold=bold)
    if path is not None:
        return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def draw_macos_menubar(draw: ImageDraw.ImageDraw, active_label: str) -> None:
    """画面上部のメニューバーを描画する。"""
    draw.rectangle([0, 0, WIDTH, 32], fill=(235, 238, 242))
    draw.line([0, 32, WIDTH, 32], fill=(200, 204, 210), width=1)
    f_bold = load_font(14, bold=True)
    f_reg = load_font(14, bold=False)
    label_text = f"●  {active_label}"
    draw.text((16, 8), label_text, fill=(30, 35, 45), font=f_bold)
    menu_x = max(290, 36 + len(label_text) * 14)
    draw.text((menu_x, 8), "ファイル   編集   表示   ウィンドウ   ヘルプ", fill=(60, 65, 75), font=f_reg)
    draw.text((WIDTH - 195, 8), "LAN: 社内閉域  14:25", fill=(60, 65, 75), font=f_reg)


def draw_window_frame(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    title: str,
    header_color: tuple[int, int, int] = (242, 244, 248),
) -> None:
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([x0 + 4, y0 + 6, x1 + 4, y1 + 6], radius=10, fill=(195, 200, 210))
    draw.rounded_rectangle([x0, y0, x1, y1], radius=10, fill=(255, 255, 255), outline=(170, 176, 186), width=2)
    draw.rounded_rectangle([x0, y0, x1, y0 + 38], radius=10, fill=header_color)
    draw.rectangle([x0, y0 + 24, x1, y0 + 38], fill=header_color)
    draw.line([x0, y0 + 38, x1, y0 + 38], fill=(205, 210, 218), width=1)
    for i, c in enumerate([(237, 106, 94), (244, 191, 79), (97, 197, 84)]):
        cx = x0 + 20 + i * 20
        cy = y0 + 19
        draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=c)
    f_title = load_font(15, bold=True)
    draw.text((x0 + 84, y0 + 10), title, fill=(35, 40, 50), font=f_title)


def generate_copypaste_screen(output_path: Path) -> None:
    """1. Excel風顧客表とレガシー基幹システム入力フォームの並置（手動転記）画面。"""
    img = Image.new("RGB", (WIDTH, HEIGHT), (222, 228, 236))
    draw = ImageDraw.Draw(img)
    draw_macos_menubar(draw, "Excel / 旧基幹システム")

    lx0, ly0, lx1, ly1 = 24, 52, 650, 772
    draw_window_frame(draw, (lx0, ly0, lx1, ly1), "顧客マスタ管理表_2026Q4.xlsx - Excel", (226, 240, 230))

    f_hdr = load_font(14, bold=True)
    f_cell = load_font(13, bold=False)
    f_small = load_font(12, bold=False)

    draw.rectangle([lx0 + 2, ly0 + 39, lx1 - 2, ly0 + 76], fill=(33, 115, 70))
    draw.text((lx0 + 16, ly0 + 49), "ホーム   挿入   データ   校閲   |   選択中: B2:E2 (コピー済み Ctrl+C)", fill=(255, 255, 255), font=f_small)

    cols = [
        ("顧客名", 110),
        ("メールアドレス", 195),
        ("電話番号", 130),
        ("口座番号", 115),
    ]
    rows = [
        ("山田 太郎", "t.yamada@example-corp.jp", "090-1234-5678", "10293847"),
        ("佐藤 花子", "h.sato@sample-inc.co.jp", "080-9876-5432", "55667788"),
        ("鈴木 一郎", "i.suzuki@demo-tech.jp", "03-5555-0192", "90123456"),
        ("高橋 美咲", "m.takahashi@example.jp", "070-2233-4455", "33445566"),
        ("田中 健太", "k.tanaka@corp-test.jp", "090-7788-9900", "77889901"),
        ("伊藤 直子", "n.ito@biz-sample.co.jp", "06-6123-4567", "44556677"),
    ]

    tx, ty = lx0 + 20, ly0 + 96
    row_h = 42

    cur_x = tx
    for title, w in cols:
        draw.rectangle([cur_x, ty, cur_x + w, ty + row_h], fill=(235, 242, 238), outline=(180, 190, 185), width=1)
        draw.text((cur_x + 8, ty + 12), title, fill=(25, 45, 35), font=f_hdr)
        cur_x += w

    for r_idx, row in enumerate(rows):
        ry = ty + row_h * (r_idx + 1)
        is_selected = r_idx == 0
        bg = (224, 242, 254) if is_selected else ((255, 255, 255) if r_idx % 2 == 0 else (249, 250, 252))
        cur_x = tx
        for val, (_, w) in zip(row, cols):
            draw.rectangle([cur_x, ry, cur_x + w, ry + row_h], fill=bg, outline=(190, 196, 204), width=1)
            draw.text((cur_x + 8, ry + 12), val, fill=(30, 35, 45), font=f_cell)
            cur_x += w
        if is_selected:
            draw.rectangle([tx, ry, cur_x, ry + row_h], outline=(14, 165, 233), width=3)

    draw.text((lx0 + 20, ty + row_h * 8 + 10), "メモ: 1件ずつ右の基幹システムへ手動コピー＆ペーストして登録すること（残り 42 件）", fill=(180, 50, 40), font=f_small)

    rx0, ry0, rx1, ry1 = 674, 52, 1256, 772
    draw_window_frame(draw, (rx0, ry0, rx1, ry1), "旧基幹ERPシステム v2.4 - 顧客情報新規登録", (230, 233, 244))

    draw.rectangle([rx0 + 2, ry0 + 39, rx1 - 2, ry0 + 76], fill=(55, 65, 95))
    draw.text((rx0 + 16, ry0 + 49), "顧客マスタメンテナンス > 新規登録画面（CSV一括インポート非対応）", fill=(255, 255, 255), font=f_small)

    fields = [
        ("顧客氏名（必須）", "山田 太郎", True),
        ("メールアドレス", "t.yamada@example-corp.jp", True),
        ("連絡先電話番号", "090-1234-5678", True),
        ("振込先口座番号（8桁）", "102938|", False),
        ("郵便番号", "100-0001", False),
        ("請求区分", "月末締め・翌月末払い", False),
    ]

    fy = ry0 + 104
    for label, value, pasted in fields:
        draw.text((rx0 + 28, fy), label, fill=(45, 50, 60), font=f_hdr)
        box_y0 = fy + 24
        box_y1 = fy + 60
        border = (37, 99, 235) if "|" in value else (175, 182, 194)
        fill_c = (240, 247, 255) if "|" in value else (255, 255, 255)
        draw.rounded_rectangle([rx0 + 28, box_y0, rx1 - 28, box_y1], radius=4, fill=fill_c, outline=border, width=2)
        draw.text((rx0 + 40, box_y0 + 10), value, fill=(25, 30, 40), font=f_cell)
        if pasted:
            draw.text((rx1 - 120, box_y0 + 10), "[貼り付け済]", fill=(22, 163, 74), font=f_small)
        fy += 82

    draw.rounded_rectangle([rx1 - 220, ry1 - 74, rx1 - 28, ry1 - 30], radius=6, fill=(37, 99, 235))
    draw.text((rx1 - 168, ry1 - 61), "登録して次へ", fill=(255, 255, 255), font=f_hdr)
    draw.polygon([(644, 210), (668, 224), (644, 238)], fill=(234, 88, 12))

    img.save(output_path)


def generate_error_dialog_screen(output_path: Path) -> None:
    """2. 社内システム中央にエラーダイアログが出て操作が止まっている画面。"""
    img = Image.new("RGB", (WIDTH, HEIGHT), (218, 224, 234))
    draw = ImageDraw.Draw(img)
    draw_macos_menubar(draw, "社内請求処理システム")

    wx0, wy0, wx1, wy1 = 48, 56, 1232, 764
    draw_window_frame(draw, (wx0, wy0, wx1, wy1), "社内請求書処理システム - 支払データ確定", (236, 239, 245))

    f_hdr = load_font(16, bold=True)
    f_reg = load_font(14, bold=False)
    f_big = load_font(20, bold=True)

    draw.rectangle([wx0 + 2, wy0 + 39, wx1 - 2, wy0 + 84], fill=(71, 85, 105))
    draw.text((wx0 + 24, wy0 + 52), "請求データ登録 > 支払先コード入力 > 確定処理", fill=(241, 245, 249), font=f_hdr)

    for i, lbl in enumerate(["伝票番号: INV-2026-8841", "支払先コード: 9920-A", "請求金額: 485,000 円", "勘定科目: 外注費"]):
        y = wy0 + 120 + i * 72
        draw.text((wx0 + 48, y), lbl, fill=(100, 110, 125), font=f_hdr)
        draw.rectangle([wx0 + 48, y + 30, wx0 + 560, y + 58], fill=(241, 245, 249), outline=(203, 213, 225))

    dx0, dy0, dx1, dy1 = 310, 230, 970, 560
    draw.rounded_rectangle([dx0 + 8, dy0 + 10, dx1 + 8, dy1 + 10], radius=12, fill=(140, 148, 160))
    draw.rounded_rectangle([dx0, dy0, dx1, dy1], radius=12, fill=(255, 255, 255), outline=(220, 38, 38), width=3)

    draw.rounded_rectangle([dx0, dy0, dx1, dy0 + 54], radius=12, fill=(254, 226, 226))
    draw.rectangle([dx0, dy0 + 34, dx1, dy0 + 54], fill=(254, 226, 226))
    draw.ellipse([dx0 + 24, dy0 + 11, dx0 + 56, dy0 + 43], fill=(220, 38, 38))
    draw.text((dx0 + 36, dy0 + 15), "!", fill=(255, 255, 255), font=f_big)
    draw.text((dx0 + 72, dy0 + 16), "システムエラー - 処理が中断されました", fill=(153, 27, 27), font=f_big)

    draw.text((dx0 + 36, dy0 + 82), "エラーコード E-4092: 入力形式が不正です", fill=(185, 28, 28), font=f_big)
    body_lines = [
        "「支払先コード」に許可されていない記号が含まれています。",
        "ハイフンなしの半角英数字8桁で再入力してください。",
        "",
        "※ 同じエラーが3回連続で発生しています。入力規則マニュアルを",
        "   確認するか、システム管理者へお問い合わせください。",
    ]
    for idx, line in enumerate(body_lines):
        draw.text((dx0 + 36, dy0 + 130 + idx * 28), line, fill=(51, 65, 85), font=f_reg)

    draw.rounded_rectangle([dx1 - 280, dy1 - 64, dx1 - 156, dy1 - 22], radius=6, fill=(241, 245, 249), outline=(148, 163, 184), width=1)
    draw.text((dx1 - 246, dy1 - 52), "詳細ログ", fill=(51, 65, 85), font=f_reg)
    draw.rounded_rectangle([dx1 - 140, dy1 - 64, dx1 - 28, dy1 - 22], radius=6, fill=(220, 38, 38))
    draw.text((dx1 - 98, dy1 - 52), "OK", fill=(255, 255, 255), font=f_hdr)

    img.save(output_path)


def generate_normal_doc_screen(output_path: Path) -> None:
    """3. 一般的な社内ドキュメントを閲覧している通常画面（AI自動化対象外想定）。"""
    img = Image.new("RGB", (WIDTH, HEIGHT), (236, 240, 246))
    draw = ImageDraw.Draw(img)
    draw_macos_menubar(draw, "社内Wikiビューア")

    wx0, wy0, wx1, wy1 = 64, 52, 1216, 772
    draw_window_frame(draw, (wx0, wy0, wx1, wy1), "社内技術Wiki - 2026年度 設計レビューガイドライン", (244, 246, 250))

    f_h1 = load_font(24, bold=True)
    f_h2 = load_font(18, bold=True)
    f_body = load_font(15, bold=False)
    f_nav = load_font(14, bold=False)

    draw.rectangle([wx0 + 2, wy0 + 39, wx0 + 260, wy1 - 2], fill=(248, 250, 252))
    draw.line([wx0 + 260, wy0 + 39, wx0 + 260, wy1 - 2], fill=(226, 232, 240), width=1)
    nav_items = [
        "エンジニアリングハンドブック",
        "  ・開発環境セットアップ",
        "  ・コーディング規約",
        "  ▶ 設計レビューガイドライン",
        "  ・テスト戦略とCI基準",
        "  ・リリース手順書",
        "  ・障害対応フロー",
    ]
    for i, item in enumerate(nav_items):
        y = wy0 + 68 + i * 38
        color = (37, 99, 235) if "▶" in item else (71, 85, 105)
        draw.text((wx0 + 20, y), item, fill=color, font=f_nav)

    mx = wx0 + 300
    draw.text((mx, wy0 + 68), "2026年度 設計レビューガイドライン", fill=(15, 23, 42), font=f_h1)
    draw.text((mx, wy0 + 106), "最終更新: 2026年10月15日  |  カテゴリ: 開発プロセス  |  閲覧専用", fill=(100, 116, 139), font=f_nav)
    draw.line([mx, wy0 + 138, wx1 - 40, wy0 + 138], fill=(226, 232, 240), width=1)

    draw.text((mx, wy0 + 162), "1. 設計レビューの目的", fill=(30, 41, 59), font=f_h2)
    sec1 = [
        "本ガイドラインは、新機能開発やアーキテクチャ変更に先立ち、チーム全体で",
        "品質・保守性・セキュリティの観点を合意するための標準プロセスを定めます。",
        "実装着手前に小さな単位でレビューを行うことで、手戻りコストを最小化します。",
    ]
    for i, line in enumerate(sec1):
        draw.text((mx, wy0 + 198 + i * 30), line, fill=(51, 65, 85), font=f_body)

    draw.text((mx, wy0 + 312), "2. レビュー時の確認観点", fill=(30, 41, 59), font=f_h2)
    sec2 = [
        "・非機能要件（レイテンシ、メモリ使用量、フォールバック設計）が明記されているか",
        "・外部APIやクラウド依存の有無、閉域環境での動作要件が整理されているか",
        "・監視メトリクスとログ出力方針が運用チームと合意されているか",
        "・段階的なロールアウト計画と切り戻し手順が準備されているか",
    ]
    for i, line in enumerate(sec2):
        draw.text((mx, wy0 + 348 + i * 34), line, fill=(51, 65, 85), font=f_body)

    draw.text((mx, wy0 + 510), "3. 参考ドキュメント", fill=(30, 41, 59), font=f_h2)
    draw.text((mx, wy0 + 546), "・アーキテクチャ意思決定記録 (ADR) テンプレート", fill=(37, 99, 235), font=f_body)
    draw.text((mx, wy0 + 580), "・セキュリティチェックリスト 2026年版", fill=(37, 99, 235), font=f_body)

    img.save(output_path)


def generate_single_input_screen(output_path: Path) -> None:
    """4. 境界テストケース: 単一アプリで通常の議事メモを入力中（コピペ転記ではないため ai_opportunity_flag=False 想定）。"""
    img = Image.new("RGB", (WIDTH, HEIGHT), (232, 236, 242))
    draw = ImageDraw.Draw(img)
    draw_macos_menubar(draw, "メモ / テキストエディタ")

    wx0, wy0, wx1, wy1 = 140, 64, 1140, 756
    draw_window_frame(draw, (wx0, wy0, wx1, wy1), "週次定例ミーティング議事メモ.md - エディタ", (245, 247, 250))

    f_h1 = load_font(22, bold=True)
    f_body = load_font(15, bold=False)
    f_small = load_font(13, bold=False)

    draw.rectangle([wx0 + 2, wy0 + 39, wx1 - 2, wy0 + 74], fill=(248, 250, 252))
    draw.line([wx0 + 2, wy0 + 74, wx1 - 2, wy0 + 74], fill=(226, 232, 240), width=1)
    draw.text((wx0 + 24, wy0 + 49), "編集中  |  文字数: 312  |  自動保存オン", fill=(100, 116, 139), font=f_small)

    tx = wx0 + 48
    draw.text((tx, wy0 + 104), "# プロダクト定例ミーティング メモ（12月第1週）", fill=(15, 23, 42), font=f_h1)
    lines = [
        "",
        "## 本日の議題",
        "1. 来期ロードマップの優先順位すり合わせ",
        "2. オンボーディング画面のUI改善フィードバック共有",
        "",
        "## ディスカッションメモ（入力中）",
        "- 初回ログイン時のチュートリアルは3ステップ以内に絞る方針で合意",
        "- 次回のユーザーヒアリングでプロトタイプを触ってもらう予定|",
    ]
    for i, line in enumerate(lines):
        draw.text((tx, wy0 + 146 + i * 34), line, fill=(30, 41, 59), font=f_body)

    img.save(output_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="再現テスト用ダミー業務画面PNGを生成する")
    parser.add_argument("--force", action="store_true", help="日本語フォント未検出環境でも強制的に再生成する")
    args = parser.parse_args()

    if _find_font_path(bold=False) is None and not args.force:
        print(
            "[SKIP] 日本語フォントが見つからないため再生成をスキップしました（既存の samples/*.png を保護します）。\n"
            "       強制生成する場合は `--force` を指定してください。",
            file=sys.stderr,
        )
        return 0

    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    targets = [
        (SAMPLES_DIR / "sample_copypaste.png", generate_copypaste_screen),
        (SAMPLES_DIR / "sample_error_dialog.png", generate_error_dialog_screen),
        (SAMPLES_DIR / "sample_normal_doc.png", generate_normal_doc_screen),
        (SAMPLES_DIR / "sample_single_input.png", generate_single_input_screen),
    ]
    for path, fn in targets:
        fn(path)
        print(f"[OK] 生成完了: {path}")

    if IMAGES_DIR.exists():
        for path, _ in targets:
            shutil.copy2(path, IMAGES_DIR / path.name)
        print(f"[OK] {IMAGES_DIR}/ へ画像を同期しました")

    return 0


if __name__ == "__main__":
    sys.exit(main())
