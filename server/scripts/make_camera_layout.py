"""カメラ推奨設置位置の図(SVG)を生成する。

ユーザーが2台のカメラをどこに置けば良いかを一目で分かるようにする模式図。
- 上面図: 被写体を正面から左右に開いて配置（間隔・距離・視差角・前方の良ゾーン・背面の死角）。
- 側面図: レンズは胸〜腰の高さで「水平」に。下向き（俯角）は直立を前傾に出力する原因（Phase A 連動）。

寸法は実測ではなく模式（schematic）なのでスケール印刷は不要。viewBox 内の相対座標で描く。

使い方:
    python server/scripts/make_camera_layout.py
    # 既定で docs/camera_layout.svg と frontend/public/camera_layout.svg の両方に書き出す
    python server/scripts/make_camera_layout.py --out docs/camera_layout.svg --public frontend/public/camera_layout.svg
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

W, H = 980.0, 560.0

# 配色（アプリのアクセントに寄せる）
CAM = "#2d6cdf"
SUBJ = "#ff7043"
INK = "#222222"
SUB = "#5b6472"
GOOD = "rgba(76,175,80,0.16)"
BAD = "rgba(255,82,82,0.12)"
PANEL = "#cdd3dc"


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _txt(x: float, y: float, s: str, size: float = 14, color: str = INK, anchor: str = "start", weight: str = "normal") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
        f'text-anchor="{anchor}" font-weight="{weight}" '
        f'font-family="Segoe UI, Hiragino Sans, Meiryo, sans-serif">{_esc(s)}</text>'
    )


def _line(x1: float, y1: float, x2: float, y2: float, color: str = INK, w: float = 1.5, dash: str = "") -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{w}"{d}/>'


def _arrow(x1: float, y1: float, x2: float, y2: float, color: str = INK, w: float = 2.0, dash: str = "") -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" '
        f'stroke-width="{w}" marker-end="url(#arrow)"{d}/>'
    )


def _camera(cx: float, cy: float, angle_deg: float, color: str = CAM, scale: float = 1.0) -> str:
    """カメラのアイコン（本体＋レンズ）を (cx,cy) 中心・angle方向に向けて描く。"""
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    bw, bh, lens = 26 * scale, 18 * scale, 7 * scale

    def rot(dx: float, dy: float) -> tuple[float, float]:
        return cx + dx * ca - dy * sa, cy + dx * sa + dy * ca

    # 本体の四隅（ローカル: x が向き）
    corners = [(-bw / 2, -bh / 2), (bw / 2, -bh / 2), (bw / 2, bh / 2), (-bw / 2, bh / 2)]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (rot(dx, dy) for dx, dy in corners))
    # レンズ（前方の小円）
    lx, ly = rot(bw / 2 + lens * 0.4, 0)
    return (
        f'<polygon points="{pts}" fill="{color}"/>'
        f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="{lens:.1f}" fill="{color}"/>'
    )


def _top_view(ox: float, oy: float) -> str:
    """上面図（真上から）。被写体は下、カメラ2台は上で前方に開いて配置。"""
    el: list[str] = []
    # 描画領域
    cx = ox + 225  # 中心X
    subj = (cx, oy + 360)  # 被写体
    camL = (cx - 95, oy + 120)
    camR = (cx + 95, oy + 120)

    # 良い三角測量ゾーン（被写体とカメラ2台で囲む前方領域）
    el.append(
        f'<polygon points="{subj[0]:.1f},{subj[1]:.1f} {camL[0]:.1f},{camL[1]:.1f} '
        f'{camR[0]:.1f},{camR[1]:.1f}" fill="{GOOD}"/>'
    )
    # 背面の死角（被写体の後ろ＝下側）
    el.append(
        f'<path d="M {subj[0] - 70:.1f} {subj[1]:.1f} '
        f'A 70 70 0 0 0 {subj[0] + 70:.1f} {subj[1]:.1f} Z" fill="{BAD}"/>'
    )
    el.append(_txt(subj[0], subj[1] + 52, "背面 = 死角", 12, "#c62828", "middle"))
    el.append(_txt(subj[0], subj[1] + 68, "(2眼の弱点・360°回転が苦手)", 11, "#c62828", "middle"))

    # 視線（カメラ→被写体）
    for cam in (camL, camR):
        el.append(_line(cam[0], cam[1], subj[0], subj[1], CAM, 1.4, "5 4"))

    # 距離（カメラ列→被写体）。パネル右寄りの縦目盛りで示す。
    distx = ox + 435
    el.append(_arrow(distx, camL[1], distx, subj[1], SUB, 1.4))
    el.append(_arrow(distx, subj[1], distx, camL[1], SUB, 1.4))
    el.append(_txt(distx - 8, (camL[1] + subj[1]) / 2, "約2.5〜3m", 12, SUB, "end"))

    # ベースライン（カメラ間隔）
    el.append(_arrow(camL[0], camL[1] - 34, camR[0], camL[1] - 34, SUB, 1.4))
    el.append(_arrow(camR[0], camL[1] - 34, camL[0], camL[1] - 34, SUB, 1.4))
    el.append(_txt((camL[0] + camR[0]) / 2, camL[1] - 40, "間隔 約1m", 12, SUB, "middle"))

    # 視差角ラベル（被写体での開き角）
    el.append(_txt(subj[0], subj[1] - 60, "視差 約50〜60°", 12, "#2e7d32", "middle", "bold"))

    # 被写体（正面は上＝カメラ向き）
    el.append(f'<circle cx="{subj[0]:.1f}" cy="{subj[1]:.1f}" r="16" fill="{SUBJ}"/>')
    el.append(_arrow(subj[0], subj[1] - 16, subj[0], subj[1] - 44, SUBJ, 2.2))
    el.append(_txt(subj[0] + 22, subj[1] + 4, "被写体（正面↑）", 12, INK))

    # カメラ
    el.append(_camera(camL[0], camL[1], 60))  # 右下（被写体）を向く
    el.append(_camera(camR[0], camR[1], 120))
    el.append(_txt(camL[0] - 30, camL[1] - 10, "左カメラ", 12, CAM, "middle"))
    el.append(_txt(camR[0] + 30, camR[1] - 10, "右カメラ", 12, CAM, "middle"))

    el.append(_txt(ox + 14, oy + 24, "上面図（真上から見た配置）", 15, INK, "start", "bold"))
    return "".join(el)


def _side_view(ox: float, oy: float) -> str:
    """側面図（横から）。レンズは胸〜腰の高さで水平。下向き（俯角）は前傾の原因。"""
    el: list[str] = []
    ground = oy + 420
    el.append(_line(ox + 20, ground, ox + 430, ground, INK, 2))
    el.append(_txt(ox + 422, ground + 16, "床", 12, SUB, "end"))

    # 被写体（棒人間）
    sx = ox + 340
    el.append(_line(sx, ground, sx, ground - 150, SUBJ, 4))  # 胴
    el.append(f'<circle cx="{sx:.1f}" cy="{ground - 168:.1f}" r="14" fill="{SUBJ}"/>')  # 頭
    el.append(_line(sx, ground - 120, sx - 26, ground - 90, SUBJ, 3))  # 腕
    el.append(_line(sx, ground - 120, sx + 26, ground - 90, SUBJ, 3))
    el.append(_line(sx, ground, sx - 18, ground, SUBJ, 3))  # 足
    el.append(_txt(sx + 24, ground - 150, "被写体", 12, INK))

    # 良いカメラ（水平・胸〜腰の高さ）
    chest = ground - 105
    camx = ox + 90
    el.append(_camera(camx, chest, 0))  # 水平に右（被写体）を向く
    el.append(_arrow(camx + 16, chest, sx - 20, chest, CAM, 1.6, "5 4"))  # 光軸（水平）
    el.append(_txt(camx, chest - 24, "✓ レンズは水平", 13, "#2e7d32", "middle", "bold"))
    # 高さ注記
    el.append(_line(camx, chest, camx, ground, SUB, 1.2, "4 4"))
    el.append(_txt(camx + 8, (chest + ground) / 2, "胸〜腰の高さ", 11, SUB, "start"))
    el.append(_txt(camx + 8, (chest + ground) / 2 + 14, "(約1.0〜1.2m)", 11, SUB, "start"))

    # 悪い例（下向き＝俯角）
    badx = ox + 110
    bady = oy + 70
    el.append(_camera(badx, bady, 28, "#b0bec5", 0.85))  # 下向き
    el.append(_arrow(badx + 14, bady + 8, badx + 70, bady + 38, "#c62828", 1.4, "5 4"))
    el.append(_txt(badx + 30, bady - 14, "✗ 下向き（俯角）はNG", 12, "#c62828", "middle", "bold"))
    el.append(_txt(badx + 78, bady + 30, "直立が前傾して出力される原因", 11, "#c62828"))

    el.append(_txt(ox + 14, oy + 24, "側面図（横から見た高さと向き）", 15, INK, "start", "bold"))
    return "".join(el)


def build_svg() -> str:
    defs = (
        '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" '
        'orient="auto" markerUnits="strokeWidth">'
        '<path d="M0,0 L6,3 L0,6 Z" fill="#5b6472"/></marker></defs>'
    )
    # パネル枠
    panels = (
        f'<rect x="20" y="44" width="470" height="496" rx="10" fill="white" stroke="{PANEL}"/>'
        f'<rect x="510" y="44" width="450" height="496" rx="10" fill="white" stroke="{PANEL}"/>'
    )
    title = _txt(W / 2, 28, "カメラ推奨設置位置 — DualCam MoCap", 18, INK, "middle", "bold")
    body = _top_view(20, 44) + _side_view(510, 44)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
        f'viewBox="0 0 {W:.0f} {H:.0f}">'
        f'<rect width="{W:.0f}" height="{H:.0f}" fill="white"/>'
        f"{defs}{panels}{title}{body}</svg>"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="カメラ推奨設置位置の図(SVG)生成")
    ap.add_argument("--out", default="docs/camera_layout.svg")
    ap.add_argument(
        "--public",
        default="frontend/public/camera_layout.svg",
        help="UIが /camera_layout.svg で参照する配信用コピー（空文字でスキップ）",
    )
    args = ap.parse_args()

    svg = build_svg()
    for target in (args.out, args.public):
        if not target:
            continue
        out = Path(target)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(svg, encoding="utf-8")
        print(f"[OK] {out} を生成")


if __name__ == "__main__":
    main()
