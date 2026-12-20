#!/usr/bin/env python3
"""Figure (Our Insight): share of host-core time executing vs. waiting at the barrier, Web Search | Data Caching."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # analysis/, for report_common

import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd

import style as sty
from report_common import add_runs, default_path

SIZES = {
    "poster": dict(bar_w=0.56, pct=14.4, tick=11, ylabel=11.5, xtick=10, title=14, title_pad=10, labelpad=8,
                   xpad=6, ypad=5, spine_w=1.5, grid_w=0.9, linespacing=1.15),
    "report": dict(bar_w=0.6, pct=7, tick=7, ylabel=8, xtick=7, title=8, title_pad=3, labelpad=2,
                   xpad=2, ypad=2, spine_w=0.6, linespacing=1.05, width="column", height=2.2),
}


def read(path: str, configs: list[str], name: str) -> pd.DataFrame:
    p = Path(path)
    if not p.is_file():
        sys.exit(f"{p} not found: run analysis/make_report.sh{' --workload dc' if name == 'Data Caching' else ''} first")
    d = pd.read_csv(p).set_index("config")
    missing = [c for c in configs if c not in d.index]
    if missing:
        sys.exit(f"{name}: configuration {missing} not in {p} (it has: {', '.join(d.index)})")
    d = d.loc[configs]
    if d["barrier_pct"].isna().any():
        sys.exit(f"{name}: no barrier value for {list(d.index[d['barrier_pct'].isna()])} (needs a run with qstats)")
    return d


def draw_panel(ax, d: pd.DataFrame, title: str, show_left_label: bool, st: sty.Style) -> None:
    z = SIZES[st.name]
    labels = sty.CONFIG_LABELS[st.name]
    x = np.arange(len(d))
    xlabels = [labels.get(c, c) if st.poster else c for c in d.index]
    bar_w = z["bar_w"]

    if st.grid:
        ax.yaxis.grid(True, color=st.grid, linewidth=z["grid_w"], zorder=0)
    ax.set_axisbelow(True)

    for xi, (_, row) in zip(x, d.iterrows()):
        b = row["barrier_pct"]
        e = 100.0 - b
        ax.bar(xi, e, width=bar_w, color=st.execution, zorder=2, **st.bar_edge)
        ax.bar(xi, b, bottom=e, width=bar_w, color=st.barrier, zorder=2, **st.bar_edge)
        ax.text(xi, e + b / 2.0, f"{b:.0f}%", ha="center", va="center",
                fontsize=z["pct"], fontweight=st.bold, color=sty.text_on(st.barrier, st), zorder=4)
        ax.text(xi, e / 2.0, f"{e:.0f}%", ha="center", va="center",
                fontsize=z["pct"], fontweight=st.bold, color=sty.text_on(st.execution, st), zorder=4)

    ax.set_ylim(0, 102)
    ax.set_yticks([0, 50, 100])
    if show_left_label:
        ax.set_yticklabels(["0%", "50%", "100%"], fontsize=z["tick"], color=st.muted)
        ax.set_ylabel("% of aggregate host-core time", fontsize=z["ylabel"], fontweight=st.bold,
                      color=st.ink, labelpad=z["labelpad"])
    else:
        ax.set_yticklabels([])

    ax.set_xlim(-0.55, len(d) - 0.45)
    ax.set_xticks(x)
    ax.set_xticklabels(xlabels, fontsize=z["xtick"], fontweight=st.bold, color=st.ink, linespacing=z["linespacing"])
    ax.tick_params(axis="x", length=0, pad=z["xpad"])
    ax.tick_params(axis="y", length=0, pad=z["ypad"])

    sty.style_spines(ax, st, z["spine_w"])

    ax.set_title(title, fontsize=z["title"], fontweight=st.bold, color=st.ink, pad=z["title_pad"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_runs(ap, required=False)
    ap.add_argument("--ws", help="cost.csv of ws (default analysis-results/<name of --runs>/ws/4c/cost.csv)")
    ap.add_argument("--dc", help="cost.csv of dc (default analysis-results/<name of --runs>/dc/4c/cost.csv)")
    ap.add_argument("--configs", nargs="+", default=["8:8", "8:4", "8:2"])
    ap.add_argument("--out", help="output folder (default analysis-results/<name of --runs>)")
    ap.add_argument("--name", help="file name without extension (default f7_barrier_poster)")
    sty.add_style_args(ap)
    ap.add_argument("--outline-text", action="store_true", help="poster: text as paths in the SVG")
    ap.add_argument("--px-width", type=int, default=1931, help="poster: width in px")
    ap.add_argument("--px-height", type=int, default=973, help="poster: height in px")
    ap.add_argument("--dpi", type=int, default=200, help="poster: design DPI")
    args = ap.parse_args()
    args.ws = default_path(ap, args, args.ws, "ws", "cost.csv")
    args.dc = default_path(ap, args, args.dc, "dc", "cost.csv")
    args.out = default_path(ap, args, args.out, None, sty.default_out(args))

    st = sty.get_style(args.style)
    z = SIZES[st.name]
    sty.apply_rc(st, args.font, args.outline_text)

    groups, table = [], []
    for name, path in (("Web Search", args.ws), ("Data Caching", args.dc)):
        d = read(path, args.configs, name)
        groups.append((name, d))
        for cfg, r in d.iterrows():
            table.append({
                "workload": name, "config": cfg, "runs": int(r["n"]),
                "runs_with_barrier": int(r["n_barrier"]),
                "barrier_pct": round(r["barrier_pct"], 2),
                "gain": round(r["gain"], 3), "wall_s": round(r["wall_s"]),
                "ctx_switch_pct": round(r["ctx_switch_pct"], 2) if "ctx_switch_pct" in r else None,
            })

    px = (args.px_width, args.px_height)
    fig, axes = sty.new_figure(st, 2, px=px, dpi=args.dpi, size=sty.report_figsize(args, z.get("width"), z.get("height")))
    draw_panel(axes[0], groups[0][1], "Web Search", show_left_label=True, st=st)
    draw_panel(axes[1], groups[1][1], "Data Caching", show_left_label=False, st=st)

    if st.poster:
        fig.subplots_adjust(left=0.115, right=0.985, top=0.90, bottom=0.145, wspace=0.12)
    else:
        sty.report_legend(fig, [sty.patch(st.execution, "Non-barrier", st), sty.patch(st.barrier, "Barrier wait", st)])

    out = sty.out_dir(args.out)
    sty.save_data(out, {"ws_cost.csv": args.ws, "dc_cost.csv": args.dc})
    stem = args.name or "f7_barrier_poster"
    sty.save(fig, out, stem, st, dpi=args.dpi, px=px, svg_font="IBM Plex Sans")

    t = pd.DataFrame(table)
    t.to_csv(out / f"{stem}.csv", index=False)
    print(t.to_string(index=False))
    print(f"Wrote {out / stem}." + ", .".join(st.formats) + " and .csv")


if __name__ == "__main__":
    main()
