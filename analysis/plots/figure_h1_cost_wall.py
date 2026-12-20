#!/usr/bin/env python3
"""
Figure (H1): host-core cost per simulated second (execution + barrier wait) and wall-clock time per run, Web Search |
Data Caching. The context switches (<0.006% of the cost) are not drawn.
"""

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
POSTER_COLOURS = {"ink": "#1a1d3b", "muted": "#5b6275"}

SIZES = {
    "poster": dict(bar_w=0.50, tick=11, xtick=10.5, label=12.5, annot=11, title=14, title_pad=10, labelpad=8,
                   rlabelpad=10, xpad=6, ypad=5, spine_w=1.5, rspine_w=1.8, grid_w=0.9, linespacing=1.15,
                   case_w=6.2, line_w=3.2, marker_s=140, marker_edge=2.4, note=11.5),
    "report": dict(bar_w=0.50, tick=7, xtick=7, label=8, annot=7, title=8, title_pad=3, labelpad=3,
                   rlabelpad=6, xpad=2, ypad=2, spine_w=0.6, rspine_w=0.8, linespacing=1.05,
                   case_w=2.0, line_w=1.0, marker_s=16, marker_edge=0.6, note=7, wall_dy=5,
                   width="page", height=2.65),
}


def read_workload(path: str, configs: list[str], name: str) -> pd.DataFrame:
    p = Path(path)
    if not p.is_file():
        sys.exit(f"{p} not found: run analysis/make_report.sh --runs <list>.csv --workload {'dc' if name == 'Data Caching' else 'ws'} first")
    d = pd.read_csv(p).set_index("config")
    missing = [c for c in configs if c not in d.index]
    if missing:
        sys.exit(f"{name}: configuration {missing} not in {p} (it has: {', '.join(d.index)})")
    d = d.loc[configs].copy()
    d["barrier_pct"] = d["barrier_pct"].fillna(0.0)
    d["ctx_switch_pct"] = d["ctx_switch_pct"].fillna(0.0)
    d["exec_cost"] = d["cost"] * (100.0 - d["barrier_pct"] - d["ctx_switch_pct"]) / 100.0
    d["barrier_cost"] = d["cost"] * d["barrier_pct"] / 100.0
    return d


