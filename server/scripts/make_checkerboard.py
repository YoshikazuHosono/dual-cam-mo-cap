"""印刷用チェッカーボード(SVG)を生成する。

SVG は mm 単位で出力するので、プリンタで「100%（実寸・フィット無効）」で印刷すれば
正確なマス目になる。スケールバー付きなので印刷後に定規で実寸確認できる。

使い方:
    python server/scripts/make_checkerboard.py            # 既定 9x6内側コーナー・25mm・A4横
    python server/scripts/make_checkerboard.py --inner-cols 9 --inner-rows 6 --square-mm 25 \
        --out docs/checkerboard_9x6_25mm.svg

注意: OpenCV の pattern_size は「内側コーナー数 (列, 行)」。例 9x6 内側 → マスは 10x7。
"""

from __future__ import annotations

import argparse
from pathlib import Path

# A4 (mm)
A4_W, A4_H = 297.0, 210.0  # 横向き


def build_svg(inner_cols: int, inner_rows: int, square_mm: float) -> str:
    squares_x = inner_cols + 1
    squares_y = inner_rows + 1
    board_w = squares_x * square_mm
    board_h = squares_y * square_mm
    if board_w > A4_W or board_h > A4_H:
        raise SystemExit(
            f"ボード {board_w:.0f}x{board_h:.0f}mm が A4横({A4_W:.0f}x{A4_H:.0f})に収まりません。"
            "マス寸法かコーナー数を小さくしてください。"
        )
    x0 = (A4_W - board_w) / 2.0
    y0 = (A4_H - board_h) / 2.0

    rects: list[str] = []
    for j in range(squares_y):
        for i in range(squares_x):
            if (i + j) % 2 == 0:  # 市松（左上を黒に）
                x = x0 + i * square_mm
                y = y0 + j * square_mm
                rects.append(
                    f'<rect x="{x:.3f}" y="{y:.3f}" width="{square_mm:.3f}" '
                    f'height="{square_mm:.3f}" fill="black"/>'
                )

    # スケールバー（50mm）。印刷後に定規で長さ確認用。
    bar = 50.0
    bx = x0
    by = y0 + board_h + 8.0
    scale = (
        f'<line x1="{bx:.3f}" y1="{by:.3f}" x2="{bx + bar:.3f}" y2="{by:.3f}" '
        f'stroke="black" stroke-width="0.4"/>'
        f'<line x1="{bx:.3f}" y1="{by - 2:.3f}" x2="{bx:.3f}" y2="{by + 2:.3f}" stroke="black" stroke-width="0.4"/>'
        f'<line x1="{bx + bar:.3f}" y1="{by - 2:.3f}" x2="{bx + bar:.3f}" y2="{by + 2:.3f}" stroke="black" stroke-width="0.4"/>'
        f'<text x="{bx + bar + 3:.3f}" y="{by + 2:.3f}" font-size="4" font-family="sans-serif">'
        f"50mm (100%印刷で実寸確認)</text>"
    )
    label = (
        f'<text x="{x0:.3f}" y="{y0 - 4:.3f}" font-size="4" font-family="sans-serif">'
        f"DualCam MoCap board: {inner_cols}x{inner_rows} inner corners, "
        f"{square_mm:.0f}mm squares — print at 100%</text>"
    )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{A4_W}mm" height="{A4_H}mm" viewBox="0 0 {A4_W} {A4_H}">'
        f'<rect width="{A4_W}" height="{A4_H}" fill="white"/>'
        f"{''.join(rects)}{label}{scale}</svg>"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="印刷用チェッカーボードSVG生成")
    ap.add_argument("--inner-cols", type=int, default=9)
    ap.add_argument("--inner-rows", type=int, default=6)
    ap.add_argument("--square-mm", type=float, default=25.0)
    ap.add_argument("--out", default="docs/checkerboard_9x6_25mm.svg")
    args = ap.parse_args()

    svg = build_svg(args.inner_cols, args.inner_rows, args.square_mm)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8")
    print(f"[OK] {out} を生成（{args.inner_cols}x{args.inner_rows} 内側コーナー / {args.square_mm:.0f}mm角）")


if __name__ == "__main__":
    main()
