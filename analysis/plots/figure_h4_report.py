"""Report figures of H4: wall-clock time of the mappings (mapping) and time of each host thread (worker)."""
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
WORKLOADS = (("ws", "Web Search"), ("dc", "Data Caching"))
GROUPS = (
    ("8:4", ("8:4", "8:4-three", "8:4-packed", "8:4-split")),
    ("8:2", ("8:2", "8:2-servers")),
)


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def axes_style(ax, st, left=True):
    sty.style_spines(ax, st, 0.6, left=left)
    ax.grid(False)
    ax.tick_params(length=0, pad=2, colors=st.ink)


def draw_mapping(results, out, stem, st):
    tables = {}
    inputs = {}
    for workload, _ in WORKLOADS:
        path = results / workload / "4c/cost.csv"
        if not path.is_file():
            path = results / f"{workload}_cost.csv"
        inputs[f"{workload}_cost.csv"] = path
        tables[workload] = {row["config"]: row for row in read_csv(path)}

    fig, ax = plt.subplots(figsize=(sty.IEEE_WIDTH["column"], 2.4), layout="constrained")
    colors = [sty.WORKLOAD_COLOURS[workload] for workload, _ in WORKLOADS]
    positions = {"8:4": [0, 1, 2], "8:2": [3.45]}
    labels = ["Three", "Same Role", "Split", "Role-\nseparated"]
    rows = []
    ax.axhline(1, color=st.muted, linestyle="--", linewidth=0.8, zorder=2)
    for ratio, configs in GROUPS:
        for index, ((workload, _), color) in enumerate(zip(WORKLOADS, colors)):
            baseline = float(tables[workload][configs[0]]["wall_s"])
            for i, config in enumerate(configs):
                source = tables[workload][config]
                n = int(source["n"])
                wall = float(source["wall_s"])
                sd = float(source["wall_sd"]) if source["wall_sd"] else None
                relative = wall / baseline
                normalized_sd = sd / baseline if sd is not None else None
                if i > 0:
                    x = positions[ratio][i-1] + (index - 0.5) * 0.32
                    ax.bar(x, relative, width=0.29, color=color, **st.bar_edge)
                    ax.text(x, relative + 0.025, f"{relative:.2f}",
                            ha="center", va="bottom", fontsize=7, color=st.ink)
                rows.append(dict(workload=workload, config=config, n=n, wall_s=wall,
                                 wall_sd_s=sd, barrier_pct=float(source["barrier_pct"]),
                                 reference_config=configs[0], reference_wall_s=baseline,
                                 normalized_wall=relative, normalized_sd=normalized_sd,
                                 display="reference" if i == 0 else "bar"))
    for ratio, xs in positions.items():
        ax.text(mean(xs), 1.84, ratio, ha="center", va="top", fontsize=8)
    ax.set_xticks(positions["8:4"] + positions["8:2"], labels)
    ax.set_ylim(0, 1.85)
    ax.set_xlim(-0.49, 3.94)
    ax.set_yticks([0, 0.5, 1, 1.5])
    ax.set_ylabel("Normalized wall-clock time")
    axes_style(ax, st)
    sty.report_legend(fig, [*(sty.patch(color, title, st) for (_, title), color in zip(WORKLOADS, colors)),
                            sty.reference_line("Mixed 8:4 / Balanced 8:2", st)])
    sty.save(fig, out, stem, st)
    write_csv(out / f"{stem}.csv", rows)
    sty.save_data(out, inputs)


