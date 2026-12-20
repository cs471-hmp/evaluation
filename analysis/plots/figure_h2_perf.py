#!/usr/bin/env python3
"""Figure (H2): host cache misses and HITM transfers relative to 8:8, Web Search | Data Caching."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # analysis/, for report_common

import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D

import style as sty
from report_common import add_runs, default_path

# Poster colours of this figure only
POSTER_COLOURS = {"spine": "#4A5A70"}

METRICS = [
    ("l1d.replacement [cpu]", "L1D misses"),
    ("l2_rqsts.miss [cpu]", "L2 misses"),
    ("longest_lat_cache.miss [cpu]", "LLC misses"),
    ("all_hitm", "HITM transfers"),
]

# column, label, colour role of the Style
SERIES = [
    ("8:4_ratio", "Mixed 8:4 (S+C)", "mixed84"),
    ("8:4-packed_ratio", "Same Role 8:4", "same84"),
    ("8:2_ratio", "Balanced 8:2 (2S+2C)", "bal82"),
]

SIZES = {
    "poster": dict(bar_w=0.24, gap=0.035, base_w=1.4, annot=7.6, tick=10, ylabel=11.5, xtick=9.1, title=14,
                   title_pad=10, labelpad=8, xpad=8, ypad=5, spine_w=1.5, grid_w=0.9),
    "report": dict(bar_w=0.24, gap=0.035, base_w=0.8, annot=6, tick=7, ylabel=8, xtick=7, title=8,
                   title_pad=3, labelpad=3, xpad=3, ypad=2, spine_w=0.6, width="page", height=2.2),
}


def read_perf(path: str, name: str) -> pd.DataFrame:
    p = Path(path)
    if not p.is_file():
        sys.exit(
            f"{p} not found: run analysis/make_report.sh{' --workload dc' if name == 'Data Caching' else ''} first"
        )
    d = pd.read_csv(p).set_index("event")
    events = [ev for ev, _ in METRICS]
    missing = [ev for ev in events if ev not in d.index]
    if missing:
        sys.exit(f"{name}: missing events {missing} in {p}")
    return d.loc[events].copy()


def draw_panel(
    ax, d: pd.DataFrame, title: str, show_left_label: bool, st: sty.Style, ylim: float = 1.42
) -> None:
    z = SIZES[st.name]
    n_groups = len(METRICS)
    x = np.arange(n_groups)
    bar_w = z["bar_w"]
    gap = z["gap"]
    offsets = [-(bar_w + gap), 0.0, +(bar_w + gap)]

    if st.grid:
        ax.yaxis.grid(True, color=st.grid, linewidth=z["grid_w"], zorder=0)
    ax.set_axisbelow(True)

    ax.axhline(1.0, color=st.muted, linestyle="--", linewidth=z["base_w"], alpha=0.85, zorder=2)

    for s_idx, ((col, _, role), dx) in enumerate(zip(SERIES, offsets)):
        vals = d[col].values
        ax.bar(x + dx, vals, width=bar_w, color=getattr(st, role), zorder=3, **st.bar_edge)

        nudge = -0.005 if s_idx == 1 else (0.045 if s_idx == 2 else 0.0)
        for xi, v in zip(x, vals):
            pct = round((v - 1.0) * 100)
            if pct <= -50:
                ax.text(
                    xi + dx + nudge,
                    v + 0.038,
                    f"−{abs(pct)}%",
                    ha="center",
                    va="bottom",
                    fontsize=z["annot"],
                    fontweight=st.bold,
                    color=st.ink,
                    zorder=5,
                )

    ax.set_ylim(0, ylim)
    top_tick = int(ylim * 5) / 5.0
    yticks = [round(i * 0.2, 1) for i in range(int(round(top_tick / 0.2)) + 1)]
    ax.set_yticks(yticks)
    if show_left_label:
        ax.set_yticklabels([f"{v:.1f}×" for v in yticks], fontsize=z["tick"], color=st.muted)
        ax.set_ylabel(
            "Host events relative to 8:8",
            fontsize=z["ylabel"],
            fontweight=st.bold,
            color=st.ink,
            labelpad=z["labelpad"],
        )
    else:
        ax.set_yticklabels([])

    ax.set_xlim(-0.55, n_groups - 0.45)
    ax.set_xticks(x)
    ax.set_xticklabels(
        [lbl for _, lbl in METRICS], fontsize=z["xtick"], fontweight=st.bold, color=st.ink
    )
    ax.tick_params(axis="x", length=0, pad=z["xpad"])
    ax.tick_params(axis="y", length=0, pad=z["ypad"])

    sty.style_spines(ax, st, z["spine_w"])

    ax.set_title(title, fontsize=z["title"], fontweight=st.bold, color=st.ink, pad=z["title_pad"])


def legend_handles(st: sty.Style, base_w: float) -> list:
    return [
        *(sty.patch(getattr(st, role), label, st) for _, label, role in SERIES),
        Line2D([0], [0], color=st.muted, lw=base_w, linestyle="--", label="8:8 baseline"),
    ]


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_runs(ap, required=False)
    ap.add_argument("--ws", help="perf.csv of ws (default analysis-results/<name of --runs>/ws/4c/perf.csv)")
    ap.add_argument("--dc", help="perf.csv of dc (default analysis-results/<name of --runs>/dc/4c/perf.csv)")
    ap.add_argument("--out", help="output folder (default analysis-results/<name of --runs>)")
    ap.add_argument("--name", help="file name without extension (default f10_h2_perf)")
    sty.add_style_args(ap)
    ap.add_argument("--outline-text", action="store_true", help="poster: text as paths in the SVG")
    ap.add_argument("--px-width", type=float, default=2160, help="poster: width in px")
    ap.add_argument("--px-height", type=float, default=936.5, help="poster: height in px")
    ap.add_argument("--legend-px-height", type=int, default=65, help="poster: legend SVG height in px")
    ap.add_argument("--dpi", type=int, default=200, help="poster: design DPI")
    ap.add_argument("--ylim", type=float, default=1.42)
    args = ap.parse_args()
    args.ws = default_path(ap, args, args.ws, "ws", "perf.csv")
    args.dc = default_path(ap, args, args.dc, "dc", "perf.csv")
    args.out = default_path(ap, args, args.out, None, sty.default_out(args))

    st = sty.get_style(args.style, **POSTER_COLOURS)
    z = SIZES[st.name]
    sty.apply_rc(st, args.font, args.outline_text)

    ws = read_perf(args.ws, "Web Search")
    dc = read_perf(args.dc, "Data Caching")

    px = (args.px_width, args.px_height)
    fig, axes = sty.new_figure(st, 2, px=px, dpi=args.dpi,
                               size=sty.report_figsize(args, z.get("width"), z.get("height")))

    draw_panel(axes[0], ws, "Web Search", show_left_label=True, st=st, ylim=args.ylim)
    draw_panel(axes[1], dc, "Data Caching", show_left_label=False, st=st, ylim=args.ylim)

    if st.poster:
        fig.subplots_adjust(left=0.105, right=0.985, top=0.88, bottom=0.16, wspace=0.10)
    else:
        sty.report_legend(fig, legend_handles(st, z["base_w"]))

    out = sty.out_dir(args.out)
    sty.save_data(out, {"ws_perf.csv": args.ws, "dc_perf.csv": args.dc})
    stem = args.name or "f10_h2_perf"
    sty.save(fig, out, stem, st, dpi=args.dpi, px=px, svg_font="IBM Plex Sans")
    if st.poster:
        sty.save_poster_legend(out, stem, legend_handles(st, 1.8), st, args.font, args.outline_text,
                               args.legend_px_height, (11.0, 0.55), ncol=4, columnspacing=1.9, handletextpad=0.6)

    rows = []
    for name, df in (("Web Search", ws), ("Data Caching", dc)):
        for ev, lbl in METRICS:
            r = df.loc[ev]
            rows.append(
                {
                    "workload": name,
                    "metric": lbl,
                    "original_8_4": round(r["8:4_ratio"], 3),
                    "packed_8_4": round(r["8:4-packed_ratio"], 3),
                    "8_2": round(r["8:2_ratio"], 3),
                }
            )
    t = pd.DataFrame(rows)
    t.to_csv(out / f"{stem}.csv", index=False)
    print(t.to_string(index=False))
    print(f"Wrote {out / stem}." + ", .".join(st.formats) + ", .csv" + (f" and {stem}_legend.*" if st.poster else ""))


if __name__ == "__main__":
    main()
