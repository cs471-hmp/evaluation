#!/usr/bin/env python3
"""
Simulated L1D coherence misses of the server vCPUs during warming, from the instrumented -coh runs.

The -coh rows have use=no, so that the other report_*.py scripts never mix the instrumented WormCache with standard
runs: this script reads them anyway.
"""

from pathlib import Path
import sys

import pandas as pd

from report_common import base_parser, configs_in_order, save_table, server_vcpus


def load_coh_runs(args) -> pd.DataFrame:
    runs = pd.read_csv(args.runs, dtype=str, keep_default_na=False)
    runs = runs[
        (runs["workload"] == args.workload) & (runs["config"].str.endswith("-coh"))
    ].copy()
    if args.configs:
        wanted = [c.strip() for c in args.configs.split(",")]
        runs = runs[runs["config"].isin(wanted)]
    if runs.empty:
        return runs
    runs["host_cores"] = runs["host_cores"].astype(int)
    runs["path"] = [Path(args.results) / e for e in runs["experiment"]]
    missing = [f"{l} ({p})" for l, p in zip(runs["label"], runs["path"]) if not p.is_dir()]
    if missing:
        sys.exit(f"Error: missing -coh run folder(s): {', '.join(missing)}")
    return runs.reset_index(drop=True)


def metrics_of(run: pd.Series) -> dict:
    servers = server_vcpus(run["path"])
    stats = pd.read_csv(run["path"] / "run/statistics.final.csv")
    required = {"Instruction", "PrivateDCacheMiss", "PrivateDCacheCoherenceMiss", "PrivateICacheCoherenceMiss", "PrivateCacheInvalidation"}
    missing = required - set(stats.columns)
    if missing:
        sys.exit(f"Error: {run['label']} is missing coherence columns {sorted(missing)}")
    rows = stats[stats["core_id"].isin(servers)]
    insns = float(rows["Instruction"].sum())
    l1d_miss = float(rows["PrivateDCacheMiss"].sum())
    coh_l1d = float(rows["PrivateDCacheCoherenceMiss"].sum())
    coh_l1i = float(rows["PrivateICacheCoherenceMiss"].sum())
    inval = float(rows["PrivateCacheInvalidation"].sum())
    kilo = insns / 1000.0
    return {
        "insns_G": insns / 1e9,
        "l1d_miss_M": l1d_miss / 1e6,
        "coh_l1d": int(coh_l1d),
        "coh_l1i": int(coh_l1i),
        "coh_share_l1d_pct": 100.0 * coh_l1d / l1d_miss if l1d_miss else float("nan"),
        "coh_per_ki": coh_l1d / kilo if kilo else float("nan"),
        "inval_per_ki": inval / kilo if kilo else float("nan"),
    }


def main() -> None:
    ap = base_parser(__doc__)
    ap.add_argument("--baseline", required=True, help="coherence baseline config for the ratio, e.g. 8:8-coh")
    args = ap.parse_args()
    runs = load_coh_runs(args)
    if runs.empty:
        print(f"No -coh runs for workload {args.workload} in {args.runs}: no table written")
        return

    per_run = pd.DataFrame([
        {"label": r["label"], "config": r["config"], "host_cores": r["host_cores"], **metrics_of(r)}
        for _, r in runs.iterrows()
    ])
    base_rows = per_run[per_run["config"] == args.baseline]
    base_coh = base_rows["coh_per_ki"].mean() if not base_rows.empty else float("nan")

    raw, shown = [], []
    for cfg in configs_in_order(runs):
        g = per_run[per_run["config"] == cfg]
        coh_ki = float(g["coh_per_ki"].mean())
        share = float(g["coh_share_l1d_pct"].mean())
        inval_ki = float(g["inval_per_ki"].mean())
        ratio = coh_ki / base_coh if pd.notna(base_coh) and base_coh > 0 else float("nan")
        raw.append({
            "config": cfg,
            "n": len(g),
            "host_cores": int(g["host_cores"].iloc[0]),
            "insns_G": float(g["insns_G"].mean()),
            "l1d_miss_M": float(g["l1d_miss_M"].mean()),
            "coh_l1d": int(round(g["coh_l1d"].mean())),
            "coh_l1i": int(round(g["coh_l1i"].mean())),
            "coh_share_l1d_pct": share,
            "coh_per_ki": coh_ki,
            "ratio_vs_baseline": ratio,
            "inval_per_ki": inval_ki,
        })
        shown.append({
            "Config": cfg,
            "Runs": len(g),
            "Host cores": int(g["host_cores"].iloc[0]),
            "L1D misses (M)": f"{g['l1d_miss_M'].mean():.2f}",
            "L1D coh. misses": f"{int(round(g['coh_l1d'].mean())):,}",
            "L1I coh. misses": f"{int(round(g['coh_l1i'].mean())):,}",
            "Coh. / L1D miss (%)": f"{share:.2f}%",
            "Coh. / ki": f"{coh_ki:.5f}",
            f"vs. {args.baseline}": f"{ratio:.2f}×" if pd.notna(ratio) else "–",
            "Inval. / ki": f"{inval_ki:.4f}",
        })

    save_table(
        args.out,
        "coherence",
        pd.DataFrame(raw),
        pd.DataFrame(shown),
        f"Simulated L1D coherence misses on server vCPUs (-coh instrumented WormCache, ratio vs. {args.baseline})",
    )


if __name__ == "__main__":
    main()
