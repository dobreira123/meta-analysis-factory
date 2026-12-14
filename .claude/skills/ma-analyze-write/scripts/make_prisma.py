#!/usr/bin/env python3
"""
Draw a PRISMA 2020-style flow diagram (PNG 300 dpi + SVG) from a JSON file of counts, so the figure always
matches the numbers reported in the Method section.

JSON format (each step = one main box on the left; "side" = exclusion boxes on the right; "stage" = the
coloured label on the far left, written on the first step of each stage):
{
  "steps": [
    {"stage": "Identification", "main": "Records identified (OpenAlex)\\n(n = 1,759)", "side": ["Duplicates removed (n = 5)"]},
    {"stage": "Screening", "main": "Records screened\\n(n = 1,754)", "side": ["Excluded (n = 442)", "Maybe, not assessed (n = 238)"]},
    {"main": "Reports sought for retrieval\\n(n = 1,074)", "side": ["Not retrieved (n = 655)"]},
    {"stage": "Included", "main": "Studies included in the main analysis\\n(k = 176)", "bold": true}
  ]
}
Write the counts from your own outputs (PRISMA counts from screening, download report, analysis input);
never type numbers that are not in an output file.

Example:
  python <SKILL_DIR>/scripts/make_prisma.py --spec outputs/prisma.json --out outputs/figures/prisma
"""
import argparse
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

INK = "#1f1f1f"


def setup_fonts():
    """Times New Roman for Latin; the first CJK font found for Chinese (known paths first, then any installed CJK font)."""
    fams = ["Times New Roman"]
    for path in ["C:/Windows/Fonts/kaiu.ttf", "C:/Windows/Fonts/msjh.ttc",
                 "/System/Library/Fonts/PingFang.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]:
        if os.path.exists(path):
            try:
                font_manager.fontManager.addfont(path)
                fams.append(font_manager.FontProperties(fname=path).get_name())
                break
            except Exception:  # noqa: BLE001
                pass
    if len(fams) == 1:
        hints = ("CJK", "Noto Sans TC", "Noto Serif TC", "Source Han", "WenQuanYi", "Heiti", "Hiragino", "Microsoft JhengHei",
                 "DFKai", "PMingLiU", "SimSun", "SimHei", "AR PL")
        cjk = sorted({f.name for f in font_manager.fontManager.ttflist if any(h.lower() in f.name.lower() for h in hints)})
        if cjk:
            fams.append(cjk[0])
        else:
            print("NOTE: no CJK font found; Chinese labels may show as boxes. Install e.g. Noto Sans CJK TC.")
    plt.rcParams["font.family"] = fams + ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def height(text, base=0.42, per_line=0.38):
    return base + per_line * (text.count("\n") + 1)


def main():
    ap = argparse.ArgumentParser(description="PRISMA flow diagram from a JSON count specification.")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True, help="Output path without extension (writes .png and .svg)")
    ap.add_argument("--fontsize", type=float, default=8.5)
    args = ap.parse_args()
    setup_fonts()
    steps = json.load(open(args.spec, encoding="utf-8"))["steps"]

    W_MAIN, W_SIDE, X_MAIN, X_SIDE, GAP = 5.3, 4.8, 3.0, 9.1, 0.55
    # layout from top to bottom: each step's row height = max(main box, stacked side boxes)
    rows = []
    y = 0.0
    for s in steps:
        hm = height(s["main"])
        hs = [height(t) for t in s.get("side", [])]
        row_h = max(hm, sum(hs) + 0.25 * max(0, len(hs) - 1))
        rows.append((y - row_h / 2, hm, hs, row_h))
        y -= row_h + GAP
    total = -y
    fig, ax = plt.subplots(figsize=(6.3, max(3.0, total * 0.62)))

    def box(x, yc, w, h, text, bold=False):
        ax.add_patch(FancyBboxPatch((x - w / 2, yc - h / 2), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                    fc="white", ec=INK, lw=0.9))
        ax.text(x, yc, text, ha="center", va="center", fontsize=args.fontsize, color=INK,
                weight="bold" if bold else "normal", linespacing=1.35)

    def arrow(p, q):
        ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=10, lw=1.0, color=INK))

    centers = []
    for s, (yc, hm, hs, row_h) in zip(steps, rows):
        box(X_MAIN, yc, W_MAIN, hm, s["main"], s.get("bold", False))
        centers.append((yc, hm))
        if hs:
            ys = yc + (sum(hs) + 0.25 * (len(hs) - 1)) / 2
            for t, h in zip(s["side"], hs):
                cy = ys - h / 2
                box(X_SIDE, cy, W_SIDE, h, t)
                arrow((X_MAIN + W_MAIN / 2 + 0.03, yc if len(hs) == 1 else cy), (X_SIDE - W_SIDE / 2 - 0.03, cy))
                ys -= h + 0.25
    for (y1, h1), (y2, h2) in zip(centers, centers[1:]):
        arrow((X_MAIN, y1 - h1 / 2 - 0.03), (X_MAIN, y2 + h2 / 2 + 0.03))

    # stage labels: span from the first step of a stage to the step before the next stage
    starts = [i for i, s in enumerate(steps) if s.get("stage")]
    for j, i in enumerate(starts):
        end = (starts[j + 1] - 1) if j + 1 < len(starts) else len(steps) - 1
        top = rows[i][0] + rows[i][3] / 2
        bot = rows[end][0] - rows[end][3] / 2
        label = steps[i]["stage"]
        fs = args.fontsize + 1
        # rotated label length in data units (about 0.075 per point of font size per Latin char, double for CJK)
        need = sum(2 if ord(ch) > 0x2E80 else 1 for ch in label) * fs * 0.0105 + 0.3
        room = (top - bot) + GAP - 0.1  # the bar may grow into the gaps above and below
        if need > room:
            fs = max(6.0, fs * room / need)
            need = sum(2 if ord(ch) > 0x2E80 else 1 for ch in label) * fs * 0.0105 + 0.3
        mid = (top + bot) / 2
        top, bot = max(top, mid + need / 2), min(bot, mid - need / 2)
        ax.add_patch(FancyBboxPatch((-0.9, bot), 0.55, top - bot, boxstyle="round,pad=0.02", fc="#dbe5f1", ec="none"))
        ax.text(-0.62, mid, label, rotation=90, ha="center", va="center", fontsize=fs, weight="bold")

    fig.subplots_adjust(0, 0, 1, 1)
    ax.set_xlim(-1.0, X_SIDE + W_SIDE / 2 + 0.1)
    ax.set_ylim(-total - 0.1, rows[0][3] / 2 + 0.2)
    ax.set_aspect("equal")
    ax.axis("off")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    fig.savefig(args.out + ".png", dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(args.out + ".svg", bbox_inches="tight", facecolor="white")
    print(f"Saved {args.out}.png and .svg")


if __name__ == "__main__":
    main()
