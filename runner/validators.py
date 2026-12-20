"""Native Python validators for binaries, core maps, statistics, qstats, perf, and timing."""

from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

COHERENCE_COLS = (
    "PrivateCacheCoherenceMiss",
    "PrivateICacheCoherenceMiss",
    "PrivateDCacheCoherenceMiss",
)


class ValidationError(RuntimeError):
    """Raised when an input or output artifact fails validation."""


@dataclass(frozen=True)
class StatsSummary:
    server_instructions: float
    coh_total: int | None = None
    coh_l1i: int | None = None
    coh_l1d: int | None = None


def md5_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def binary_contains_bytes(path: Path, needle: bytes, chunk_size: int = 1024 * 1024) -> bool:
    overlap = len(needle) - 1
    prev = b""
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            buf = prev + chunk
            if needle in buf:
                return True
            prev = buf[-overlap:] if overlap > 0 else b""
    return False


def rewrite_core_info(csv_text: str, host_cores: tuple[int, ...]) -> str:
    """Replace column 0 (host_core_idx) of core_info.csv while preserving header and remaining columns."""
    lines = [ln for ln in csv_text.splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValidationError("core_info.csv has no data rows")
    header = lines[0]
    data_lines = lines[1:]
    if len(data_lines) != len(host_cores):
        raise ValidationError(
            f"core_info.csv has {len(data_lines)} vCPU rows, expected {len(host_cores)}"
        )
    out = [header]
    for core_idx, line in zip(host_cores, data_lines):
        cols = line.split(",")
        cols[0] = str(core_idx)
        out.append(",".join(cols))
    return "\n".join(out) + "\n"


def validate_core_info(
    run_csv_path: Path,
    starter_csv_path: Path,
    expected_cores: tuple[int, ...],
) -> None:
    run_lines = [ln for ln in run_csv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    starter_lines = [ln for ln in starter_csv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if len(run_lines) != len(starter_lines) or len(run_lines) != len(expected_cores) + 1:
        raise ValidationError(f"core_info.csv row count mismatch in {run_csv_path}")
    if run_lines[0] != starter_lines[0]:
        raise ValidationError(f"core_info.csv header mismatch in {run_csv_path}")
    for idx, (r_line, s_line, exp_core) in enumerate(zip(run_lines[1:], starter_lines[1:], expected_cores)):
        r_cols = r_line.split(",")
        s_cols = s_line.split(",")
        if r_cols[0] != str(exp_core):
            raise ValidationError(f"Row {idx}: host_core_idx={r_cols[0]}, expected {exp_core}")
        if r_cols[1:] != s_cols[1:]:
            raise ValidationError(f"Row {idx}: coefficients differ from starter in {run_csv_path}")


def validate_statistics_csv(path: Path, expect_coherence: bool, n_servers: int = 4) -> StatsSummary:
    """n_servers = measured cores (the first n_servers core_id); 4 for the 4c workloads, 8 for 8c."""
    if not path.is_file():
        raise ValidationError(f"statistics.final.csv missing: {path}")
    with path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValidationError(f"statistics.final.csv is empty: {path}")

    server_ins = sum(float(r["Instruction"] or 0.0) for r in rows if int(r["core_id"]) < n_servers)
    if server_ins <= 0:
        raise ValidationError(f"No instructions recorded on server cores 0-{n_servers - 1} in {path}")

    present = [col in rows[0] for col in COHERENCE_COLS]
    if not expect_coherence:
        if any(present):
            raise ValidationError(f"Unexpected coherence-miss columns in standard run {path}")
        return StatsSummary(server_instructions=server_ins)

    if not all(present):
        raise ValidationError(f"Missing coherence-miss columns in {path}")
    total, l1i, l1d = (sum(int(float(r[col] or 0.0)) for r in rows) for col in COHERENCE_COLS)
    if total <= 0 or (l1i + l1d) != total:
        raise ValidationError(
            f"Invalid coherence counters in {path}: total={total}, L1I={l1i}, L1D={l1d}"
        )
    return StatsSummary(
        server_instructions=server_ins,
        coh_total=total,
        coh_l1i=l1i,
        coh_l1d=l1d,
    )


def validate_qstats_dir(qstats_dir: Path, core_info_csv: Path) -> tuple[int, int]:
    """Validate qstats directory; returns (host_thread_count, host_0_data_rows)."""
    lines = [ln for ln in core_info_csv.read_text(encoding="utf-8").splitlines() if ln.strip()]
    unique_hosts = {ln.split(",")[0] for ln in lines[1:]}
    want = len(unique_hosts)

    threads_csv = qstats_dir / "threads.csv"
    if not threads_csv.is_file() or threads_csv.stat().st_size == 0:
        raise ValidationError(f"Missing or empty {threads_csv}")

    host_files = sorted(qstats_dir.glob("host_*.csv"))
    vcpu_files = sorted(qstats_dir.glob("vcpu_*.csv"))
    if len(host_files) != want or len(vcpu_files) != want:
        raise ValidationError(
            f"qstats in {qstats_dir}: expected {want} host/vcpu csv files, "
            f"got {len(host_files)} host and {len(vcpu_files)} vcpu"
        )
    for fpath in [*host_files, *vcpu_files]:
        with fpath.open("r", encoding="utf-8") as fh:
            first_two = [fh.readline(), fh.readline()]
        if not first_two[0] or not first_two[1]:
            raise ValidationError(f"qstats file has no data rows: {fpath}")

    host0 = qstats_dir / "host_0.csv"
    host0_rows = 0
    if host0.is_file():
        with host0.open("r", encoding="utf-8") as fh:
            host0_rows = sum(1 for _ in fh) - 1
    return want, host0_rows


def validate_perf_output(perf_dir: Path, mode: str) -> None:
    if not perf_dir.is_dir():
        raise ValidationError(f"Perf output directory missing: {perf_dir}")
    if mode == "stat":
        per_ksi = perf_dir / "perf_per_ksi.csv"
        if not per_ksi.is_file() or "read_hitm" not in per_ksi.read_text(encoding="utf-8"):
            raise ValidationError(f"No read_hitm counts in {per_ksi}")
    elif mode == "c2c":
        c2c_data = perf_dir / "c2c.data"
        c2c_report = perf_dir / "c2c_report.txt"
        if not c2c_data.is_file() or c2c_data.stat().st_size == 0:
            raise ValidationError(f"Missing or empty {c2c_data}")
        if not c2c_report.is_file():
            raise ValidationError(f"Missing {c2c_report}")
        report_text = c2c_report.read_text(encoding="utf-8", errors="replace")
        if not re.search(r"^\s*Total records\s*:\s*[1-9]", report_text, re.MULTILINE):
            raise ValidationError(f"No c2c records found in {c2c_report}")
    else:
        raise ValidationError(f"Unexpected perf mode: {mode}")


def validate_timing_csv(timing_csv: Path, expected_samples: int) -> int:
    if not timing_csv.is_file():
        raise ValidationError(f"Missing timing.csv: {timing_csv}")
    with timing_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            raise ValidationError(f"Empty timing.csv: {timing_csv}")
        ckpts = {row[0] for row in reader if row and row[0]}
    if len(ckpts) != expected_samples:
        raise ValidationError(
            f"timing.csv has {len(ckpts)} unique checkpoints, expected {expected_samples}"
        )
    return len(ckpts)
