"""Execution engine, preflight verification, disk watchdog, and summary writer."""

from __future__ import annotations

import csv
import datetime as dt
import filecmp
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from runner.schema import EnvConfig, PluginSpec, RunSpec
from runner.starters import StarterError, StarterStore, starter_complete
from runner.validators import (
    StatsSummary,
    ValidationError,
    binary_contains_bytes,
    md5_file,
    rewrite_core_info,
    validate_core_info,
    validate_perf_output,
    validate_qstats_dir,
    validate_statistics_csv,
    validate_timing_csv,
)

COHERENCE_SYMBOL = b"PrivateCacheCoherenceMiss"

SUMMARY_FIELDS = [
    "timestamp",
    "name",
    "workload",
    "mode",
    "map",
    "qemu",
    "plugin",
    "samples",
    "wall_s",
    "server_ins",
    "coh_total",
    "coh_l1i",
    "coh_l1d",
    "qemu_md5",
    "plugin_md5",
    "perf_dir",
    "status",
]


class RunnerError(RuntimeError):
    """Raised when a run or preflight check fails."""


def log(msg: str) -> None:
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def free_gb(path: Path) -> int:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    return usage.free // (1024**3)


def _pgrep_active(pattern: str) -> bool:
    res = subprocess.run(
        ["pgrep", "-f", pattern],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return res.returncode == 0


class DiskWatchdog:
    """Daemon thread that stops QEMU inside the container if free disk drops <= stop_gb."""

    def __init__(self, env: EnvConfig) -> None:
        self.env = env
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="disk-watchdog")

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.wait(self.env.watchdog_interval_s):
            avail = free_gb(self.env.out_work_dir)
            if avail <= self.env.watchdog_stop_gb:
                log(
                    f"DISK ALMOST FULL ({avail} GB <= {self.env.watchdog_stop_gb} GB): "
                    f"stopping QEMU in {self.env.container}"
                )
                subprocess.run(
                    ["docker", "exec", self.env.container, "pkill", "-f", "qemu-system-aarch64"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                return


def plugin_param_error(env: EnvConfig, prebuilt: str, plugin: str) -> str | None:
    """Why `plugin` cannot run over the starter of `prebuilt` (None = OK).

    A WormCache plugin is compiled for one core count (CORE_COUNT, caches, DRAM controllers): it must have been
    built with the very parameter.rs of the starter it is installed over, or the run is silently wrong.
    """
    starter = env.starters[prebuilt]
    plugin_param = env.plugin_param_path(plugin)
    if not (starter / "cfg" / "parameter.rs").is_file():
        return f"Starter for {prebuilt}: {starter / 'cfg' / 'parameter.rs'} missing, cannot check plugin '{plugin}'"
    if not plugin_param.is_file():
        return f"Plugin '{plugin}': {plugin_param} missing, cannot verify it matches the {prebuilt} starter"
    if not filecmp.cmp(plugin_param, starter / "cfg" / "parameter.rs", shallow=False):
        return (
            f"Plugin '{plugin}' was built with another parameter.rs than the {prebuilt} starter "
            f"({starter / 'cfg'}): wrong core count?"
        )
    return None


def preflight(
    env: EnvConfig, runs: list[RunSpec], *, dry_run: bool, download: bool = True, allow_running_qemu: bool = False
) -> list[str]:
    """Run all read-only preflight checks. Returns list of failure messages (empty = OK).

    With `download`, a starter that is missing but has a Drive path in env.json is not an error: it is fetched by the
    run that needs it (only that its tools and its remote file are checked here).
    With `allow_running_qemu`, a QEMU or perf process already running is not an error (a second runner at the same time).
    """
    errors: list[str] = []

    def check(ok: bool, msg: str) -> None:
        if not ok:
            errors.append(msg)
            log(f"PREFLIGHT FAIL: {msg}")

    pending = [r for r in runs if not (env.out_work_dir / "results" / r.name / "DONE").exists()]
    need_pre = sorted({r.prebuilt for r in pending})
    need_qemus = {r.qemu for r in pending}
    need_plugins = {r.plugin for r in pending}
    need_perf = any(r.mode in ("stat", "c2c") for r in pending)

    docker_ok = (
        subprocess.run(
            ["docker", "exec", env.container, "true"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )
    check(docker_ok, f"Docker container '{env.container}' is not running")
    check((env.work_dir / "images").is_dir(), f"Prebuilt images directory missing: {env.work_dir / 'images'}")

    cli_cfg = env.qflex_dir / "typer_inputs" / "config.py"
    check(
        cli_cfg.is_file() and "time_slice_ns" in cli_cfg.read_text(encoding="utf-8", errors="replace"),
        f"CLI in {env.qflex_dir} does not support --time-slice-ns",
    )

    for qname in sorted(need_qemus):
        qpath = env.qemu_path(qname)
        exp_prefix = env.qemu_md5[qname]
        ok = qpath.is_file() and md5_file(qpath).startswith(exp_prefix)
        check(ok, f"{qpath} missing or MD5 does not start with {exp_prefix}")

    for pname in sorted(need_plugins):
        spec: PluginSpec = env.plugins[pname]
        so_path = env.plugin_so_path(pname)
        cc_path = env.plugin_cc_path(pname)
        check(
            so_path.is_file() and md5_file(so_path) == spec.so_md5,
            f"Plugin '{pname}' missing or MD5 != {spec.so_md5}: {so_path}",
        )
        if so_path.is_file():
            has_sym = binary_contains_bytes(so_path, COHERENCE_SYMBOL)
            if spec.has_coherence:
                check(has_sym, f"Plugin '{pname}' missing symbol {COHERENCE_SYMBOL.decode()}")
            else:
                check(not has_sym, f"Plugin '{pname}' unexpectedly has {COHERENCE_SYMBOL.decode()}")
        check(
            cc_path.is_file() and md5_file(cc_path) == spec.checkpoint_conversion_md5,
            f"checkpoint_conversion for '{pname}' missing or MD5 != {spec.checkpoint_conversion_md5}: {cc_path}",
        )

    if need_perf:
        check(
            env.perf_script.is_file() and md5_file(env.perf_script).startswith(env.perf_script_md5_prefix),
            f"{env.perf_script} missing or MD5 does not start with {env.perf_script_md5_prefix}",
        )
        check(env.perf_python.is_file(), f"Perf python interpreter missing: {env.perf_python}")

    store = StarterStore(env, log)
    for pre in need_pre:
        if pre not in env.starters:
            check(False, f"env.json has no starter for prebuilt workload '{pre}'")
            continue
        s = env.starters[pre]
        if starter_complete(s, pre):
            continue
        drive = env.drive_for(pre)
        if drive is None or not download:
            check(
                False,
                f"Starter for {pre} incomplete or missing at {s} (build it with starter_loop_generic.sh, "
                f"unpack it by hand, or set its Drive path in env.json 'starters_drive'"
                f"{'; downloads are disabled by --no-download' if drive is not None else ''})",
            )
            continue
        problems = store.tool_errors()
        if not problems:
            try:
                store.remote_size(drive)
            except StarterError as exc:
                problems.append(str(exc))
        for problem in problems:
            check(False, f"Starter for {pre} missing at {s} and cannot be downloaded from {drive}: {problem}")
        if not problems:
            log(f"Preflight: starter for {pre} missing at {s}, it will be downloaded from {drive}")

    for pre, pname in sorted({(r.prebuilt, r.plugin) for r in pending}):
        sp = env.starters.get(pre)
        if sp is None or not sp.is_dir():
            continue  # missing (reported above) or still to download (checked by run_one once it is there)
        err = plugin_param_error(env, pre, pname)
        check(err is None, err or "")

    if not dry_run and not allow_running_qemu:
        check(not _pgrep_active("qemu-system-aarch64"), "A QEMU process is already running")
        check(not _pgrep_active("run_fw_perf.py"), "A perf measurement is already running")

    avail = free_gb(env.out_work_dir)
    needs = ", ".join(
        f"{pre} >= {min(env.min_gb[pre].values())}-{max(env.min_gb[pre].values())} GB"
        for pre in need_pre if pre in env.min_gb
    )
    log(f"Preflight: free space on {env.out_work_dir} = {avail} GB (needs: {needs})")
    if not errors:
        log("Preflight OK.")
    return errors


class RunnerEngine:
    def __init__(self, env: EnvConfig, *, download: bool = True) -> None:
        self.env = env
        self.download = download  # False (--no-download): never fetch or delete a starter

    def _in_container(
        self,
        shell_cmd: str,
        *,
        stdin_text: str | None = None,
        capture: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        cmd = [
            "docker", "exec",
            *(["-i"] if stdin_text is not None else []),
            self.env.container,
            "taskset", "-c", str(self.env.service_core),
            "sh", "-c", shell_cmd,
        ]
        res = subprocess.run(
            cmd,
            input=stdin_text,
            text=True,
            capture_output=capture,
            check=False,
        )
        if res.returncode != 0:
            raise RunnerError(f"Container command failed (rc={res.returncode}): {shell_cmd}\n{res.stderr or ''}")
        return res

    def _qflex(self, subcmd: str, args: list[str], log_path: Path) -> int:
        inner = shlex.join(["exec", "./qflex", subcmd, *args])
        cmd = ["docker", "exec", "-w", "/home/dev/qflex", self.env.container, "bash", "-lc", inner]
        with log_path.open("w", encoding="utf-8") as fh:
            res = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, check=False)
        return res.returncode

    def _git_head_short(self) -> str:
        res = subprocess.run(
            ["git", "-C", str(self.env.qflex_dir), "rev-parse", "--short", "HEAD"],
            text=True,
            capture_output=True,
            check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else "unknown"

    def ensure_output_workspace(self) -> None:
        out = self.env.out_work_dir
        for sub in ("experiments", "results", "args", "perf_runs"):
            (out / sub).mkdir(parents=True, exist_ok=True)
        images_link = out / "images"
        if out.resolve() != self.env.work_dir.resolve() and not images_link.exists() and not images_link.is_symlink():
            images_link.symlink_to(self.env.work_dir / "images")

    def clean_incomplete(self, spec: RunSpec, starter: Path, exp_dir: Path, res_dir: Path) -> bool:
        """Remove partial artifacts from an interrupted run (without DONE). Returns True if anything was cleaned."""
        perf_partials: list[Path] = []
        if spec.mode in ("stat", "c2c"):
            perf_root = self.env.out_work_dir / "perf_runs"
            if perf_root.is_dir():
                perf_partials = sorted(perf_root.glob(f"{spec.name}-{spec.mode}-*"))

        if not exp_dir.exists() and not res_dir.exists() and not perf_partials:
            return False

        if exp_dir.resolve() == starter.resolve():
            raise RunnerError(f"Refusing to delete starter directory: {starter}")

        log(f"{spec.name}: found incomplete artifacts without DONE; cleaning before re-running")
        if exp_dir.exists():
            self._in_container(f"rm -rf {shlex.quote(str(exp_dir))}")
        if res_dir.exists():
            shutil.rmtree(res_dir)
        for pdir in perf_partials:
            shutil.rmtree(pdir)
        return True

    def _delete_starter(self, path: Path) -> None:
        """Delete a starter folder (never anything that holds the work folders, nor a symlink)."""
        env = self.env
        if path.is_symlink():
            raise RunnerError(f"Refusing to delete starter {path}: it is a symlink")
        real = path.resolve()
        for protected in (env.work_dir, env.out_work_dir, env.builds_dir, env.qflex_dir, Path.home()):
            prot = protected.resolve()
            if prot == real or real in prot.parents:
                raise RunnerError(f"Refusing to delete starter {path}: it contains {protected}")
        log(f"Deleting starter {path}")
        try:
            shutil.rmtree(path)
        except OSError:
            # built inside the container, so maybe not ours to remove from the host: same as for experiments/<name>
            self._in_container(f"rm -rf {shlex.quote(str(path))}")
        if path.exists():
            raise RunnerError(f"Could not delete starter {path}")
        log(f"Starter deleted, {free_gb(env.out_work_dir)} GB free")

    def ensure_starter(self, prebuilt: str) -> bool:
        """Make the starter of `prebuilt` available. Returns True if it had to be downloaded.

        Only one starter is kept: when the one of this run is missing, the others that can be downloaded again
        (they have a Drive path in env.json) are deleted to make room, then the right one is fetched from Drive.
        """
        env = self.env
        starter = env.starter_for(prebuilt)
        if starter_complete(starter, prebuilt):
            return False
        drive = env.drive_for(prebuilt)
        if drive is None or not self.download:
            raise RunnerError(
                f"Starter for {prebuilt} incomplete or missing at {starter}, and "
                + ("downloads are disabled by --no-download" if drive is not None
                   else "env.json has no Drive path for it (section 'starters_drive')")
            )

        store = StarterStore(env, log)
        try:
            # Everything that can fail before touching the disk: do not delete a starter for nothing
            problems = store.tool_errors()
            if problems:
                raise StarterError("; ".join(problems))
            store.remote_size(drive)

            for other, other_path in env.starters.items():
                if (
                    other != prebuilt
                    and other in env.starters_drive
                    and other_path.resolve() != starter.resolve()
                    and (other_path.exists() or other_path.is_symlink())
                ):
                    log(f"Starter {other} is not the one of this run ({prebuilt}): replacing it")
                    self._delete_starter(other_path)
            if starter.exists() or starter.is_symlink():
                log(f"Starter {prebuilt} at {starter} is incomplete: replacing it")
                self._delete_starter(starter)
            store.fetch(prebuilt)
        except StarterError as exc:
            raise RunnerError(f"Starter for {prebuilt}: {exc}") from exc
        return True

    def _copy_starter(self, starter: Path, exp_dir: Path) -> None:
        q_s = shlex.quote(str(starter))
        q_e = shlex.quote(str(exp_dir))
        self._in_container(
            f"cp -a {q_s} {q_e} && ln -sfn {q_e}/cfg/core_info.csv {q_e}/run/core_info.csv && sync"
        )
        src_count = self._in_container(f"find {q_s} | wc -l", capture=True).stdout.strip()
        dst_count = self._in_container(f"find {q_e} | wc -l", capture=True).stdout.strip()
        if src_count != dst_count:
            raise RunnerError(f"Starter copy incomplete: {dst_count} files vs {src_count} in {starter}")

    def _install_plugin(self, exp_dir: Path, spec: PluginSpec) -> None:
        q_e = shlex.quote(str(exp_dir))
        so_src = shlex.quote(str(self.env.plugin_so_path(spec.name)))
        cc_src = shlex.quote(str(self.env.plugin_cc_path(spec.name)))
        self._in_container(
            f"cp --remove-destination {so_src} {q_e}/lib/libworm_cache.so && "
            f"cp --remove-destination {cc_src} {q_e}/bin/checkpoint_conversion"
        )

        installed_so = exp_dir / "lib" / "libworm_cache.so"
        got_so_md5 = md5_file(installed_so)
        if got_so_md5 != spec.so_md5:
            raise RunnerError(f"Installed libworm_cache.so MD5 {got_so_md5} != {spec.so_md5}")
        has_sym = binary_contains_bytes(installed_so, COHERENCE_SYMBOL)
        if spec.has_coherence != has_sym:
            raise RunnerError(f"Installed plugin coherence symbol mismatch (expected {spec.has_coherence})")
        got_cc_md5 = md5_file(exp_dir / "bin" / "checkpoint_conversion")
        if got_cc_md5 != spec.checkpoint_conversion_md5:
            raise RunnerError(f"checkpoint_conversion MD5 {got_cc_md5} != {spec.checkpoint_conversion_md5}")

    def _count_checkpoints(self, exp_dir: Path) -> int:
        run_dir = exp_dir / "run"
        if not run_dir.is_dir():
            return 0
        return sum(1 for p in run_dir.iterdir() if p.name.startswith("snapshot_") and p.name.endswith(".bxdb-meta"))

    def _cleanup_heavy(self, exp_dir: Path, *, is_val: bool) -> None:
        q_e = shlex.quote(str(exp_dir))
        if is_val:
            self._in_container(
                f"mv {q_e}/run/partition_*/snapshot_*.uarch {q_e}/run/ && "
                f"rm -rf {q_e}/run/partition_*/snapshot_*-flexus && "
                f"rm -f {q_e}/run/root.* && rm -rf {q_e}/run/init_warmed.bxdb {q_e}/lib/WormCache/target"
            )
        else:
            self._in_container(
                f"rm -f {q_e}/run/root.* && rm -rf {q_e}/run/init_warmed.bxdb {q_e}/lib/WormCache/target"
            )

    def _append_summary(
        self,
        spec: RunSpec,
        *,
        wall_s: int,
        stats: StatsSummary,
        qemu_md5: str,
        plugin_md5: str,
        perf_dir: str,
    ) -> None:
        summary_csv = self.env.out_work_dir / "results" / "summary.csv"
        write_header = not summary_csv.exists()
        with summary_csv.open("a", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=SUMMARY_FIELDS)
            if write_header:
                writer.writeheader()
            writer.writerow(
                {
                    "timestamp": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "name": spec.name,
                    "workload": spec.workload,
                    "mode": spec.mode,
                    "map": spec.map_name,
                    "qemu": spec.qemu,
                    "plugin": spec.plugin,
                    "samples": spec.samples,
                    "wall_s": wall_s,
                    "server_ins": f"{stats.server_instructions:.6g}",
                    "coh_total": "" if stats.coh_total is None else stats.coh_total,
                    "coh_l1i": "" if stats.coh_l1i is None else stats.coh_l1i,
                    "coh_l1d": "" if stats.coh_l1d is None else stats.coh_l1d,
                    "qemu_md5": qemu_md5,
                    "plugin_md5": plugin_md5,
                    "perf_dir": perf_dir,
                    "status": "DONE",
                }
            )

    def run_one(self, spec: RunSpec) -> bool:
        """Execute one RunSpec. Returns True if executed, False if skipped (already DONE)."""
        out = self.env.out_work_dir
        exp_dir = out / "experiments" / spec.name
        res_dir = out / "results" / spec.name
        done_marker = res_dir / "DONE"
        if done_marker.exists():
            log(f"{spec.name}: already DONE in {res_dir}, skipping")
            return False

        starter = self.env.starter_for(spec.prebuilt)
        hosts = self.env.maps[spec.map_name]
        plugin_spec = self.env.plugins[spec.plugin]
        need_gb = self.env.min_gb_for(spec.prebuilt, spec.mode)

        log(
            f"===== {spec.name} (wl={spec.prebuilt} mode={spec.mode} "
            f"map={spec.map_name} qemu={spec.qemu} plugin={spec.plugin} ckpts={spec.samples}), "
            f"qflex {self._git_head_short()} ====="
        )
        self.clean_incomplete(spec, starter, exp_dir, res_dir)
        self.ensure_starter(spec.prebuilt)
        param_err = plugin_param_error(self.env, spec.prebuilt, spec.plugin)
        if param_err is not None:
            raise RunnerError(f"{spec.name}: {param_err}")
        avail = free_gb(out)
        if avail < need_gb:
            raise RunnerError(f"{spec.name}: only {avail} GB free on {out}, need {need_gb} GB")

        res_dir.mkdir(parents=True, exist_ok=True)
        (out / "args").mkdir(parents=True, exist_ok=True)
        (out / "experiments").mkdir(parents=True, exist_ok=True)

        t_run0 = time.monotonic()

        # 1. Copy starter
        self._copy_starter(starter, exp_dir)

        # 2. Rewrite & validate core_info.csv
        core_info = exp_dir / "cfg" / "core_info.csv"
        rewritten = rewrite_core_info(core_info.read_text(encoding="utf-8"), hosts)
        self._in_container(f"cat > {shlex.quote(str(core_info))}", stdin_text=rewritten)
        validate_core_info(core_info, starter / "cfg" / "core_info.csv", hosts)
        shutil.copy2(core_info, res_dir / "core_info.csv")

        # 3. Install QEMU and the WormCache plugin
        q_src = shlex.quote(str(self.env.qemu_path(spec.qemu)))
        q_dst = shlex.quote(str(exp_dir / "run" / "qemu-system-aarch64"))
        self._in_container(f"cp --remove-destination {q_src} {q_dst} && chmod 755 {q_dst}")
        self._install_plugin(exp_dir, plugin_spec)

        qemu_md5 = md5_file(exp_dir / "run" / "qemu-system-aarch64")
        plugin_md5 = md5_file(exp_dir / "lib" / "libworm_cache.so")
        expected_q = self.env.qemu_md5[spec.qemu]
        if not qemu_md5.startswith(expected_q):
            raise RunnerError(f"{spec.name}: wrong QEMU MD5 {qemu_md5}, expected prefix {expected_q}")
        (res_dir / "binary.md5").write_text(
            f"{qemu_md5}  {exp_dir / 'run' / 'qemu-system-aarch64'}\n"
            f"{plugin_md5}  {exp_dir / 'lib' / 'libworm_cache.so'}\n",
            encoding="utf-8",
        )

        perf_dir_str = ""
        # 4. Run according to mode
        if spec.mode == "fw":
            fw_args = spec.fw_cli_args(out)
            (out / "args" / f"{spec.name}.args").write_text("\n".join(fw_args) + "\n", encoding="utf-8")
            log(f"{spec.name}: qflex fw {' '.join(fw_args)}")
            t0 = time.monotonic()
            rc = self._qflex("fw", fw_args, res_dir / "fw.log")
            dt_s = int(time.monotonic() - t0)
            n = self._count_checkpoints(exp_dir)
            log(f"{spec.name}: rc={rc} checkpoints={n}/{spec.samples}, fw {dt_s} s, {free_gb(out)} GB free")
            if n != spec.samples:
                raise RunnerError(f"{spec.name}: missing checkpoints ({n}/{spec.samples}), see {res_dir / 'fw.log'}")
            stats = self._verify_common_outputs(spec, exp_dir, res_dir, plugin_spec.has_coherence)
            self._cleanup_heavy(exp_dir, is_val=False)

        elif spec.mode in ("stat", "c2c"):
            args_file = out / "args" / f"{spec.name}.args"
            args_file.write_text("\n".join(spec.perf_args_lines(out)) + "\n", encoding="utf-8")
            if self.env.perf_settle_s > 0:
                log(f"{spec.name}: sleeping {self.env.perf_settle_s} s for starter copy writes to settle")
                time.sleep(self.env.perf_settle_s)
            t0 = time.monotonic()
            res = subprocess.run(
                [
                    str(self.env.perf_python),
                    str(self.env.perf_script),
                    self.env.container,
                    str(args_file),
                    "--mode",
                    spec.mode,
                ],
                check=False,
            )
            dt_s = int(time.monotonic() - t0)
            n = self._count_checkpoints(exp_dir)
            log(
                f"{spec.name}: rc={res.returncode} checkpoints={n}/{spec.samples}, "
                f"perf-{spec.mode} {dt_s} s, {free_gb(out)} GB free"
            )
            if res.returncode != 0 or n != spec.samples:
                raise RunnerError(
                    f"{spec.name}: perf-{spec.mode} failed (rc={res.returncode}, ckpts={n}/{spec.samples})"
                )
            stats = self._verify_common_outputs(spec, exp_dir, res_dir, plugin_spec.has_coherence)
            perf_candidates = sorted(
                (out / "perf_runs").glob(f"{spec.name}-{spec.mode}-*"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if not perf_candidates:
                raise RunnerError(f"{spec.name}: no perf output directory found in {out / 'perf_runs'}")
            perf_dir = perf_candidates[0]
            validate_perf_output(perf_dir, spec.mode)
            perf_dir_str = str(perf_dir)
            (res_dir / "perf_dir").write_text(perf_dir_str + "\n", encoding="utf-8")
            log(f"{spec.name}: perf output verified in {perf_dir}")
            self._cleanup_heavy(exp_dir, is_val=False)

        elif spec.mode == "val":
            fw_args = spec.fw_cli_args(out)
            timing_args = spec.timing_cli_args(out)
            (out / "args" / f"{spec.name}.args").write_text("\n".join(fw_args) + "\n", encoding="utf-8")

            log(f"{spec.name}: fw ({spec.samples} ckpts)")
            t0 = time.monotonic()
            rc = self._qflex("fw", fw_args, res_dir / "fw.log")
            dt_s = int(time.monotonic() - t0)
            n = self._count_checkpoints(exp_dir)
            log(f"{spec.name}: rc={rc} checkpoints={n}/{spec.samples}, fw {dt_s} s, {free_gb(out)} GB free")
            if n != spec.samples:
                raise RunnerError(f"{spec.name}: missing checkpoints ({n}/{spec.samples}), see {res_dir / 'fw.log'}")
            stats = self._verify_common_outputs(spec, exp_dir, res_dir, plugin_spec.has_coherence)

            assert spec.max_partitions is not None
            chunk = (spec.samples + spec.max_partitions - 1) // spec.max_partitions
            parts = (spec.samples + chunk - 1) // chunk
            log(f"{spec.name}: partition ({parts} partitions of {chunk})")
            self._qflex("partition", ["--partition-count", str(parts), *timing_args], res_dir / "partition.log")
            if not (exp_dir / "run" / f"partition_{parts - 1}").is_dir():
                raise RunnerError(f"{spec.name}: partition failed, see {res_dir / 'partition.log'}")

            log(f"{spec.name}: run-partition")
            t0 = time.monotonic()
            self._qflex(
                "run-partition",
                ["--warming-ratio", "2", "--measurement-ratio", "1", *timing_args],
                res_dir / "run-partition.log",
            )
            log(f"{spec.name}: run-partition done in {int(time.monotonic() - t0)} s, {free_gb(out)} GB free")

            log(f"{spec.name}: result")
            rc = self._qflex("result", timing_args, res_dir / "result.log")
            if rc not in (0, 255):
                raise RunnerError(f"{spec.name}: result failed (rc={rc}), see {res_dir / 'result.log'}")
            shutil.copy2(exp_dir / "timing.csv", res_dir / "timing.csv")
            if (exp_dir / "NEXT_SAMPLE_SIZE").is_file():
                shutil.copy2(exp_dir / "NEXT_SAMPLE_SIZE", res_dir / "NEXT_SAMPLE_SIZE")
            n_timing = validate_timing_csv(res_dir / "timing.csv", spec.samples)
            log(f"{spec.name}: timing.csv verified ({n_timing} checkpoints)")
            self._cleanup_heavy(exp_dir, is_val=True)

        else:
            raise RunnerError(f"Unsupported mode: {spec.mode}")

        wall_s = int(time.monotonic() - t_run0)
        log(f"{spec.name}: heavy files deleted, {free_gb(out)} GB free, total {wall_s} s")
        done_marker.touch()
        self._append_summary(
            spec,
            wall_s=wall_s,
            stats=stats,
            qemu_md5=qemu_md5,
            plugin_md5=plugin_md5,
            perf_dir=perf_dir_str,
        )
        return True

    def _verify_common_outputs(
        self,
        spec: RunSpec,
        exp_dir: Path,
        res_dir: Path,
        expect_coherence: bool,
    ) -> StatsSummary:
        stats_path = exp_dir / "run" / "statistics.final.csv"
        stats = validate_statistics_csv(stats_path, expect_coherence=expect_coherence, n_servers=spec.n_servers)
        ins = f"ins(0-{spec.n_servers - 1})"
        if expect_coherence:
            log(
                f"{spec.name}: {ins}={stats.server_instructions:.4g}, "
                f"coh={stats.coh_total} (L1I {stats.coh_l1i} + L1D {stats.coh_l1d})"
            )
        else:
            log(f"{spec.name}: {ins}={stats.server_instructions:.4g}")
        shutil.copy2(stats_path, res_dir / "statistics.final.csv")
        ckpt_json = exp_dir / "run" / "snapshot_ckpt_time.json"
        if ckpt_json.is_file():
            shutil.copy2(ckpt_json, res_dir / "snapshot_ckpt_time.json")
        if spec.qstats:
            n_threads, n_rows = validate_qstats_dir(exp_dir / "run" / "qstats", exp_dir / "cfg" / "core_info.csv")
            log(f"{spec.name}: qstats verified ({n_threads} host threads, {n_rows} rows in host_0.csv)")
        return stats
