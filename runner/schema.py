"""Configuration schema, JSON loader, and manifest validation for runner/."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

VALID_WORKLOADS = ("dc", "ws")
VALID_MODES = ("fw", "stat", "c2c", "val")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
# Catalog name of a prebuilt workload: <N>c/<kind> = N measured cores plus N phantom clients (2N vCPUs).
PREBUILT_RE = re.compile(r"^([0-9]+)c/(dc|ws)$")


class ConfigError(ValueError):
    """Raised when any JSON configuration file is invalid or inconsistent."""


@dataclass(frozen=True)
class PluginSpec:
    name: str
    so_md5: str
    checkpoint_conversion_md5: str
    has_coherence: bool


@dataclass(frozen=True)
class EnvConfig:
    work_dir: Path
    out_work_dir: Path
    builds_dir: Path
    qflex_dir: Path
    perf_script: Path
    perf_script_md5_prefix: str
    perf_python: Path
    container: str
    service_core: int
    starters: dict[str, Path]
    qemu_md5: dict[str, str]
    plugins: dict[str, PluginSpec]
    maps: dict[str, tuple[int, ...]]
    watchdog_stop_gb: int
    watchdog_interval_s: int
    perf_settle_s: int
    min_gb: dict[str, dict[str, int]]
    # Where to fetch a missing starter from: rclone path of its .tar.gz, per prebuilt workload (optional)
    starters_drive: dict[str, str] = field(default_factory=dict)
    staging_dir: Path = Path("/dev/shm")  # the archive is downloaded here, then unpacked into the starter folder
    download_threads: int = 1  # streams of the download and threads of the decompressor: all the cores
    rclone_flags: tuple[str, ...] = ()

    def drive_for(self, prebuilt: str) -> str | None:
        return self.starters_drive.get(prebuilt)

    def starter_for(self, prebuilt: str) -> Path:
        try:
            return self.starters[prebuilt]
        except KeyError:
            raise ConfigError(f"env.json: no starter for prebuilt workload '{prebuilt}' (section 'starters')") from None

    def min_gb_for(self, prebuilt: str, mode: str) -> int:
        try:
            return self.min_gb[prebuilt][mode]
        except KeyError:
            raise ConfigError(f"env.json: no disk.min_gb for '{prebuilt}' mode '{mode}'") from None

    def qemu_path(self, variant: str) -> Path:
        return self.builds_dir / "qemu" / f"qemu-{variant}"

    def plugin_so_path(self, plugin: str) -> Path:
        return self.builds_dir / "wormcache" / plugin / "libworm_cache.so"

    def plugin_cc_path(self, plugin: str) -> Path:
        return self.builds_dir / "wormcache" / plugin / "checkpoint_conversion"

    def plugin_param_path(self, plugin: str) -> Path:
        """parameter.rs the plugin was compiled with (kept by build_wormcache_variants.sh)."""
        return self.builds_dir / "wormcache" / plugin / "src" / "src" / "parameter.rs"


@dataclass(frozen=True)
class RunSpec:
    name: str
    workload: str
    map_name: str
    qemu: str
    plugin: str
    mode: str
    samples: int
    qstats: bool
    time_slice_ns: int | None
    sequential: bool
    max_partitions: int | None
    est_min: int
    prebuilt: str = ""  # "<N>c/<kind>"; empty means the 4c workload of `workload`

    def __post_init__(self) -> None:
        if not self.prebuilt:
            object.__setattr__(self, "prebuilt", f"4c/{self.workload}")

    @property
    def n_servers(self) -> int:
        """Measured (server) cores: the first N vCPUs; the other N are phantom clients."""
        m = PREBUILT_RE.match(self.prebuilt)
        if m is None:
            raise ConfigError(f"{self.name}: invalid prebuilt workload '{self.prebuilt}'")
        return int(m.group(1))

    @property
    def n_vcpus(self) -> int:
        return 2 * self.n_servers

    def base_qflex_args(self, out_work_dir: Path) -> list[str]:
        return [
            "--prebuilt-workload", self.prebuilt,
            "--working-folder", str(out_work_dir),
            "--experiment-name", self.name,
            "--llc-size-per-tile-mb", "2",
            "--no-unique",
        ]

    def mode_flags(self) -> list[str]:
        if self.sequential:
            return [
                "--quantum-size-ns", "2000",
                "--check-period-quantum-coeff", "265",
                "--no-parallel",
                "--sequential",
            ]
        flags = ["--quantum-size-ns", "10000", "--parallel"]
        if self.time_slice_ns is not None:
            flags.extend(["--time-slice-ns", str(self.time_slice_ns)])
        return flags

    def fw_cli_args(self, out_work_dir: Path) -> list[str]:
        """Full argument list for `qflex fw`."""
        args = [
            *self.base_qflex_args(out_work_dir),
            "--loadvm-name", "init_warmed",
            "--sample-size", str(self.samples),
            *self.mode_flags(),
        ]
        if self.qstats:
            args.extend(["--qstats-dir", "qstats"])
        return args

    def timing_cli_args(self, out_work_dir: Path) -> list[str]:
        """Argument list for `qflex partition`, `run-partition`, and `result` (no fw-only flags)."""
        return [
            *self.base_qflex_args(out_work_dir),
            *self.mode_flags(),
        ]

    def perf_args_lines(self, out_work_dir: Path) -> list[str]:
        """Lines written to <name>.args for `run_fw_perf.py`."""
        lines = [
            f"--prebuilt-workload {self.prebuilt}",
            f"--working-folder {out_work_dir}",
            f"--experiment-name {self.name}",
            "--quantum-size-ns 10000",
            "--llc-size-per-tile-mb 2",
            "--parallel",
            "--no-unique",
            "--loadvm-name init_warmed",
        ]
        if self.time_slice_ns is not None:
            lines.append(f"--time-slice-ns {self.time_slice_ns}")
        if self.qstats:
            lines.append("--qstats-dir qstats")
        lines.append(f"--sample-size {self.samples}")
        return lines


def _load_json(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Expected top-level JSON object in {path}")
    return data


def load_env_config(path: Path, out_work_override: Path | None = None) -> EnvConfig:
    raw = _load_json(path)
    try:
        paths = raw["paths"]
        docker = raw["docker"]
        starters_raw = raw["starters"]
        qemu_md5 = dict(raw["qemu_md5"])
        plugins_raw = raw["plugins"]
        maps_raw = raw["maps"]
        disk = raw["disk"]
    except KeyError as exc:
        raise ConfigError(f"Missing section {exc} in {path}") from exc

    plugins: dict[str, PluginSpec] = {}
    for pname, pdata in plugins_raw.items():
        plugins[pname] = PluginSpec(
            name=pname,
            so_md5=str(pdata["so_md5"]),
            checkpoint_conversion_md5=str(pdata["checkpoint_conversion_md5"]),
            has_coherence=bool(pdata["has_coherence"]),
        )

    maps: dict[str, tuple[int, ...]] = {}
    for mname, cores in maps_raw.items():
        if not isinstance(cores, list) or not all(isinstance(c, int) for c in cores) or not cores:
            raise ConfigError(f"Map '{mname}' must be a non-empty list of ints in {path}")
        maps[mname] = tuple(cores)

    starters = {k: Path(v) for k, v in starters_raw.items()}
    starters_drive = {str(k): str(v) for k, v in raw.get("starters_drive", {}).items()}
    for key in starters_drive:
        if key not in starters:
            raise ConfigError(f"{path}: starters_drive '{key}' has no entry in 'starters' (nowhere to unpack it)")
    download = raw.get("download", {})
    threads = download.get("threads")
    if threads is not None and (not isinstance(threads, int) or threads <= 0):
        raise ConfigError(f"{path}: download.threads must be a positive int or null (all the cores)")
    rclone_flags = download.get("rclone_flags", [])
    if not isinstance(rclone_flags, list) or not all(isinstance(f, str) for f in rclone_flags):
        raise ConfigError(f"{path}: download.rclone_flags must be a list of strings")
    out_dir = out_work_override if out_work_override is not None else Path(paths["out_work_dir"])

    return EnvConfig(
        work_dir=Path(paths["work_dir"]),
        out_work_dir=out_dir,
        builds_dir=Path(paths["builds_dir"]),
        qflex_dir=Path(paths["qflex_dir"]),
        perf_script=Path(paths["perf_script"]),
        perf_script_md5_prefix=str(paths["perf_script_md5_prefix"]),
        perf_python=Path(paths["perf_python"]),
        container=str(docker["container"]),
        service_core=int(docker["service_core"]),
        starters=starters,
        qemu_md5=qemu_md5,
        plugins=plugins,
        maps=maps,
        watchdog_stop_gb=int(disk["watchdog_stop_gb"]),
        watchdog_interval_s=int(disk["watchdog_interval_s"]),
        perf_settle_s=int(disk["perf_settle_s"]),
        min_gb={wl: {m: int(gb) for m, gb in modes.items()} for wl, modes in disk["min_gb"].items()},
        starters_drive=starters_drive,
        staging_dir=Path(download.get("staging_dir", "/dev/shm")),
        download_threads=threads if threads is not None else (os.cpu_count() or 1),
        rclone_flags=tuple(rclone_flags),
    )


def _parse_runs_file(path: Path, env: EnvConfig) -> list[RunSpec]:
    raw = _load_json(path)
    # "workload" and "prebuilt" at file level are the defaults of the runs; a run may name its own "workload" (and
    # "prebuilt"), so that one file can hold runs of both workloads, run in the order they are listed.
    file_wl = raw.get("workload")
    file_prebuilt = raw.get("prebuilt")
    runs_raw = raw.get("runs")
    if not isinstance(runs_raw, list) or not runs_raw:
        raise ConfigError(f"{path}: 'runs' must be a non-empty list")

    specs: list[RunSpec] = []
    for idx, item in enumerate(runs_raw):
        try:
            name = str(item["name"])
            map_name = str(item["map"])
            qemu = str(item["qemu"])
            plugin = str(item["plugin"])
            mode = str(item["mode"])
            samples = int(item["samples"])
            qstats = bool(item["qstats"])
            ts = item.get("time_slice_ns")
            time_slice_ns = int(ts) if ts is not None else None
            sequential = bool(item.get("sequential", False))
            mp = item.get("max_partitions")
            max_partitions = int(mp) if mp is not None else None
            est_min = int(item.get("est_min", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"{path} runs[{idx}]: invalid field ({exc})") from exc

        wl = item.get("workload", file_wl)
        if wl not in VALID_WORKLOADS:
            raise ConfigError(f"{path} runs[{idx}]: invalid workload '{wl}' (expected one of {VALID_WORKLOADS})")
        prebuilt = str(item.get("prebuilt", file_prebuilt if file_prebuilt is not None else f"4c/{wl}"))
        m_pre = PREBUILT_RE.match(prebuilt)
        if m_pre is None or m_pre.group(2) != wl:
            raise ConfigError(
                f"{path} runs[{idx}]: invalid 'prebuilt' '{prebuilt}' for workload '{wl}' (expected <N>c/{wl})"
            )
        n_vcpus = 2 * int(m_pre.group(1))

        if not NAME_RE.match(name):
            raise ConfigError(f"{path}: invalid run name '{name}'")
        if mode not in VALID_MODES:
            raise ConfigError(f"{name}: invalid mode '{mode}'")
        if map_name not in env.maps:
            raise ConfigError(f"{name}: unknown map '{map_name}'")
        if qemu not in env.qemu_md5:
            raise ConfigError(f"{name}: unknown qemu '{qemu}'")
        if plugin not in env.plugins:
            raise ConfigError(f"{name}: unknown plugin '{plugin}'")
        if samples <= 0:
            raise ConfigError(f"{name}: samples must be > 0")
        if len(env.maps[map_name]) != n_vcpus:
            raise ConfigError(
                f"{name}: map '{map_name}' has {len(env.maps[map_name])} vCPUs, "
                f"but {prebuilt} has {n_vcpus}"
            )
        if name.endswith("-coh") != env.plugins[plugin].has_coherence:
            raise ConfigError(f"{name}: '-coh' suffix must match a plugin with coherence counters ('{plugin}')")
        if sequential and (qemu != "orig" or qstats or time_slice_ns is not None):
            raise ConfigError(f"{name}: sequential runs must use qemu='orig', qstats=false, time_slice_ns=null")
        if mode in ("stat", "c2c") and sequential:
            raise ConfigError(f"{name}: perf modes do not support sequential")
        if mode == "val" and (max_partitions is None or max_partitions <= 0):
            raise ConfigError(f"{name}: val mode requires positive max_partitions")
        if qstats and qemu == "orig":
            raise ConfigError(f"{name}: qemu-orig does not support qstats")

        specs.append(
            RunSpec(
                name=name,
                workload=wl,
                map_name=map_name,
                qemu=qemu,
                plugin=plugin,
                mode=mode,
                samples=samples,
                qstats=qstats,
                time_slice_ns=time_slice_ns,
                sequential=sequential,
                max_partitions=max_partitions,
                est_min=est_min,
                prebuilt=prebuilt,
            )
        )
    return specs


def load_configs(
    run_files: list[Path],
    env_path: Path,
    out_work_override: Path | None = None,
) -> tuple[EnvConfig, list[RunSpec]]:
    if not run_files:
        raise ConfigError("At least one run config JSON file must be provided")
    env = load_env_config(env_path, out_work_override=out_work_override)
    all_runs: list[RunSpec] = []
    for rf in run_files:
        all_runs.extend(_parse_runs_file(rf, env))

    seen: set[str] = set()
    for run in all_runs:
        if run.name in seen:
            raise ConfigError(f"Duplicate run name in manifest: {run.name}")
        seen.add(run.name)
    return env, all_runs
