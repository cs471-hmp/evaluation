#!/usr/bin/env python3
"""Did every run execute the whole simulated work? Only runs with a qstats folder."""

import glob

import pandas as pd

from report_common import base_parser, load_runs, qstats_json, save_table


def check_run(run: pd.Series, out: str) -> dict | None:
    q = qstats_json(run, out)
    if q is None:
        return None
    files = sorted(glob.glob(str(run["path"] / "run/qstats/vcpu_*.csv")))
    v = pd.concat([pd.read_csv(f, usecols=["generation", "cpu_idx", "wfi_ps", "busy_ps"]) for f in files])
    doubled = int(v.duplicated(["generation", "cpu_idx"]).sum())
    span = int(v["generation"].max() - v["generation"].min() + 1)
    per_vcpu = v.groupby("cpu_idx")["generation"].nunique()
    missing = int((span - per_vcpu).sum())
    budget = (v["busy_ps"] + v["wfi_ps"]) / 1000
    diffs = [abs(x["rel_diff"]) for x in q["instructions_vs_wormcache"]]
    return {
        "label": run["label"], "config": run["config"], "qemu": run["qemu"], "vcpus": int(v["cpu_idx"].nunique()),
        "quanta": span, "missing": missing, "double": doubled, "budget_ns": float(budget.mean()),
        "insn_diff_max_pct": 100 * max(diffs), "insn_total_G": q["summary"]["total_insns"] / 1e9,
        "issues": len(q["summary"]["consistency_issues"]),
    }


def main():
    args = base_parser(__doc__).parse_args()
    rows = []
    for _, r in load_runs(args).iterrows():
        row = check_run(r, args.out)
        if row:
            rows.append(row)
    raw = pd.DataFrame(rows)
    if raw.empty:
        print("No run with a qstats folder: no table written")
        return
    shown = pd.DataFrame({
        "Run": raw["label"], "Config": raw["config"], "vCPUs": raw["vcpus"], "Quanta per vCPU": raw["quanta"].map("{:,}".format),
        "Missing": raw["missing"], "Double": raw["double"], "Budget per quantum (ns)": raw["budget_ns"].map("{:,.1f}".format),
        "Instruction diff (max, %)": raw["insn_diff_max_pct"].map("{:.4f}".format),
        "Instructions (10^9)": raw["insn_total_G"].map("{:.2f}".format), "Issues": raw["issues"],
    })
    save_table(args.out, "work", raw, shown, "Simulated work executed by each run (quantum of 10 µs: expected budget 10,000 ns)")


if __name__ == "__main__":
    main()
