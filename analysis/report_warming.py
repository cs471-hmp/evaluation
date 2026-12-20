#!/usr/bin/env python3
"""
Simulated cache events per kilo server instruction during warming, and the time per kilo instruction that the
timing model of core_info.csv assigns to them (an estimate, not a measurement).
"""

import pandas as pd

from report_common import base_parser, configs_in_order, fmt, load_runs, mean_sd, save_table, server_vcpus, simulation_runs

METRICS = ["MemoryAccess", "PrivateICacheMiss", "PrivateDCacheMiss", "PrivateCacheMiss", "PrivateCacheInvalidation",
           "SharedCacheAccess", "SharedCacheMiss", "TLBMiss", "BTBMiss", "BPMiss", "TageMiss", "DrainStoreBuffer",
           "AcquireMemoryInstruction:k", "AcquireMemoryInstruction:u"]  # :k kernel, :u user; part of DrainStoreBuffer
# event of statistics.final.csv -> column of core_info.csv
COEFFICIENTS = {"PrivateICacheMiss": "bx_private_icache_miss_coeff", "PrivateDCacheMiss": "bx_private_dcache_miss_coeff",
                "SharedCacheMiss": "bx_shared_cache_miss_coeff", "BPMiss": "bx_bp_miss_coeff",
                "DrainStoreBuffer": "bx_drain_store_buffer_coeff"}


def metrics_of(run: pd.Series) -> dict:
    servers = server_vcpus(run["path"])
    stats = pd.read_csv(run["path"] / "run/statistics.final.csv")
    rows = stats[stats["core_id"].isin(servers)]
    kilo = rows["Instruction"].sum() / 1000
    # events of all the servers over the instructions of all the servers
    out = {m: rows[m].fillna(0).sum() / kilo for m in METRICS}
    # all the servers have the same coefficients: the first one is enough
    coef = pd.read_csv(run["path"] / "cfg/core_info.csv").iloc[servers[0]]
    out["EstimatedTime_ns"] = 1000 * coef["bx_instruction_coeff"] + sum(out[m] * coef[c] for m, c in COEFFICIENTS.items())
    return out


def main():
    ap = base_parser(__doc__)
    ap.add_argument("--reference", required=True, help="configuration the difference is computed against, e.g. seq")
    args = ap.parse_args()
    runs = simulation_runs(load_runs(args))
    per_run = pd.DataFrame([{"label": r["label"], "config": r["config"], **metrics_of(r)} for _, r in runs.iterrows()])
    ref = per_run[per_run["config"] == args.reference]
    configs = configs_in_order(runs)
    # raw: full numbers for the .csv, shown: text for the .md and .tex
    raw, shown = [], []
    for m in METRICS + ["EstimatedTime_ns"]:
        row = {"metric": m}
        d = 1 if m == "EstimatedTime_ns" else 3
        disp = {"Per kilo instruction": m}
        for c in configs:
            g = per_run[per_run["config"] == c][m]
            v, sd, n = mean_sd(g)
            row[c] = v
            row[f"{c}_sd"] = sd
            if len(ref):
                row[f"{c}_vs_ref_pct"] = 100 * (v / ref[m].mean() - 1) if ref[m].mean() else float("nan")
            vs_ref = row.get(f"{c}_vs_ref_pct", float("nan"))
            diff = f" ({vs_ref:+.1f}%)" if c != args.reference and pd.notna(vs_ref) else ""
            disp[f"{c} (n={n})"] = f"{fmt(v, sd, d)}{diff}"
        raw.append(row)
        shown.append(disp)
    save_table(args.out, "warming", pd.DataFrame(raw), pd.DataFrame(shown),
               f"Simulated caches per kilo instruction of the servers, mean ± std of the runs (std with at least 3 "
               f"runs). In brackets: difference of the mean with the reference "
               f"({args.reference}), nothing without it. EstimatedTime_ns: estimate with the timing model")
    per_run.to_csv(f"{args.out}/warming_per_run.csv", index=False)


if __name__ == "__main__":
    main()