def worker_rows(results, workload, config, label, inputs):
    data = []
    for suffix in ("", "-rep2", "-rep3"):
        path = results / workload / "4c/qstats" / f"{label}{suffix}.json"
        inputs[f"{workload}/4c/qstats/{path.name}"] = path
        data.append(json.loads(path.read_text(encoding="utf-8")))
    rows = []
    for tid in range(4):
        workers = [next(row for row in run["per_thread"] if int(row["tid"]) == tid)
                   for run in data]
        vcpus = sorted(int(cpu) for cpu in workers[0]["vcpus"].split("+"))
        assert all(sorted(int(cpu) for cpu in worker["vcpus"].split("+")) == vcpus
                   for worker in workers)
        per_run = []
        for run, worker in zip(data, workers):
            vmap = {int(row["cpu_idx"]): row for row in run["per_vcpu"]}
            server = sum(vmap[cpu]["host_exec_ns"] for cpu in vcpus if cpu < 4)
            client = sum(vmap[cpu]["host_exec_ns"] for cpu in vcpus if cpu >= 4)
            other = worker["total_ns"] - server - client - worker["barrier_ns"]
            per_run.append((server, client, worker["barrier_ns"], other))
        server, client, barrier, other = (mean(values) / 60e9 for values in zip(*per_run))
        target_label = "+".join(f"S{cpu}" if cpu < 4 else f"C{cpu-4}" for cpu in vcpus)
        rows.append(dict(workload=workload, config=config, tid=tid, targets=target_label,
                         n=len(data), server_exec_min=server, client_exec_min=client,
                         barrier_min=barrier, other_min=other,
                         barrier_pct=mean(worker["barrier_frac"] for worker in workers)*100,
                         barrier_sd_pct=stdev(worker["barrier_frac"] for worker in workers)*100))
    return rows


def draw_workers(results, out, stem, st):
    fig, axes = plt.subplots(2, 1, figsize=(sty.IEEE_WIDTH["column"], 5.05), layout="constrained")
    segments = (("server_exec_min", st.execution, "Server execution"),
                ("client_exec_min", st.client, "Client execution"),
                ("barrier_min", st.barrier, "Barrier wait"))
    inputs, rows = {}, []
    positions = [8, 7, 6, 5, 3, 2, 1, 0]
    for ax, (workload, title) in zip(axes, WORKLOADS):
        prefix = "dc-" if workload == "dc" else ""
        mixed = worker_rows(results, workload, "Mixed", prefix + "84", inputs)
        same_role = worker_rows(results, workload, "Same Role", prefix + "84p", inputs)
        panel = mixed + same_role
        rows.extend(panel)
        totals = []
        for ypos, row in zip(positions, panel):
            left = 0.0
            for key, color, _ in segments:
                amount = row[key]
                ax.barh(ypos, amount, left=left, height=0.7, color=color, **st.bar_edge)
                left += amount
            totals.append(left)
        max_total = max(totals)
        for ypos, total in zip(positions, totals):
            ax.text(total + max_total*0.015, ypos, f"{total:.0f}",
                    fontsize=7, color=st.ink, va="center")
        ax.set_yticks([9, *positions[:4], 4, *positions[4:]],
                      ["Mixed", *[row["targets"] for row in mixed],
                       "Same Role", *[row["targets"] for row in same_role]])
        ax.set_ylim(-0.65, 9.55)
        ax.set_xlim(0, max_total*1.14)
        ax.set_title(title)
        axes_style(ax, st, left=False)
    axes[-1].set_xlabel("Host-thread time (min)")
    sty.report_legend(fig, [sty.patch(color, label, st) for _, color, label in segments])
    sty.save(fig, out, stem, st)
    write_csv(out / f"{stem}.csv", rows)
    sty.save_data(out, inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=ROOT / "analysis-results/final",
                        help="folder of the tables, or the data/ folder of a figure")
    parser.add_argument("figure", choices=("mapping", "worker"))
    parser.add_argument("--out", type=Path, default=ROOT / "analysis-results/final/report")
    parser.add_argument("--name", help="file name without extension (default: the figure)")
    parser.add_argument("--font")
    args = parser.parse_args()
    out = sty.out_dir(str(args.out))
    st = sty.get_style("report")
    sty.apply_rc(st, args.font)
    stem = args.name or args.figure
    draw = draw_mapping if args.figure == "mapping" else draw_workers
    draw(args.results, out, stem, st)
    print(f"Wrote {out / stem}." + ", .".join(st.formats) + ", .csv")


if __name__ == "__main__":
    main()
