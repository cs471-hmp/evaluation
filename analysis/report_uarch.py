#!/usr/bin/env python3
"""
Warmed state of the checkpoints: % of entries in common between checkpoints taken at the same simulated time
(similarity), how full the structures are (occupancy), and the same comparison with the checkpoints shifted
(sensitivity: can the test see a difference?).

The range of the baseline is leave-one-out. The checkpoints are correlated inside a run: what counts is the number of
runs.
"""

import itertools
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from report_common import base_parser, load_runs, save_table, simulation_runs
from uarch_decode import STRUCTURES, load, occupancy, similarity

JOBS = os.cpu_count() or 1


def mean_sim(sims: list[dict], key: str) -> float:
    return float(np.nanmean([s[key] for s in sims]))


def by_config(pairs: list[tuple[str, str]]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for label, config in pairs:
        groups.setdefault(config, []).append(label)
    return groups


def mean_range(values: list[float], fmt: str) -> str:
    m = float(np.mean(values))
    text = format(m, fmt)
    return text if len(values) == 1 else f"{text} ({format(min(values), fmt)}–{format(max(values), fmt)})"


def sims_at(snaps: dict) -> dict:
    return {(a, b): similarity(snaps[a], snaps[b]) for a, b in itertools.combinations(snaps, 2)}


def load_and_compare(runs, n: int, pool):
    """
    Decodes the first n checkpoints of every run (a run without them is left out), then compares every pair of runs,
    checkpoint k of one with checkpoint k of the other. Returns the checkpoints, {label: [n checkpoints]}, and the
    similarities, {(label a, label b): [n similarities]}.
    """
    todo = []
    for _, r in runs.iterrows():
        folders = [r["path"] / f"run/snapshot_{k}.uarch" for k in range(n)]
        if not all(f.is_dir() for f in folders):
            print(f"Run {r['label']}: checkpoints missing, left out", file=sys.stderr)
            continue
        todo.append((r["label"], folders))
    flat = [f for _, folders in todo for f in folders]
    decoded = iter(pool.map(load, flat, chunksize=max(1, len(flat) // (4 * JOBS))))
    data = {}
    for label, folders in todo:
        data[label] = [next(decoded) for _ in folders]
        print("loaded", label, flush=True)
    per_k = list(pool.map(sims_at, [{label: xs[k] for label, xs in data.items()} for k in range(n)]))
    sims = {(a, b): [per_k[k][a, b] for k in range(n)] for a, b in itertools.combinations(data, 2)}
    return data, sims


def main():
    ap = base_parser(__doc__)
    ap.add_argument("--baseline", required=True, help="baseline configuration, e.g. 8:8")
    ap.add_argument("--reference", required=True, help="reference configuration, e.g. seq")
    args = ap.parse_args()
    runs = simulation_runs(load_runs(args))
    # checkpoint k is the same simulated time only if the runs save equally often: not true for the -val runs
    n = int(runs["ckpt"].min())
    with ProcessPoolExecutor(JOBS) as pool:
        data, sims = load_and_compare(runs, n, pool)
    runs = runs[runs["label"].isin(data)]
    base = [l for l, c in zip(runs["label"], runs["config"]) if c == args.baseline]
    ref = [l for l, c in zip(runs["label"], runs["config"]) if c == args.reference]
    others = by_config([(l, c) for l, c in zip(runs["label"], runs["config"]) if c != args.baseline])
    if len(base) < 3:
        sys.exit("Error: at least 3 baseline runs are needed")
    get = lambda a, b: sims[(a, b)] if (a, b) in sims else sims[(b, a)]
    same = max(abs(v - 100) for k in range(n) for v in similarity(data[base[0]][k], data[base[0]][k]).values())
    if same > 1e-9:
        sys.exit("Error: a checkpoint is not 100% equal to itself")

    # similarity. loo: each baseline run vs the others, br: baseline vs reference,
    # v and w: each run of a configuration vs the baseline and vs the reference
    raw, shown, per_run = [], [], []
    for s in STRUCTURES:
        loo = [np.mean([mean_sim(get(a, b), s) for b in base if b != a]) for a in base]
        row = {"structure": s, "baseline_min": min(loo), "baseline_max": max(loo)}
        disp = {"Structure": s, f"{args.baseline} vs {args.baseline} (n={len(base)})": f"{min(loo):.1f}–{max(loo):.1f}"}
        if ref:
            br = [np.mean([mean_sim(get(b, r), s) for r in ref]) for b in base]
            row.update(base_ref_min=min(br), base_ref_max=max(br))
            disp[f"{args.baseline} vs {args.reference}"] = f"{min(br):.1f}–{max(br):.1f}"
        for config, labels in others.items():
            v = [float(np.mean([mean_sim(get(l, b), s) for b in base])) for l in labels]
            m = float(np.mean(v))
            row.update({f"{config}_vs_base": m, f"{config}_vs_base_min": min(v), f"{config}_vs_base_max": max(v),
                        f"{config}_n": len(v)})
            disp[f"{config} vs {args.baseline} (n={len(v)})"] = f"{mean_range(v, '.1f')}{'' if m >= min(loo) else '*'}"
            w = [float("nan")] * len(labels)
            if ref and config != args.reference:
                w = [float(np.mean([mean_sim(get(l, r), s) for r in ref])) for l in labels]
                mw = float(np.mean(w))
                row.update({f"{config}_vs_ref": mw, f"{config}_vs_ref_min": min(w), f"{config}_vs_ref_max": max(w)})
                disp[f"{config} vs {args.reference}"] = f"{mean_range(w, '.1f')}{'' if mw >= min(br) else '*'}"
            per_run += [{"structure": s, "label": l, "config": config, "vs_base": x, "vs_ref": y}
                        for l, x, y in zip(labels, v, w)]
        raw.append(row)
        shown.append(disp)
    save_table(args.out, "similarity", pd.DataFrame(raw), pd.DataFrame(shown),
               "Entries in common (%) between checkpoints at the same simulated time, mean over the checkpoints; "
               "several runs: mean (range). *: mean below the lowest value of the baseline runs")
    pd.DataFrame(per_run).to_csv(f"{args.out}/similarity_per_run.csv", index=False)

    # occupancy, mean over the checkpoints of each run
    occ = {l: pd.DataFrame([occupancy(x) for x in xs]).mean() for l, xs in data.items()}
    raw, shown, per_run = [], [], []
    for k in occ[base[0]].index:
        e = [occ[l][k] for l in base]
        row = {"metric": k, "baseline_min": min(e), "baseline_max": max(e)}
        disp = {"Metric": k, f"{args.baseline} range (n={len(base)})": f"{min(e):,.1f}–{max(e):,.1f}"}
        for config, labels in others.items():
            v = [float(occ[l][k]) for l in labels]
            m = float(np.mean(v))
            row.update({config: m, f"{config}_min": min(v), f"{config}_max": max(v), f"{config}_n": len(v)})
            disp[f"{config} (n={len(v)})"] = f"{mean_range(v, ',.1f')}{'' if min(e) <= m <= max(e) else '*'}"
            per_run += [{"metric": k, "label": l, "config": config, "value": x} for l, x in zip(labels, v)]
        raw.append(row)
        shown.append(disp)
    save_table(args.out, "occupancy", pd.DataFrame(raw), pd.DataFrame(shown),
               "State of the structures, mean over the checkpoints; several runs: mean (range). "
               "*: mean outside the range of the baseline runs")
    pd.DataFrame(per_run).to_csv(f"{args.out}/occupancy_per_run.csv", index=False)

    # sensitivity: if shifting one run by d checkpoints does not lower the %, the structure cannot show a difference
    raw, shown = [], []
    for s in STRUCTURES:
        aligned = np.mean([mean_sim(get(a, b), s) for a, b in itertools.combinations(base, 2)])
        row = {"structure": s, "same_time": aligned}
        disp = {"Structure": s, "Same time": f"{aligned:.1f}"}
        for d in (1, 5):
            v = np.mean([similarity(data[a][k], data[b][k + d])[s] for a, b in itertools.permutations(base, 2) for k in range(n - d)])
            row[f"shift_{d}"] = v
            disp[f"Shifted by {d}"] = f"{v:.1f}"
        raw.append(row)
        shown.append(disp)
    save_table(args.out, "sensitivity", pd.DataFrame(raw), pd.DataFrame(shown),
               f"Can the test see a difference? Entries in common (%) between {args.baseline} runs, same checkpoint or shifted")


if __name__ == "__main__":
    main()
