#!/usr/bin/env python3
"""
Figure (H3): ECDF of the server U-IPC of the checkpoints, Balanced 8:2 vs. sequential validation runs, Web Search |
Data Caching (either can be left out).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # analysis/, for report_common

import matplotlib

matplotlib.use("Agg")
import numpy as np
from matplotlib.lines import Line2D

import style as sty
from report_common import QFLEX  # noqa: E402

sys.path.insert(0, str(QFLEX))
from result import FREQ_GHZ, INTERVAL, load_sampling_unit  # noqa: E402

# Poster colours of this figure only
POSTER_COLOURS = {"spine": "#4A5A70"}

SIZES = {
    "poster": dict(lw_82=3.2, lw_seq=2.6, lw_mean=1.8, tick=11, xlabel=11.5, ylabel=12.5, title=14, title_pad=10,
                   labelpad=8, pad=6, spine_w=1.5, grid_w=0.9),
    "report": dict(lw_82=1.2, lw_seq=1.0, lw_mean=0.7, tick=7, xlabel=8, ylabel=8, title=8, title_pad=3,
                   labelpad=3, pad=2, spine_w=0.6, width="column", height=2.3),
}


def load_uipc(path: Path) -> np.ndarray:
    insns, _ = load_sampling_unit(str(path), 1, 2)
    return insns[:, [0, 1, 2, 3]].sum(axis=1) / (INTERVAL * 1 * FREQ_GHZ)


def style_ax(ax, st: sty.Style) -> None:
    z = SIZES[st.name]
    sty.style_spines(ax, st, z["spine_w"])
    ax.tick_params(colors=st.muted, labelsize=z["tick"], length=0, pad=z["pad"])
    if st.grid:
        ax.grid(True, axis="y", color=st.grid, linewidth=z["grid_w"], zorder=0)
    ax.set_axisbelow(True)


def legend_handles(st: sty.Style, lw_82: float, lw_seq: float, lw_mean: float) -> list:
    return [
        Line2D([0], [0], color=st.bal82, lw=lw_82, linestyle="-", label="Balanced 8:2 (2S+2C)"),
        Line2D([0], [0], color=st.seq, lw=lw_seq, linestyle="--", label="Sequential baseline"),
        Line2D([0], [0], color=st.seq, lw=lw_mean, linestyle=":", label="Distribution mean"),
    ]


def draw_ecdf(ws_data: tuple | None, dc_data: tuple | None, out: Path, args, st: sty.Style) -> None:
    z = SIZES[st.name]
    specs = []
    if ws_data is not None:
        specs.append(("Web Search", ws_data[0], ws_data[1], (0.0, 16.5), [0, 4, 8, 12, 16], "{:.0f}"))
    if dc_data is not None:
        specs.append(("Data Caching", dc_data[0], dc_data[1], (0.11, 0.305), [0.12, 0.16, 0.20, 0.24, 0.28], "{:.2f}"))
    px_width = args.px_width or (1873 if len(specs) == 2 else 1000)
    px = (px_width, args.px_height)
    fig, axes = sty.new_figure(st, len(specs), px=px, dpi=args.dpi,
                               size=sty.report_figsize(args, z.get("width"), z.get("height")), squeeze=False)

    xlabel = "Server U-IPC (sum across 4 server vCPUs)"
    for idx, (ax, (title, x82, xseq, xlim, xticks, xfmt)) in enumerate(zip(axes, specs)):
        for arr, col, ls, lw, zo in (
            (x82, st.bal82, "-", z["lw_82"], 3),
            (xseq, st.seq, "--", z["lw_seq"], 4),
        ):
            xs = np.sort(arr)
            ys = np.arange(1, len(xs) + 1) / len(xs)
            ax.step(xs, ys, where="post", color=col, linestyle=ls, linewidth=lw, zorder=zo)

        ax.axvline(float(x82.mean()), color=st.bal82, linestyle=":", linewidth=z["lw_mean"], alpha=0.9, zorder=2)
        ax.axvline(float(xseq.mean()), color=st.seq, linestyle=":", linewidth=z["lw_mean"], alpha=0.9, zorder=2)

        sep = " " if st.poster else "\n"
        ax.set_title(f"{title}{sep}({len(x82)} checkpoints)", fontsize=z["title"], fontweight=st.bold,
                     color=st.ink, pad=z["title_pad"])
        ax.set_xlim(*xlim)
        ax.set_xticks(xticks)
        ax.set_xticklabels([xfmt.format(v) for v in xticks])
        ax.set_ylim(0, 1.03)
        ax.set_yticks([0.0, 0.25, 0.50, 0.75, 1.0])
        ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"])
        if st.poster:
            ax.set_xlabel(xlabel, fontsize=z["xlabel"], fontweight=st.bold, color=st.ink, labelpad=z["labelpad"])
        if idx == 0:
            ylabel = "Cumulative fraction of checkpoints" if st.poster else "Cumulative fraction"
            ax.set_ylabel(ylabel, fontsize=z["ylabel"], fontweight=st.bold, color=st.ink, labelpad=z["labelpad"])
        style_ax(ax, st)

    if st.poster:
        if len(specs) == 2:
            fig.subplots_adjust(left=0.095, right=0.985, top=0.88, bottom=0.175, wspace=0.16)
        else:
            fig.subplots_adjust(left=0.165, right=0.975, top=0.88, bottom=0.175)
    else:
        fig.supxlabel(xlabel, fontsize=z["xlabel"], color=st.ink)
        sty.report_legend(fig, legend_handles(st, z["lw_82"], z["lw_seq"], z["lw_mean"]), ncol=2)
    stem = "f10_h3_ecdf"
    sty.save(fig, out, stem, st, dpi=args.dpi, px=px)
    if st.poster:
        sty.save_poster_legend(out, stem, legend_handles(st, 3.2, 2.6, 1.8), st, args.font, args.outline_text,
                               args.legend_px_height, (10.5, 0.55), ncol=3, columnspacing=2.0, handlelength=2.2)
        print(f"Wrote {out / stem}.svg ({px_width}x{args.px_height}px), .pdf, .png and {stem}_legend.svg "
              f"(height={args.legend_px_height}px)")
    else:
        print(f"Wrote {out / stem}." + ", .".join(st.formats))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ws-82", help="timing.csv of the Web Search 8:2 validation run")
    ap.add_argument("--ws-seq", help="timing.csv of the Web Search sequential validation run")
    ap.add_argument("--dc-82", help="timing.csv of the Data Caching 8:2 validation run")
    ap.add_argument("--dc-seq", help="timing.csv of the Data Caching sequential validation run")
    ap.add_argument("--out", required=True, help="output folder")
    sty.add_style_args(ap)
    ap.add_argument("--outline-text", action="store_true", help="poster: text as paths in the SVG")
    ap.add_argument("--px-width", type=int, default=None, help="poster: default 1873 with two panels, 1000 with one")
    ap.add_argument("--px-height", type=int, default=750, help="poster: height in px")
    ap.add_argument("--legend-px-height", type=int, default=65, help="poster: legend SVG height in px")
    ap.add_argument("--dpi", type=int, default=200, help="poster: design DPI")
    args = ap.parse_args()

    st = sty.get_style(args.style, **POSTER_COLOURS)
    sty.apply_rc(st, args.font, args.outline_text)

    for wl, a, b in (("ws", args.ws_82, args.ws_seq), ("dc", args.dc_82, args.dc_seq)):
        if (a is None) != (b is None):
            ap.error(f"--{wl}-82 and --{wl}-seq go together")
    if args.ws_82 is None and args.dc_82 is None:
        ap.error("give --ws-82/--ws-seq, --dc-82/--dc-seq, or both")

    ws_data = (load_uipc(Path(args.ws_82)), load_uipc(Path(args.ws_seq))) if args.ws_82 else None
    dc_data = (load_uipc(Path(args.dc_82)), load_uipc(Path(args.dc_seq))) if args.dc_82 else None

    out = sty.out_dir(args.out)
    sty.save_data(out, {f"{name}_timing.csv": path for name, path in (
        ("ws_82", args.ws_82), ("ws_seq", args.ws_seq), ("dc_82", args.dc_82), ("dc_seq", args.dc_seq)) if path})
    draw_ecdf(ws_data, dc_data, out, args, st)


if __name__ == "__main__":
    main()
