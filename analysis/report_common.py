"""Shared code of the report_*.py scripts (the columns of a run list are in analysis/README.md)."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
QFLEX = Path(os.environ.get("QFLEX_DIR", ROOT / "qflex"))  # for its result.py
TABLES = ROOT / "analysis-results"


def tables_dir(runs: str, workload: str | None = None) -> Path:
    folder = TABLES / Path(runs).stem
    return folder if workload is None else folder / workload / "4c"


def add_runs(ap: argparse.ArgumentParser, required: bool = True) -> None:
    ap.add_argument("--runs", required=required,
                    help="CSV list of the runs to analyse, e.g. analysis/runs/final.csv; its name is the output "
                         "folder analysis-results/<name>/")


def default_path(ap: argparse.ArgumentParser, args: argparse.Namespace, value: str | None,
                 workload: str | None = None, name: str = "") -> str:
    if value:
        return value
    if not args.runs:
        ap.error("--runs is needed for the default paths")
    folder = tables_dir(args.runs, workload)
    return str(folder / name if name else folder)


def base_parser(doc: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_runs(ap)
    ap.add_argument("--results", required=True, help="folder with the experiments, e.g. results")
    ap.add_argument("--out", required=True,
                    help="folder of the tables, e.g. analysis-results/<name of --runs>/<workload>/4c")
    ap.add_argument("--workload", required=True, choices=("ws", "dc"), help="workload of the runs")
    ap.add_argument("--configs", help="only these configurations, e.g. 8:8,8:2 (all if not given)")
    return ap


def load_runs(args: argparse.Namespace) -> pd.DataFrame:
    runs = pd.read_csv(args.runs, dtype=str, keep_default_na=False)
    runs = runs[(runs["use"].str.lower() == "yes") & (runs["workload"] == args.workload)].copy()
    if runs.empty:
        sys.exit(f"Error: no runs of the workload {args.workload} in {args.runs}")
    if args.configs:
        wanted = [c.strip() for c in args.configs.split(",")]
        missing = set(wanted) - set(runs["config"])
        if missing:
            sys.exit(f"Error: no runs for {sorted(missing)} in {args.runs}")
        runs = runs[runs["config"].isin(wanted)]
    if runs["label"].duplicated().any():
        sys.exit(f"Error: duplicated labels in {args.runs}")
    runs["host_cores"] = runs["host_cores"].astype(int)
    runs["ckpt"] = runs["ckpt"].astype(int)
    runs["path"] = [Path(args.results) / e for e in runs["experiment"]]
    for label, path in zip(runs["label"], runs["path"]):
        if not path.is_dir():
            sys.exit(f"Error: run {label}: no folder {path}")
    return runs.reset_index(drop=True)


def configs_in_order(runs: pd.DataFrame) -> list[str]:
    return list(dict.fromkeys(runs["config"]))


def server_vcpus(path: Path) -> list[int]:
    # row i of core_info.csv is vCPU i
    info = pd.read_csv(path / "cfg/core_info.csv")
    return [i for i, m in enumerate(info["model_type"]) if m == "ipc-model"]


def walltime_runs(runs: pd.DataFrame) -> pd.DataFrame:
    if "walltime" not in runs.columns:
        sys.exit("Error: the run list has no walltime column")
    keep = runs["walltime"].str.lower() == "yes"
    if (~keep).any():
        print(f"Left out (walltime=no): {', '.join(runs.loc[~keep, 'label'])}")
    return runs[keep]


def simulation_runs(runs: pd.DataFrame) -> pd.DataFrame:
    if "perf_dir" not in runs.columns:
        sys.exit("Error: the run list has no perf_dir column")
    keep = runs["perf_dir"] == ""
    if (~keep).any():
        print(f"Left out (run under perf): {', '.join(runs.loc[~keep, 'label'])}")
    return runs[keep]


def timing_path(run: pd.Series, results: str) -> Path:
    return Path(results) / run["timing_csv"] if run["timing_csv"] else run["path"] / "timing.csv"


def qstats_json(run: pd.Series, out: str) -> dict | None:
    qdir = run["path"] / "run/qstats"
    if not (qdir / "meta.txt").is_file():
        return None
    target = Path(out) / "qstats" / f"{run['label']}.json"
    newest = max(f.stat().st_mtime for f in qdir.iterdir())
    if not target.is_file() or target.stat().st_mtime < newest:
        target.parent.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(ROOT / "analysis/qstats_analyze.py"), str(qdir), "--json", str(target)]
        final = run["path"] / "run/statistics.final.csv"
        if final.is_file():
            cmd += ["--statistics-final", str(final)]
        done = subprocess.run(cmd, capture_output=True, text=True)
        if not target.is_file():
            sys.exit(f"Error: qstats_analyze.py failed on {qdir}:\n{done.stderr[-2000:]}")
    return json.loads(target.read_text())


def mean_sd(values) -> tuple[float, float, int]:
    v = np.asarray([x for x in values if not pd.isna(x)], dtype=float)
    if len(v) == 0:
        return float("nan"), float("nan"), 0
    return float(v.mean()), float(v.std(ddof=1)) if len(v) >= 3 else float("nan"), len(v)


def fmt(mean: float, sd: float = float("nan"), digits: int = 2) -> str:
    if pd.isna(mean):
        return "–"
    text = f"{mean:,.{digits}f}"
    return text if pd.isna(sd) else f"{text} ± {sd:,.{digits}f}"


def _tex(s) -> str:
    s = str(s)
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("_", r"\_"), ("#", r"\#"),
                 ("±", r"$\pm$"), ("–", "--"), ("µ", r"$\mu$"), ("<", "$<$"), (">", "$>$")):
        s = s.replace(a, b)
    return s


def save_table(out: str, name: str, raw: pd.DataFrame, shown: pd.DataFrame, caption: str) -> None:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    raw.to_csv(folder / f"{name}.csv", index=False)
    head = list(shown.columns)
    rows = [[str(x) for x in r] for r in shown.itertuples(index=False)]
    md = [f"**{caption}**", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    md += ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in rows]
    (folder / f"{name}.md").write_text("\n".join(md) + "\n")
    tex = [r"\begin{table}", r"\centering", r"\caption{" + _tex(caption) + "}", r"\label{tab:" + name + "}",
           r"\begin{tabular}{" + "l" + "r" * (len(head) - 1) + "}", r"\toprule",
           " & ".join(_tex(h) for h in head) + r" \\", r"\midrule"]
    tex += [" & ".join(_tex(c) for c in r) + r" \\" for r in rows]
    tex += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    (folder / f"{name}.tex").write_text("\n".join(tex) + "\n")
    print_table(head, rows, caption)
    print(f"Wrote {folder / name}.csv, .md, .tex\n")


def print_table(head: list[str], rows: list[list[str]], caption: str) -> None:
    console = Console(width=None if sys.stdout.isatty() else 200)
    table = Table(title=escape(caption), title_justify="left", box=box.ROUNDED, show_lines=False)
    for i, h in enumerate(head):
        table.add_column(escape(h), justify="left" if i == 0 else "right", style="cyan" if i == 0 else None, overflow="fold")
    for r in rows:
        table.add_row(*[escape(c) for c in r])
    console.print(table, highlight=False)
