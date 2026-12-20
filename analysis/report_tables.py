#!/usr/bin/env python3
"""Tables of the report, from the data/ folder of each table: a .csv and the tabular .tex.

data/ holds copies of analysis-results/final/: cost.csv, warming.csv and the qstats/ of the 8:8 runs of 4c, and the
cost.csv of dc/8c (16 target cores) and dc/48c (96 target cores). Table II lists the mappings and has no data.
"""

import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
WORKLOADS = (("WS", "ws"), ("DC", "dc"))
WALL_MIN = r"\shortstack{Wall (min)}"
COST = r"\shortstack{Cost}"
BARRIER = r"\shortstack{Barrier (\%)}"


def read_cost(folder: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(folder / "data" / f"{name}_cost.csv").set_index("config")


def save(folder: Path, rows: list[dict], columns: str, heads: list[list[str]], groups: list[list[list[str]]]) -> None:
    name = folder.name
    pd.DataFrame(rows).to_csv(folder / f"{name}.csv", index=False)
    tex = [rf"\begin{{tabular}}{{{columns}}}", r"    \hline"]
    tex += ["    " + " & ".join(head) + r" \\" for head in heads] + [r"    \hline"]
    for group in groups:
        tex += ["    " + " & ".join(cells) + r" \\" for cells in group] + [r"    \hline"]
    (folder / f"{name}.tex").write_text("\n".join(tex + [r"\end{tabular}"]) + "\n")
    print(f"Wrote {folder / name}.csv, .tex")


def imbalance(folder: Path) -> None:
    """Server (vCPUs 0-3) and client (4-7) cores at 8:8: means per target core over the runs in data/.

    At 8:8 host thread i runs vCPU i, so the barrier share of a core is the one of its thread."""
    rows, cells = [], {}
    for title, w in WORKLOADS:
        runs = [json.loads(p.read_text()) for p in sorted((folder / "data" / w / "4c" / "qstats").glob("*.json"))]
        for role, cores in (("Server", range(4)), ("Client", range(4, 8))):
            v = pd.DataFrame([c for q in runs for c in q["per_vcpu"] if c["cpu_idx"] in cores])
            t = pd.DataFrame([c for q in runs for c in q["per_thread"] if c["tid"] in cores])
            row = dict(workload=title, role=role, runs=len(runs), insns_G=v["insns"].mean() / 1e9,
                       wfi_pct=100 * v["wfi_frac"].mean(), ns_per_insn=v["ns_per_insn"].mean(),
                       barrier_pct=100 * t["barrier_frac"].mean())
            rows.append(row)
            cells[title, role] = [f"{row['insns_G']:.1f}", f"{row['wfi_pct']:.0f}", f"{row['ns_per_insn']:.0f}",
                                  f"{row['barrier_pct']:.0f}"]
    labels = ("Instructions (billion)", r"Simulated time in WFI (\%)", "Host time per instruction (ns)",
              r"Barrier wait (\%)")
    group = [[label, *(cells[key][i] for key in cells)] for i, label in enumerate(labels)]
    save(folder, rows, "lrrrr", [["", r"\multicolumn{2}{c}{Web Search}", r"\multicolumn{2}{c}{Data Caching}"],
                                 ["", "Server", "Client", "Server", "Client"]], [group])


def h1_cost(folder: Path) -> None:
    rows, groups = [], []
    for title, w in WORKLOADS:
        d, group = read_cost(folder, w), []
        for config in ("seq", "8:8", "8:4", "8:2"):
            r, seq = d.loc[config], config == "seq"
            rows.append(dict(workload=title, config=config, runs=r["n"], wall_min=r["wall_s"] / 60,
                             wall_sd_min=r["wall_sd"] / 60, cost=r["cost"], gain=r["gain"],
                             barrier_pct=r["barrier_pct"]))
            wall = rf"${r['wall_s'] / 60:.1f}$" if seq else rf"${r['wall_s'] / 60:.1f}\pm{r['wall_sd'] / 60:.1f}$"
            group.append([title if not group else "", "Seq." if seq else config, wall, f"{r['cost']:,.0f}",
                          f"{r['gain']:.2f}", "--" if seq else f"{r['barrier_pct']:.1f}"])
        groups.append(group)
    save(folder, rows, "llrrrr", [["Workload", "Config.", WALL_MIN, COST, "Gain", BARRIER]], groups)


def h1_slices(folder: Path) -> None:
    rows, group = [], []
    for title, w in WORKLOADS:
        d = read_cost(folder, w)
        for i, (mapping, config) in enumerate((("Mixed", "8:4"), ("Same Role", "8:4-packed"))):
            gains = [d.loc[config + suffix, "gain"] for suffix in ("", "-half", "-quarter")]
            rows.append(dict(workload=title, mapping=mapping, gain_q=gains[0], gain_q2=gains[1], gain_q4=gains[2]))
            group.append([title if i == 0 else "", mapping, *(f"{g:.2f}" for g in gains)])
    save(folder, rows, "llrrr", [["Workload", "Mapping", "$S=Q$", "$S=Q/2$", "$S=Q/4$"]], [group])


def dc16(folder: Path) -> None:
    """16 target cores (gain over 16:16), then 96 target cores, which have no baseline (no gain)."""
    d = pd.concat([read_cost(folder, "dc16"), read_cost(folder, "dc96")])
    rows = [dict(config=c, runs=r["n"], wall_min=r["wall_s"] / 60, cost=r["cost"], gain=r["gain"])
            for c, r in d.iterrows()]
    group = [[r["config"], f"{r['wall_min']:.1f}", f"{r['cost']:,.0f}",
              "--" if pd.isna(r["gain"]) else f"{r['gain']:.2f}"] for r in rows]
    save(folder, rows, "lrrr", [["Config.", WALL_MIN, COST, "Gain"]], [group])


def h4_pairings(folder: Path) -> None:
    d, rows = read_cost(folder, "dc"), []
    for config, servers, clients in (("8:2", "01 / 23", "01 / 23"), ("8:2-s02-s13", "02 / 13", "01 / 23"),
                                     ("8:2-s03-s12", "03 / 12", "01 / 23"), ("8:2-c02-c13", "01 / 23", "02 / 13"),
                                     ("8:2-c03-c12", "01 / 23", "03 / 12")):
        r = d.loc[config]
        rows.append(dict(config=config, server_pairs=servers, client_pairs=clients, runs=r["n"],
                         wall_min=r["wall_s"] / 60, wall_change_pct=100 * (r["wall_s"] / d.loc["8:2", "wall_s"] - 1),
                         barrier_pct=r["barrier_pct"]))
    group = [[r["server_pairs"], r["client_pairs"], f"{r['wall_min']:.1f}",
              f"{r['wall_change_pct']:+.2f}" if r["wall_change_pct"] else "0.00", f"{r['barrier_pct']:.1f}"]
             for r in rows]
    save(folder, rows, "ccrrr", [[r"\shortstack{Server pairs}", r"\shortstack{Client pairs}", WALL_MIN,
                                  r"\shortstack{Wall change (\%)}", BARRIER]], [group])


def h3_warming(folder: Path) -> None:
    """Simulated server events per thousand server instructions on Data Caching, difference from sequential (%)."""
    d = pd.read_csv(folder / "data" / "dc_warming.csv").set_index("metric")
    configs = ("8:8", "8:4", "8:4-half", "8:4-quarter", "8:4-packed", "8:4-packed-half", "8:4-packed-quarter", "8:2")
    rows, group = [], []
    for metric, label, digits in (("PrivateICacheMiss", "L1I misses", 1), ("PrivateDCacheMiss", "L1D misses", 1),
                                  ("SharedCacheMiss", "LLC misses", 1), ("DrainStoreBuffer", "Store-buffer drains", 0)):
        values = [d.loc[metric, f"{c}_vs_ref_pct"] for c in configs]
        rows.append(dict(metric=metric, **dict(zip(configs, values))))
        group.append([label, *(f"${v:+.{digits}f}$" for v in values)])
    save(folder, rows, "lrrrrrrrr",
         [["", "8:8", r"\multicolumn{3}{c}{Mixed 8:4}", r"\multicolumn{3}{c}{Same Role 8:4}", "8:2"],
          ["", "", "$Q$", "$Q/2$", "$Q/4$", "$Q$", "$Q/2$", "$Q/4$", "$Q$"]], [group])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "reproducibility/report", help="folder of the table folders")
    out = ap.parse_args().out
    imbalance(out / "table1-imbalance")
    h1_cost(out / "table3-h1-cost")
    h1_slices(out / "table4-h1-slices")
    dc16(out / "table5-dc16")
    h4_pairings(out / "table6-h4-pairings")
    h3_warming(out / "table7-h3-warming")


if __name__ == "__main__":
    main()
