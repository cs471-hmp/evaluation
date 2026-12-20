#!/usr/bin/env python3
"""
Host time per server instruction, by how many server vCPUs are fully busy in the same quantum.

Busy: at least --busy-us of simulated execution in the quantum; idle: at most --idle-us. Only the quanta in which every
server is busy or idle count, after the first --skip.
"""

import glob

import pandas as pd

from report_common import base_parser, load_runs, save_table, server_vcpus, walltime_runs


def busy_table(run: pd.Series, busy_us: float, idle_us: float, skip: int) -> list[dict]:
    servers = server_vcpus(run["path"])
    files = sorted(glob.glob(str(run["path"] / "run/qstats/vcpu_*.csv")))
    v = pd.concat([pd.read_csv(f, usecols=["generation", "cpu_idx", "insns", "host_exec_ns", "busy_ps"]) for f in files])
    s = v[v["cpu_idx"].isin(servers) & (v["generation"] > skip)]
    b = s[s["busy_ps"] >= busy_us * 1e6]
    i = s[s["busy_ps"] <= idle_us * 1e6]
    n = pd.DataFrame({"busy": b.groupby("generation").size()}).join(
        pd.DataFrame({"idle": i.groupby("generation").size()}), how="left").fillna(0)
    clean = n[(n["busy"] + n["idle"]) == len(servers)]
    b = b.merge(clean["busy"].rename("k"), left_on="generation", right_index=True)
    rows = []
    for k, x in b.groupby("k"):
        g = x.groupby("generation").agg(t=("host_exec_ns", "sum"), n=("insns", "sum"))
        rows.append({"label": run["label"], "config": run["config"], "busy_servers": int(k), "quanta": len(g),
                     "ns_per_insn": g["t"].sum() / g["n"].sum(), "median_ns_per_insn": (g["t"] / g["n"]).median()})
    return rows


def main():
    ap = base_parser(__doc__)
    ap.add_argument("--busy-us", type=float, required=True, help="e.g. 9.0")
    ap.add_argument("--idle-us", type=float, required=True, help="e.g. 0.5")
    ap.add_argument("--skip", type=int, required=True, help="quanta dropped at the start, e.g. 3000")
    args = ap.parse_args()
    runs = walltime_runs(load_runs(args))
    rows = []
    for _, r in runs.iterrows():
        if (r["path"] / "run/qstats/meta.txt").is_file():
            rows += busy_table(r, args.busy_us, args.idle_us, args.skip)
    raw = pd.DataFrame(rows)
    if raw.empty:
        print("No run with a qstats folder: no table written")
        return
    wide = raw.pivot(index="label", columns="busy_servers", values="ns_per_insn")
    shown = []
    for label, config in raw[["label", "config"]].drop_duplicates().itertuples(index=False):
        row = {"Run": label, "Config": config}
        for k in sorted(wide.columns):
            row[f"{k} busy server{'s' if k > 1 else ''}"] = f"{wide.loc[label, k]:.0f}" if pd.notna(wide.loc[label, k]) else "–"
        shown.append(row)
    save_table(args.out, "busy_servers", raw, pd.DataFrame(shown),
               "Host time per simulated server instruction (ns), by number of servers fully busy in the same quantum")


if __name__ == "__main__":
    main()
