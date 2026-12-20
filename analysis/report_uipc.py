#!/usr/bin/env python3
"""
U-IPC of the checkpoints simulated in detail (timing.csv of `./qflex result`), every run against --reference.

The checkpoints are treated as independent samples. A difference smaller than the margin (half width of its confidence
interval) is "no visible difference", never "equal".
"""

import sys

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp, norm

from report_common import QFLEX, base_parser, load_runs, save_table, timing_path

sys.path.insert(0, str(QFLEX))
from result import (
    FREQ_GHZ,
    INTERVAL,
    load_sampling_unit,
)  # noqa: E402


def parse_cores(text: str) -> list[int]:
    out = []
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out += range(int(lo), int(hi or lo) + 1)
    return out


def samples_of(path, unit_size: int, index: int, cores: list[int]) -> np.ndarray:
    insns, _ = load_sampling_unit(str(path), unit_size, index)
    return insns[:, cores].sum(axis=1) / (INTERVAL * unit_size * FREQ_GHZ)


def main():
    ap = base_parser(__doc__)
    ap.add_argument("--reference", required=True, help="configuration compared against, e.g. seq-val")
    ap.add_argument("--confidence", type=float, required=True, help="confidence level in percent, e.g. 95.0")
    ap.add_argument(
        "--cores", required=True, help="vCPUs whose U-IPC is summed (the servers), e.g. 0-3"
    )
    ap.add_argument("--unit-size", type=int, required=True, help="e.g. 1")
    ap.add_argument("--index", type=int, required=True, help="e.g. 2")
    args = ap.parse_args()
    z = norm.ppf(0.5 + args.confidence / 200)
    cores = parse_cores(args.cores)
    runs = load_runs(args)
    data = {}
    for _, r in runs.iterrows():
        path = timing_path(r, args.results)
        if path.is_file():
            data[r["label"]] = (
                r["config"],
                samples_of(path, args.unit_size, args.index, cores),
            )
    ref_samples = [s for c, s in data.values() if c == args.reference]
    if not data or not ref_samples:
        print(
            f"No timing.csv of {args.reference} or of the other runs (they come from the runs C and S): "
            f"no table written"
        )
        return
    ref_all = np.concatenate(ref_samples)
    raw, shown = [], []
    for label, (config, x) in data.items():
        m, sd, n = x.mean(), x.std(ddof=1), len(x)
        err = z * sd / np.sqrt(n) / m * 100
        row = {
            "label": label,
            "config": config,
            "n": n,
            "uipc_mean": m,
            "uipc_sd": sd,
            "error_pct": err,
        }
        disp = {
            "Run": label,
            "Config": config,
            "Checkpoints": n,
            "U-IPC": f"{m:.3f} ± {sd:.3f}",
            "Error of the mean": f"±{err:.1f}%", 
        }
        if config != args.reference:
            diff = (m / ref_all.mean() - 1) * 100
            margin = (
                z
                * np.sqrt(sd**2 / n + ref_all.var(ddof=1) / len(ref_all))
                / ref_all.mean()
                * 100
            )
            ks = ks_2samp(x, ref_all).pvalue
            verdict = (
                "visible difference" if abs(diff) > margin else "no visible difference"
            )
            row.update(diff_pct=diff, margin_pct=margin, ks_p=ks, verdict=verdict)
            disp.update(
                {
                    f"Difference vs {args.reference}": f"{diff:+.1f}% ± {margin:.1f}%",
                    "KS p-value": f"{ks:.2f}",
                    "Result": verdict,
                }
            )
        raw.append(row)
        shown.append(disp)
    shown = pd.DataFrame(shown).fillna("–")
    save_table(
        args.out,
        "uipc",
        pd.DataFrame(raw),
        shown,
        f"U-IPC of the servers over the checkpoints, {args.confidence:g}% confidence. "
        f"No visible difference means smaller than the margin, not equal",
    )


if __name__ == "__main__":
    main()
