#!/usr/bin/env python3
"""
Figure (H4): host time of each worker in execution (server / client) and barrier wait, Mixed 8:4 vs. Same Role 8:4,
Web Search | Data Caching, from the qstats JSON files written by the report_*.py scripts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # analysis/, for report_common

import matplotlib

matplotlib.use("Agg")
from matplotlib.patches import Patch
from matplotlib.ticker import MultipleLocator, StrMethodFormatter

import style as sty
from report_common import add_runs, default_path  # noqa: E402

# Poster colours of this figure only
POSTER_COLOURS = {"spine": "#4A5A70"}

SIZES = {
    "poster": dict(bar_h=0.68, seg=8.0, total=8.5, header=9.6, row=8.6, row_weight="medium", tick=9.8, title=13.5,
                   title_pad=8, xlabel=10.8, labelpad=6, ypad=8, xpad=5, spine_w=1.4, grid_w=0.9, sep_w=1.2),
    "report": dict(bar_h=0.68, seg=6, total=6.5, header=7, row=7, row_weight="normal", tick=7, title=8,
                   title_pad=3, xlabel=8, labelpad=3, ypad=3, xpad=2, spine_w=0.6, sep_w=0.6,
                   width="page", height=2.6),
}


def load_worker_lines(json_path: Path) -> list[dict]:
    if not json_path.is_file():
        sys.exit(f"{json_path} not found")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    vmap = {int(v["cpu_idx"]): v for v in data["per_vcpu"]}
    lines = []
    for t in sorted(data["per_thread"], key=lambda r: int(r["tid"])):
        tid = int(t["tid"])
        vcpus = sorted(int(c) for c in t["vcpus"].split("+"))
        server = [vmap[c]["host_exec_ns"] / 60e9 for c in vcpus if c < 4]
        client = [vmap[c]["host_exec_ns"] / 60e9 for c in vcpus if c >= 4]
        ids = [f"S{c}" for c in vcpus if c < 4] + [f"C{c - 4}" for c in vcpus if c >= 4]
        barrier = t["barrier_ns"] / 60e9
        lines.append(
            {
                "label": f"Core {tid}: " + "+".join(ids),
                "server": server,
                "client": client,
                "barrier": barrier,
            }
        )
    return lines


def legend_handles(st: sty.Style) -> list:
    edge = st.bar_edge or {"edgecolor": "none"}
    return [
        Patch(facecolor=st.execution, label="Server execution", **edge),
        Patch(facecolor=st.client, label="Client execution", **edge),
        Patch(facecolor=st.barrier, label="Barrier wait", **edge),
    ]


def draw_panel(
    ax,
    workload: str,
    mappings: list[tuple[str, Path]],
    show_y_labels: bool,
    st: sty.Style,
    xlim_override: float | None = None,
) -> None:
    z = SIZES[st.name]
    edge = st.bar_edge or {"edgecolor": "white", "linewidth": 0.9}
    y_mixed_header = 8.65
    y_same_header = 3.45
    y_positions = [7.65, 6.65, 5.65, 4.65, 2.45, 1.45, 0.45, -0.55]

    if workload == "Web Search":
        xlim = xlim_override if xlim_override is not None else 266.0
        major_step = 50
        pad_total = xlim * 0.015
        min_label_frac = 0.085
    else:
        xlim = xlim_override if xlim_override is not None else 56.5
        major_step = 10
        pad_total = xlim * 0.015
        min_label_frac = 0.095

    min_label = xlim * min_label_frac

    all_lines = []
    header_names = []
    for map_name, json_path in mappings:
        header_names.append(map_name)
        all_lines.extend(load_worker_lines(json_path))

    labels = [header_names[0]]
    y_ticks = [y_mixed_header]

    for idx, (ypos, line) in enumerate(zip(y_positions, all_lines)):
        if idx == 4:
            labels.append(header_names[1])
            y_ticks.append(y_same_header)
        labels.append(line["label"])
        y_ticks.append(ypos)

        left = 0.0
        segments = ([(seg, st.execution, sty.text_on(st.execution, st)) for seg in line["server"]]
                    + [(seg, st.client, sty.text_on(st.client, st)) for seg in line["client"]]
                    + [(line["barrier"], st.barrier, sty.text_on(st.barrier, st))])
        for seg, color, text_color in segments:
            ax.barh(ypos, seg, left=left, height=z["bar_h"], color=color, zorder=3, **edge)
            if seg >= min_label:
                ax.text(
                    left + seg / 2.0,
                    ypos,
                    f"{seg:.1f}",
                    fontsize=z["seg"],
                    ha="center",
                    va="center",
                    fontweight=st.bold,
                    color=text_color,
                    zorder=4,
                )
            left += seg

        ax.text(
            left + pad_total,
            ypos,
            f"{left:.1f}",
            fontsize=z["total"],
            ha="left",
            va="center",
            fontweight=st.bold,
            color=st.ink,
            zorder=4,
        )

    ax.axhline(3.98, linewidth=z["sep_w"], color=st.separator, zorder=1)
    ax.set_yticks(y_ticks)
    if show_y_labels:
        ax.set_yticklabels(labels)
        for lbl in ax.get_yticklabels():
            if lbl.get_text() in header_names:
                lbl.set_weight("bold")
                lbl.set_color(st.header)
                lbl.set_fontsize(z["header"])
            else:
                lbl.set_weight(z["row_weight"])
                lbl.set_color(st.ink)
                lbl.set_fontsize(z["row"])
    else:
        ax.set_yticklabels([])

    ax.set_ylim(-1.20, 9.20)
    ax.set_xlim(0, xlim)
    ax.xaxis.set_major_locator(MultipleLocator(major_step))
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:.0f}"))
    ax.tick_params(axis="y", length=0, pad=z["ypad"])
    ax.tick_params(axis="x", labelsize=z["tick"], length=0, pad=z["xpad"], colors=st.muted)

    sty.style_spines(ax, st, z["spine_w"], left=False)

    if st.grid:
        ax.grid(axis="x", color=st.grid, linewidth=z["grid_w"], zorder=0)
    ax.set_axisbelow(True)
    ax.set_title(workload, fontsize=z["title"], fontweight=st.bold, color=st.ink, pad=z["title_pad"])
    ax.set_xlabel(
        "Host-worker phase time (min)",
        fontsize=z["xlabel"],
        fontweight=st.bold,
        color=st.ink,
        labelpad=z["labelpad"],
    )


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_runs(ap, required=False)
    ap.add_argument("--qstats-root", help="folder with ws/4c/qstats and dc/4c/qstats (default analysis-results/<name of --runs>)")
    ap.add_argument("--ws-xlim", type=float, default=None)
    ap.add_argument("--dc-xlim", type=float, default=None)
    ap.add_argument("--out", help="output folder (default analysis-results/<name of --runs>)")
    sty.add_style_args(ap)
    ap.add_argument("--outline-text", action="store_true", help="poster: text as paths in the SVG")
    ap.add_argument("--px-width", type=int, default=2151, help="poster: width in px")
    ap.add_argument("--px-height", type=int, default=786, help="poster: height in px")
    ap.add_argument("--legend-px-height", type=int, default=65, help="poster: legend SVG height in px")
    ap.add_argument("--dpi", type=int, default=200, help="poster: design DPI")
    args = ap.parse_args()
    args.qstats_root = default_path(ap, args, args.qstats_root)
    args.out = default_path(ap, args, args.out, None, sty.default_out(args))

    qroot = Path(args.qstats_root)
    runs = {
        "Web Search": [
            ("Mixed 8:4 (S+C)", qroot / "ws/4c/qstats/84.json"),
            ("Same Role 8:4", qroot / "ws/4c/qstats/84p.json"),
        ],
        "Data Caching": [
            ("Mixed 8:4 (S+C)", qroot / "dc/4c/qstats/dc-84.json"),
            ("Same Role 8:4", qroot / "dc/4c/qstats/dc-84p.json"),
        ],
    }

    st = sty.get_style(args.style, **POSTER_COLOURS)
    z = SIZES[st.name]
    sty.apply_rc(st, args.font, args.outline_text)

    px = (args.px_width, args.px_height)
    fig, axes = sty.new_figure(st, 2, px=px, dpi=args.dpi,
                               size=sty.report_figsize(args, z.get("width"), z.get("height")))

    draw_panel(
        axes[0], "Web Search", runs["Web Search"], show_y_labels=True, st=st, xlim_override=args.ws_xlim
    )
    draw_panel(
        axes[1], "Data Caching", runs["Data Caching"], show_y_labels=False, st=st, xlim_override=args.dc_xlim
    )

    if st.poster:
        fig.subplots_adjust(left=0.145, right=0.985, top=0.90, bottom=0.165, wspace=0.08)
    else:
        sty.report_legend(fig, legend_handles(st))

    out = sty.out_dir(args.out)
    sty.save_data(out, {str(p.relative_to(qroot)): p for maps in runs.values() for _, p in maps})
    stem = "f12_h4_worker_breakdown"
    sty.save(fig, out, stem, st, dpi=args.dpi, px=px, svg_font="IBM Plex Sans")
    if st.poster:
        sty.save_poster_legend(out, stem, legend_handles(st), st, args.font, args.outline_text,
                               args.legend_px_height, (8.6, 0.55), ncol=3, columnspacing=2.2, handletextpad=0.6)
        print(
            f"Wrote {out / stem}.svg ({args.px_width}x{args.px_height}px), .pdf, .png "
            f"and {stem}_legend.svg (height={args.legend_px_height}px)"
        )
    else:
        print(f"Wrote {out / stem}." + ", .".join(st.formats))


if __name__ == "__main__":
    main()