def draw_panel(ax, d: pd.DataFrame, title: str, wall_unit: str,
               cost_ylim: float, cost_yticks: list[float], cost_fmt,
               wall_ylim: float, wall_yticks: list[float], wall_fmt,
               show_left_label: bool, show_right_label: bool, st: sty.Style,
               auto_ylim: bool = False) -> None:
    z = SIZES[st.name]
    x = np.arange(len(d))
    label_map = sty.CONFIG_LABELS[st.name]
    xlabels = [label_map.get(c, c) for c in d.index]

    exec_vals = d["exec_cost"].values
    barr_vals = d["barrier_cost"].values
    tot_vals = d["cost"].values
    gains = d["gain"].values

    scale = 3600.0 if wall_unit == "h" else 60.0
    wall_vals = d["wall_s"].values / scale
    wall_sds = d["wall_sd"].values / scale

    if st.grid:
        ax.yaxis.grid(True, color=st.grid, linewidth=z["grid_w"], zorder=0)
    ax.set_axisbelow(True)

    bar_w = z["bar_w"]
    ax.bar(x, exec_vals, width=bar_w, color=st.execution, zorder=2, label="Execution", **st.bar_edge)
    ax.bar(x, barr_vals, bottom=exec_vals, width=bar_w, color=st.barrier, zorder=2, label="Barrier wait",
           **st.bar_edge)

    ax.set_ylim(0, cost_ylim)
    ax.set_yticks(cost_yticks)
    ax.set_yticklabels([cost_fmt(v) for v in cost_yticks], fontsize=z["tick"], color=st.muted)
    ax.set_xlim(-0.55, len(d) - 0.45)
    ax.set_xticks(x)
    ax.set_xticklabels(xlabels, fontsize=z["xtick"], fontweight=st.bold, color=st.ink, linespacing=z["linespacing"])
    ax.tick_params(axis="x", length=0, pad=z["xpad"])
    ax.tick_params(axis="y", length=0, pad=z["ypad"])

    sty.style_spines(ax, st, z["spine_w"])

    if show_left_label:
        ylabel = "Cost per simulated s  (core-s/sim-s)" if st.poster else "Cost (core\u00b7s / simulated s)"
        ax.set_ylabel(ylabel, fontsize=z["label"], fontweight=st.bold,
                      color=st.ink, labelpad=z["labelpad"])

    right_text = st.wall if st.poster else st.ink
    ax2 = ax.twinx()
    ax2.set_ylim(0, wall_ylim)
    ax2.set_yticks(wall_yticks)
    ax2.set_yticklabels([wall_fmt(v) for v in wall_yticks], fontsize=z["tick"], color=right_text)
    ax2.tick_params(axis="y", length=0, pad=z["ypad"])
    ax2.spines["top"].set_visible(False)
    ax2.spines["left"].set_visible(False)
    ax2.spines["bottom"].set_visible(False)
    ax2.spines["right"].set_color(st.wall)
    ax2.spines["right"].set_linewidth(z["rspine_w"])

    if show_right_label:
        ax2.set_ylabel("Wall-clock time per run (min)", fontsize=z["label"], fontweight=st.bold,
                       color=right_text, labelpad=z["rlabelpad"], rotation=270, va="bottom")

    ax2.plot(x, wall_vals, color="white", linewidth=z["case_w"], zorder=4, solid_capstyle="round",
             solid_joinstyle="round")
    ax2.plot(x, wall_vals, color=st.wall, linewidth=z["line_w"], zorder=5, solid_capstyle="round",
             solid_joinstyle="round")
    ax2.scatter(x, wall_vals, s=z["marker_s"], facecolor=st.wall, edgecolor="white", linewidth=z["marker_edge"],
                zorder=6)

    for xi, tot, g in zip(x, tot_vals, gains):
        lbl = ("1.0\u00d7" if xi == 0 else f"{g:.1f}\u00d7") if st.poster else f"{g:.2f}\u00d7"
        ax.text(xi, tot + cost_ylim * 0.022, lbl, ha="center", va="bottom",
                fontsize=z["annot"], fontweight=st.bold, color=st.ink, zorder=3)

    for xi, wv, tot in zip(x, wall_vals, tot_vals):
        w_str = f"{wv:.0f}"
        dx, on_bar = 0.0, False
        if title == "Web Search":
            if xi == 0:
                dy, va, ha, on_bar = -23.0, "top", "center", True
            elif xi == 2:
                dy, va, ha = -23.0, "top", "center"
            else:
                dy, va, ha = 21.0, "bottom", "center"
        else:
            if xi == 0:
                dy, va, ha, on_bar = -5.2, "top", "center", True
            elif auto_ylim and xi == 1:
                dy, va, ha, on_bar = -5.5, "top", "center", True
            else:
                dy, va, ha = 4.2, "bottom", "center"

        if st.poster:
            kw = dict(ha=ha, va=va, fontsize=z["annot"], fontweight=st.bold, color=st.wall, zorder=7)
            if on_bar:
                kw["bbox"] = dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor="none", alpha=0.95)
            ax2.text(xi + dx, wv + dy, w_str, **kw)
        else:
            # Report labels use plain black text. When the marker sits on a bar,
            # place its label beside the bar so it remains readable on white paper.
            label_height = wv / wall_ylim * cost_ylim
            if label_height <= tot + cost_ylim * 0.04:
                side = -1 if xi == len(x) - 1 else 1
                ax2.annotate(f"{w_str} min", (xi + side * bar_w / 2, wv),
                             xytext=(side * 3, -3), textcoords="offset points",
                             ha="right" if side < 0 else "left", va="top",
                             fontsize=z["annot"], color=st.ink, zorder=7)
            else:
                off = z["wall_dy"] if dy > 0 else -z["wall_dy"]
                ax2.annotate(f"{w_str} min", (xi, wv), xytext=(0, off),
                             textcoords="offset points", ha=ha, va=va,
                             fontsize=z["annot"], color=st.ink, zorder=7)

    ax.set_title(title, fontsize=z["title"], fontweight=st.bold, color=st.ink, pad=z["title_pad"])


