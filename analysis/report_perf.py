#!/usr/bin/env python3
"""
Host hardware events per kilo simulated instruction, all host cores, from perf_per_ksi.csv (the -hitm runs).

perf_per_ksi_groups.csv is not used: it leaves out the host cores that run both servers and clients, that is all of
them at 8:2 and at the server-client 8:4.
"""

import re
from pathlib import Path

import pandas as pd

from report_common import base_parser, configs_in_order, fmt, load_runs, mean_sd, save_table


def all_cores(path) -> pd.Series:
    d = pd.read_csv(path / "perf_per_ksi.csv")
    d = d[d["cpu"] == "all"].set_index("event")
    return d["per_ksi_from_warm_start"]


def main():
    ap = base_parser(__doc__)
    ap.add_argument("--baseline", required=True, help="baseline configuration, e.g. 8:8")
    ap.add_argument("--events", help="comma-separated events to show (default: all)")
    args = ap.parse_args()
    runs = load_runs(args)
    values, skipped = {}, []
    for _, r in runs.iterrows():
        if not r["perf_dir"]:
            continue
        folder = Path(args.results) / r["perf_dir"]
        if (folder / "perf_per_ksi.csv").is_file():
            values[r["label"]] = all_cores(folder)
        else:
            skipped.append(r["label"])
    if skipped:
        print(f"Left out (no perf_per_ksi.csv, e.g. perf c2c): {', '.join(skipped)}")
    if not values:
        print("No perf_dir in the run list (the perf output is still on the server): no table written")
        return
    wide = pd.DataFrame(values)
    if args.events:
        wanted = [e.strip() for e in args.events.split(",")]
        wide = wide.loc[[e for e in wide.index if e in wanted]]
    config_of = dict(zip(runs["label"], runs["config"]))
    configs = [c for c in configs_in_order(runs) if c in {config_of[l] for l in values}]
    if args.baseline not in configs:
        print(f"No perf_dir for a {args.baseline} run: no table written")
        return
    raw, shown = [], []
    for event, line in wide.iterrows():
        row, disp = {"event": event}, {"Event (per 1000 simulated instr.)": re.sub(r"^cpu/.*name=([^/]+)/$", r"\1", str(event))}
        base, _, _ = mean_sd([line[l] for l in values if config_of[l] == args.baseline])
        for c in configs:
            m, sd, n = mean_sd([line[l] for l in values if config_of[l] == c])
            row[f"{c}_mean"], row[f"{c}_sd"], row[f"{c}_n"] = m, sd, n
            disp[f"{c} (n={n})" if n else c] = fmt(m, sd, 2)
            if c != args.baseline:
                row[f"{c}_ratio"] = m / base if base else float("nan")
                disp[f"{c} / {args.baseline}"] = fmt(row[f"{c}_ratio"], digits=2)
        raw.append(row)
        shown.append(disp)
    # the column titles carry n: use the same ones in every row
    titles = list(dict.fromkeys(t for d in shown for t in d))
    save_table(args.out, "perf", pd.DataFrame(raw), pd.DataFrame(shown, columns=titles).fillna("–"),
               f"Host events per 1000 simulated instructions, all host cores of the run (ratio over {args.baseline})")


if __name__ == "__main__":
    main()
