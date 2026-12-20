"""Report figures of the 8:8 baseline: host-thread time (barrier) and host LLC misses and HITM events (cache)."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import mean, stdev

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import style as sty

ROOT = Path(__file__).resolve().parents[2]
WORKLOADS = (("ws", "Web Search", "88b"), ("dc", "Data Caching", "dc-88"))


def load_baseline(results: Path, workload: str, label: str, inputs: dict) -> list[dict]:
    paths = [results / workload / "4c/qstats" / f"{label}{suffix}.json"
             for suffix in ("", "-rep2", "-rep3")]
    for path in paths:
        inputs[f"{workload}/4c/qstats/{path.name}"] = path
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def style_axes(ax, st: sty.Style) -> None:
    ax.grid(False)
    sty.style_spines(ax, st, 0.6)
    ax.tick_params(length=0, pad=2, colors=st.ink)


def panels(width: str, height: float | None, *, sharey: bool = False):
    if width == "page":
        fig, axes = plt.subplots(1, 2, figsize=(sty.IEEE_WIDTH[width], height or 2.2),
                                 sharey=sharey, layout="constrained")
    else:
        fig, axes = plt.subplots(2, 1, figsize=(sty.IEEE_WIDTH[width], height or 3.9),
                                 sharey=sharey, layout="constrained")
    return fig, list(axes)


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def draw_barrier(results: Path, out: Path, stem: str, st: sty.Style, width: str, height: float | None) -> None:
    fig, axes = panels(width, height or (2.45 if width == "page" else 4.15), sharey=True)
    labels = [f"S{i}" for i in range(4)] + [f"C{i}" for i in range(4)]
    other_color = st.mixed84
    rows, inputs = [], {}
    for ax, (workload, title, label) in zip(axes, WORKLOADS):
        data = load_baseline(results, workload, label, inputs)
        execute, barrier, other = [], [], []
        for tid in range(8):
            workers = [next(t for t in entry["per_thread"] if t["tid"] == tid) for entry in data]
            e = mean(t["exec_frac"] * 100 for t in workers)
            waits = [t["barrier_frac"] * 100 for t in workers]
            b = mean(waits)
            o = max(0, 100 - e - b)
            execute.append(e)
            barrier.append(b)
            other.append(o)
            rows.append({"workload": workload, "host_thread": labels[tid], "n": len(data),
                         "execution_pct": e, "barrier_pct": b, "barrier_sd_pct": stdev(waits),
                         "other_pct": o})

        xs = range(8)
        # BQL/dispatch is <0.2% in the baseline. Use a single outline around each full
        # bar so the subpixel other segment does not look larger than its measured share.
        ax.bar(xs, execute, color=[st.execution]*4 + [st.client]*4, width=0.7)
        ax.bar(xs, other, bottom=execute, color=other_color, width=0.7)
        bottoms = [e+o for e, o in zip(execute, other)]
        ax.bar(xs, barrier, bottom=bottoms, color=st.barrier, width=0.7)
        ax.bar(xs, [100]*8, width=0.7, facecolor="none", **st.bar_edge)
        for x, bottom, wait in zip(xs, bottoms, barrier):
            ax.text(x, bottom+wait/2, f"{wait:.0f}%", ha="center", va="center",
                    fontsize=7, color=sty.text_on(st.barrier, st), fontweight=st.bold)
        ax.set_xticks(xs, labels)
        ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
        ax.set_ylim(0, 100)
        ax.set_title(title, fontweight=st.bold, color=st.ink)
        ax.set_xlabel("Host thread (target core)")
        style_axes(ax, st)
    axes[0].set_ylabel("Share of host-thread time")
    if width == "column":
        axes[1].set_ylabel("Share of host-thread time")
    sty.report_legend(fig, [sty.patch(st.execution, "Server execution", st),
                            sty.patch(st.client, "Client execution", st),
                            sty.patch(st.barrier, "Barrier wait", st),
                            sty.patch(other_color, "Other (BQL / dispatch)", st)],
                      ncol=4 if width == "page" else 2)
    sty.save(fig, out, stem, st)
    write_csv(out / f"{stem}.csv", rows)
    sty.save_data(out, inputs)


def draw_cache(results: Path, perf_runs: Path, out: Path, stem: str, st: sty.Style, height: float | None) -> None:
    rows, inputs = [], {"baseline_perf_per_run.csv": perf_runs}
    with perf_runs.open(newline="", encoding="utf-8") as file:
        per_run = list(csv.DictReader(file))
    for workload, title, _ in WORKLOADS:
        path = results / workload / "4c/perf.csv"
        if not path.is_file():
            path = results / f"{workload}_perf.csv"
        inputs[f"{workload}_perf.csv"] = path
        with path.open(newline="", encoding="utf-8") as file:
            events = {row["event"]: row for row in csv.DictReader(file)}
        refs = events["longest_lat_cache.reference [cpu]"]
        misses = events["longest_lat_cache.miss [cpu]"]
        hitm = events["all_hitm"]
        ref_mean, miss_mean = float(refs["8:8_mean"]), float(misses["8:8_mean"])
        # Pair the LLC miss and reference rates within each profiling run.
        paired = {}
        for row in per_run:
            if row["workload"] == workload and row["map"] == "8-8" and row["target_cores"] == "8":
                paired.setdefault(row["name"], {})[row["event"]] = float(row["per_ksi"])
        ratios = [100 * run["longest_lat_cache.miss [cpu]"] / run["longest_lat_cache.reference [cpu]"]
                  for run in paired.values()]
        if len(ratios) != int(hitm["8:8_n"]):
            raise ValueError(f"{workload}: per-run LLC data do not match the run count of perf.csv")
        rows.append({"workload": title, "perf_runs": int(hitm["8:8_n"]),
                     "llc_references_per_ki": ref_mean, "llc_misses_per_ki": miss_mean,
                     "llc_miss_reference_pct": mean(ratios), "llc_miss_reference_sd_pct": stdev(ratios),
                     "hitm_per_ki": float(hitm["8:8_mean"]), "hitm_sd_per_ki": float(hitm["8:8_sd"])})
    # Fit both host PMU metrics into one IEEE column, with independent scales.
    fig, ax = plt.subplots(figsize=(sty.IEEE_WIDTH["column"], height or 2.2), layout="constrained")
    right = ax.twinx()
    style_axes(ax, st)
    style_axes(right, st)
    right.spines["left"].set_visible(False)
    right.spines["right"].set_visible(True)
    right.spines["right"].set_linewidth(0.6)
    xs = list(range(len(rows)))
    left_x = [x - 0.19 for x in xs]
    right_x = [x + 0.19 for x in xs]
    rates = [r["llc_miss_reference_pct"] for r in rows]
    vals = [r["hitm_per_ki"] for r in rows]
    errors = [r["hitm_sd_per_ki"] for r in rows]
    rate_errors = [r["llc_miss_reference_sd_pct"] for r in rows]
    max_rate = max(rate + err for rate, err in zip(rates, rate_errors))
    maximum = max(val + err for val, err in zip(vals, errors))
    ax.bar(left_x, rates, width=0.34, color=sty.EVENT_COLOURS["llc"], yerr=rate_errors, capsize=2,
           error_kw={"ecolor": st.ink, "linewidth": 0.8}, **st.bar_edge)
    right.bar(right_x, vals, width=0.34, color=sty.EVENT_COLOURS["hitm"], yerr=errors, capsize=2,
              error_kw={"ecolor": st.ink, "linewidth": 0.8}, **st.bar_edge)
    ax.set_ylabel("LLC misses / references (%)")
    right.set_ylabel("HITM events / 1,000 target instr.")
    ax.set_ylim(0, max_rate * 1.25)
    right.set_ylim(0, maximum * 1.25)
    ax.set_xticks(xs, [r["workload"] for r in rows])
    ax.set_xlim(-0.55, len(rows) - 0.45)
    for x, rate, err in zip(left_x, rates, rate_errors):
        ax.text(x, rate + err + max_rate * 0.035, f"{rate:.3f}%", ha="center", va="bottom", fontsize=7)
    for x, val, err in zip(right_x, vals, errors):
        right.text(x, val + err + maximum * 0.025, f"{val:.1f}", ha="center", va="bottom", fontsize=7)
    sty.report_legend(fig, [sty.patch(sty.EVENT_COLOURS["llc"], "LLC ratio (left)", st),
                            sty.patch(sty.EVENT_COLOURS["hitm"], "HITM (right)", st)])
    sty.save(fig, out, stem, st)
    write_csv(out / f"{stem}.csv", rows)
    sty.save_data(out, inputs)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=Path, default=ROOT / "analysis/runs/final.csv",
                    help="run list name determines the committed analysis-results directory")
    ap.add_argument("--results", type=Path, help="override the table/QStats input directory")
    ap.add_argument("--perf-runs", type=Path,
                    default=ROOT / "reproducibility/report/figure3-host-cache/data/baseline_perf_per_run.csv",
                    help="paired baseline LLC events from the selected profiling runs")
    ap.add_argument("figure", choices=("barrier", "cache"))
    ap.add_argument("--out", type=Path, help="output directory (default analysis-results/<list>/report)")
    ap.add_argument("--name", help="file name without extension (default: the figure)")
    ap.add_argument("--style", choices=("report",), default="report", help="shared IEEE report style")
    ap.add_argument("--font", help="override the shared style's font")
    ap.add_argument("--width", choices=tuple(sty.IEEE_WIDTH), default="page")
    ap.add_argument("--height", type=float, help="override the figure height in inches")
    ap.add_argument("--outline-text", action="store_true", help="write text as paths in SVG")
    args = ap.parse_args()
    results = args.results or ROOT / "analysis-results" / args.runs.stem
    out = sty.out_dir(str(args.out or results / "report"))
    st = sty.get_style(args.style)
    sty.apply_rc(st, args.font, args.outline_text)
    stem = args.name or args.figure
    if args.figure == "barrier":
        draw_barrier(results, out, stem, st, args.width, args.height)
    else:
        draw_cache(results, args.perf_runs, out, stem, st, args.height)
    print(f"Wrote {out / stem}." + ", .".join(st.formats) + ", .csv")


if __name__ == "__main__":
    main()