def legend_handles(st: sty.Style, marker_size: float, marker_edge: float, line_w: float) -> list:
    return [
        sty.patch(st.execution, "Execution cost" if st.poster else "Non-barrier", st),
        sty.patch(st.barrier, "Barrier-wait cost" if st.poster else "Barrier wait", st),
        Line2D([0], [0], color=st.wall, lw=line_w, marker="o", markersize=marker_size,
               markerfacecolor=st.wall, markeredgecolor="white", markeredgewidth=marker_edge,
               label="Wall-clock time per run"),
    ]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_runs(ap, required=False)
    ap.add_argument("--ws", help="cost.csv of ws (default analysis-results/<name of --runs>/ws/4c/cost.csv)")
    ap.add_argument("--dc", help="cost.csv of dc (default analysis-results/<name of --runs>/dc/4c/cost.csv)")
    ap.add_argument("--workload", choices=("both", "ws", "dc"), default="both")
    ap.add_argument("--configs", nargs="+", default=["8:8", "8:4", "8:2"])
    ap.add_argument("--out", help="output folder (default analysis-results/<name of --runs>)")
    ap.add_argument("--name", help="file name without extension (default f8_h1_cost_wall)")
    sty.add_style_args(ap)
    ap.add_argument("--outline-text", action="store_true", help="poster: text as paths in the SVG")
    ap.add_argument("--px-width", type=int, default=1873, help="poster: exact target width in px (default 1873)")
    ap.add_argument("--px-height", type=int, default=860, help="poster: exact target height in px (default 860)")
    ap.add_argument("--legend-px-height", type=int, default=65, help="poster: exact legend SVG height in px (default 65)")
    ap.add_argument("--dpi", type=int, default=200, help="poster: design DPI (figsize = px / dpi; default 200 -> 10.0 x 4.59 in)")
    ap.add_argument("--auto-ylim", action="store_true", help="scale the Y axes to the data instead of the fixed limits")
    args = ap.parse_args()
    args.ws = default_path(ap, args, args.ws, "ws", "cost.csv")
    args.dc = default_path(ap, args, args.dc, "dc", "cost.csv")
    args.out = default_path(ap, args, args.out, None, sty.default_out(args))

    st = sty.get_style(args.style, **POSTER_COLOURS)
    z = SIZES[st.name]
    sty.apply_rc(st, args.font, args.outline_text)

    panels = []
    if args.workload in ("both", "ws"):
        ws_d = read_workload(args.ws, args.configs, "Web Search")
        if args.auto_ylim and ws_d["cost"].max() < 16000:
            panels.append(("Web Search", ws_d,
                           "m", 16000, [0, 5000, 10000, 15000], lambda v: f"{int(v/1000)}k" if v else "0",
                           225, [0, 50, 100, 150, 200], lambda v: f"{int(v)}"))
        else:
            panels.append(("Web Search", ws_d,
                           "m", 27000, [0, 10000, 20000], lambda v: f"{int(v/1000)}k" if v else "0",
                           315, [0, 100, 200, 300], lambda v: f"{int(v)}"))
    if args.workload in ("both", "dc"):
        dc_d = read_workload(args.dc, args.configs, "Data Caching")
        if args.auto_ylim and dc_d["cost"].max() < 3600:
            panels.append(("Data Caching", dc_d,
                           "m", 3800, [0, 1000, 2000, 3000], lambda v: f"{int(v/1000)}k" if v else "0",
                           72, [0, 20, 40, 60], lambda v: f"{int(v)}"))
        else:
            panels.append(("Data Caching", dc_d,
                           "m", 5100, [0, 2000, 4000], lambda v: f"{int(v/1000)}k" if v else "0",
                           65, [0, 20, 40, 60], lambda v: f"{int(v)}"))

    px = (args.px_width, args.px_height)
    fig, axes = sty.new_figure(st, len(panels), px=px, dpi=args.dpi,
                               size=sty.report_figsize(args, z.get("width"), z.get("height")))

    rows = []
    for idx, (ax, spec) in enumerate(zip(axes, panels)):
        name, d, unit, cylim, cyt, cfmt, wylim, wyt, wfmt = spec
        if not st.poster:
            # Include the tiny switch component in the non-barrier cost, so the
            # report's stacked bars add up to the full measured allocation cost.
            d["exec_cost"] = d["cost"] - d["barrier_cost"]
        draw_panel(
            ax, d, name, unit, cylim, cyt, cfmt, wylim, wyt, wfmt,
            show_left_label=(idx == 0),
            show_right_label=(idx == len(panels) - 1),
            st=st,
            auto_ylim=args.auto_ylim,
        )
        for cfg, r in d.iterrows():
            rows.append({
                "workload": name, "config": cfg, "runs": int(r["n"]),
                "host_cores": int(r["host_cores"]),
                "cost": round(r["cost"], 1),
                "exec_cost": round(r["exec_cost"], 1),
                "barrier_cost": round(r["barrier_cost"], 1),
                "gain": round(r["gain"], 2),
                "wall_s": round(r["wall_s"]),
            })

    note = "8 target cores on 8, 4, or 2 host cores  (cost gain over 8:8 above bars)"
    if st.poster:
        # fixed margins: bbox_inches="tight" would change the size in px
        fig.subplots_adjust(left=0.095, right=0.915, top=0.90, bottom=0.20, wspace=0.30)
        fig.text(0.505, 0.048, note, ha="center", va="top", fontsize=z["note"], color=st.muted)
    else:
        sty.report_legend(fig, legend_handles(st, 4, z["marker_edge"], z["line_w"]))

    out = sty.out_dir(args.out)
    sty.save_data(out, {f"{w}_cost.csv": p for w, p in (("ws", args.ws), ("dc", args.dc))
                        if args.workload in ("both", w)})
    stem = args.name or ("f8_h1_cost_wall" if args.workload == "both" else f"f8_h1_cost_wall_{args.workload}")
    sty.save(fig, out, stem, st, dpi=args.dpi, px=px)
    if st.poster:
        sty.save_poster_legend(out, stem, legend_handles(st, 8.5, 1.8, 3.2), st, args.font, args.outline_text,
                               args.legend_px_height, (8.6, 0.55), ncol=3, columnspacing=2.0, handletextpad=0.6)

    t = pd.DataFrame(rows)
    t.to_csv(out / f"{stem}.csv", index=False)
    print(t.to_string(index=False))
    print(f"Wrote {out / stem}." + ", .".join(st.formats) + ", .csv" + (f" and {stem}_legend.*" if st.poster else ""))


if __name__ == "__main__":
    main()
