#!/usr/bin/env python3
"""CLI entry point for the QFlex WormCache experiment runner."""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

# Support both `python3 runner/main.py` and `python3 -m runner.main`
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from runner.engine import DiskWatchdog, RunnerEngine, RunnerError, log, preflight
from runner.schema import ConfigError, EnvConfig, RunSpec, load_configs
from runner.validators import ValidationError

DEFAULT_ENV_PATH = Path(__file__).resolve().parent / "configs" / "env.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="runner/main.py",
        description=(
            "Execute all runs defined in one or more run config JSON files using the "
            "WormCache plugins of the env config. Resumable: completed runs (with DONE) are "
            "skipped, and any incomplete interrupted run is cleaned and re-executed."
        ),
    )
    parser.add_argument(
        "configs",
        nargs="+",
        type=Path,
        help="Run config JSON file(s) to execute: runner/configs/<workload>/<N>c.json (e.g. runner/configs/dc/4c.json)",
    )
    parser.add_argument(
        "--env",
        type=Path,
        default=DEFAULT_ENV_PATH,
        help=f"Environment config JSON (default: {DEFAULT_ENV_PATH})",
    )
    parser.add_argument(
        "-o",
        "--out-work",
        type=Path,
        default=None,
        help="Output working folder (default: out_work_dir from env.json)",
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Print runs with current status and run preflight checks only",
    )
    parser.add_argument(
        "--no-download",
        action="store_true",
        help=(
            "Do not fetch the starters from Google Drive (env.json 'starters_drive'): a missing starter is an error "
            "and no starter is deleted. By default a starter that is missing is downloaded, replacing the others."
        ),
    )
    parser.add_argument(
        "--allow-running-qemu",
        action="store_true",
        help=(
            "Start even if a QEMU or perf process is already running, to run beside another runner. Give the runs "
            "maps on different host cores, and enough free disk for both."
        ),
    )
    parser.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="List runs with current status and exit",
    )
    return parser


def _run_status(env: EnvConfig, spec: RunSpec) -> str:
    if (env.out_work_dir / "results" / spec.name / "DONE").exists():
        return "DONE"
    if (env.out_work_dir / "experiments" / spec.name).exists() or (
        env.out_work_dir / "results" / spec.name
    ).exists():
        return "INCOMPLETE (will clean & rerun)"
    return "pending"


def _format_duration(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins}m"


def print_manifest(env: EnvConfig, runs: list[RunSpec]) -> None:
    hdr = (
        f"{'RUN':<56} {'WL':<6} {'MAP':<11} {'QEMU':<6} "
        f"{'PLUG':<7} {'MODE':<4} {'CKPT':<4} {'QST':<3} {'EST':>5}  {'STATUS'}"
    )
    print(hdr)
    print("-" * len(hdr))
    pending_min = 0
    done_cnt = 0
    incomplete_cnt = 0
    for r in runs:
        st = _run_status(env, r)
        if st == "DONE":
            done_cnt += 1
        else:
            pending_min += r.est_min
            if st.startswith("INCOMPLETE"):
                incomplete_cnt += 1
        print(
            f"{r.name:<56} {r.prebuilt:<6} {r.map_name:<11} {r.qemu:<6} "
            f"{r.plugin:<7} {r.mode:<4} {r.samples:<4} {'yes' if r.qstats else 'no':<3} "
            f"{r.est_min:>4}m  {st}"
        )
    inc_note = f", {incomplete_cnt} incomplete" if incomplete_cnt else ""
    print(
        f"\nRuns: {len(runs)} total ({done_cnt} DONE, {len(runs) - done_cnt} remaining{inc_note}, "
        f"est. remaining ~{_format_duration(pending_min)}) -> {env.out_work_dir}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        env, runs = load_configs(args.configs, env_path=args.env, out_work_override=args.out_work)
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.list:
        print_manifest(env, runs)
        return 0

    if args.dry_run:
        print_manifest(env, runs)
        print()
        errs = preflight(env, runs, dry_run=True, download=not args.no_download)
        return 1 if errs else 0

    errs = preflight(
        env, runs, dry_run=False, download=not args.no_download, allow_running_qemu=args.allow_running_qemu
    )
    if errs:
        print(f"ERROR: preflight failed with {len(errs)} error(s).", file=sys.stderr)
        return 1

    engine = RunnerEngine(env, download=not args.no_download)
    engine.ensure_output_workspace()
    watchdog = DiskWatchdog(env)
    watchdog.start()

    def _handle_signal(signum: int, _frame: object) -> None:
        log(f"Received signal {signum}, stopping runner cleanly.")
        watchdog.stop()
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    executed = 0
    skipped = 0
    try:
        log(f"Starting runner: {len(runs)} runs -> {env.out_work_dir}")
        for spec in runs:
            if engine.run_one(spec):
                executed += 1
            else:
                skipped += 1
        log(f"ALL DONE (executed={executed}, skipped={skipped}) in {env.out_work_dir}")
        return 0
    except (RunnerError, ValidationError) as exc:
        log(f"ERROR: {exc}")
        return 1
    finally:
        watchdog.stop()


if __name__ == "__main__":
    raise SystemExit(main())
