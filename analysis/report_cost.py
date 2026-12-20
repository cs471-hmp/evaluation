#!/usr/bin/env python3
"""Wall time, cost (host cores x wall time / simulated time), gain over --baseline and barrier share."""

import json
import sys

import pandas as pd

from report_common import (
    base_parser,
    configs_in_order,
    fmt,
    load_runs,
    mean_sd,
    qstats_json,
    save_table,
    walltime_runs,
)


def main():
    ap = base_parser(__doc__)
    ap.add_argument(
        "--baseline",
        required=True,
        help="configuration the gain is computed against, e.g. 8:8; none for a target that parallel warming "
        "cannot run (no gain)",
    )
    ap.add_argument(
        "--sim-seconds",
        type=float,
        required=True,
        help="simulated seconds of every run (5.0 for ws, 4.0 for dc)",
    )
    args = ap.parse_args()
    runs = walltime_runs(load_runs(args))
    sim_seconds = args.sim_seconds
    if args.baseline != "none" and args.baseline not in set(runs["config"]):
        sys.exit(f"Error: no runs of the baseline {args.baseline}")

    rows = []
    for _, r in runs.iterrows():
        wall = (
            json.loads((r["path"] / "run/snapshot_ckpt_time.json").read_text())[
                "total_wall_ns"
            ]
            / 1e9
        )
        q = qstats_json(r, args.out)
        s = q["summary"] if q else {}
        insns = pd.read_csv(
            r["path"] / "run/statistics.final.csv", usecols=["Instruction"]
        )["Instruction"].sum()
        rows.append(
            {
                "label": r["label"],
                "config": r["config"],
                "qemu": r["qemu"],
                "host_cores": r["host_cores"],
                "ckpt": r["ckpt"],
                "wall_s": wall,
                "cost": r["host_cores"] * wall / sim_seconds,
                "insns_G": insns / 1e9,
                "efficiency_mips": insns / 1e6 / (r["host_cores"] * wall),
                "barrier_pct": (
                    100 * s["barrier_fraction_threads"] if q else float("nan")
                ),
                "ctx_switch_pct": (
                    100 * s["ctx_fraction_threads"] if q else float("nan")
                ),
            }
        )
    per_run = pd.DataFrame(rows)
    ckpts = per_run.groupby("config")["ckpt"].nunique()
    if (ckpts > 1).any() or per_run["ckpt"].nunique() > 1:
        sys.exit(
            "Error: runs with different numbers of checkpoints have different wall times: select them with --configs"
        )

    base_cost = per_run.loc[per_run["config"] == args.baseline, "cost"].mean()
    base_wall = per_run.loc[per_run["config"] == args.baseline, "wall_s"].mean()
    raw, shown = [], []
    for c in configs_in_order(runs):
        g = per_run[per_run["config"] == c]
        w, wsd, n = mean_sd(g["wall_s"])
        k, ksd, _ = mean_sd(g["cost"])
        b, bsd, nb = mean_sd(g["barrier_pct"])
        _, esd, _ = mean_sd(g["efficiency_mips"])
        e = len(g) / (1 / g["efficiency_mips"]).sum()  # harmonic mean
        raw.append(
            {
                "config": c,
                "n": n,
                "qemu": " ".join(sorted(set(g["qemu"]))),
                "host_cores": g["host_cores"].iloc[0],
                "wall_s": w,
                "wall_sd": wsd,
                "cost": k,
                "cost_sd": ksd,
                "gain": base_cost / k,
                "efficiency_mips": e,
                "efficiency_sd": esd,
                "insns_G": g["insns_G"].mean(),
                "time_vs_baseline": w / base_wall,
                "barrier_pct": b,
                "barrier_sd": bsd,
                "n_barrier": nb,
                "ctx_switch_pct": g["ctx_switch_pct"].mean(),
            }
        )
        shown.append(
            {
                "Config": c,
                "Runs": n,
                "Host cores": int(g["host_cores"].iloc[0]),
                "Wall time (s)": fmt(w, wsd, 0),
                "Cost (core-s/sim-s)": fmt(k, ksd, 0),
                "Gain": fmt(base_cost / k, digits=2),
                "Efficiency (MIPS/core)": fmt(e, esd, 2),
                "Barrier (%)": fmt(b, bsd, 1) if nb else "–",
                "QEMU": " ".join(sorted(set(g["qemu"]))),
            }
        )
    save_table(
        args.out,
        "cost",
        pd.DataFrame(raw),
        pd.DataFrame(shown),
        (f"Cost and gain over {args.baseline}" if args.baseline != "none" else "Cost, without a baseline for the gain")
        + " (n = runs; std only with 3 or more runs; a dash means not recorded)",
    )
    per_run.to_csv(f"{args.out}/cost_per_run.csv", index=False)


if __name__ == "__main__":
    main()
