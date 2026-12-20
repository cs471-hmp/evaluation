"""Fetch a starter from Google Drive (rclone) and unpack it, both with all the cores of the machine.

A starter is stored on Drive as one `.tar.gz`. It is downloaded into `staging_dir` (/dev/shm: RAM), unpacked next to
its final place and renamed, so an interrupted unpack never leaves a folder that looks like a valid starter.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

from runner.schema import EnvConfig


class StarterError(RuntimeError):
    """Raised when a starter cannot be downloaded or unpacked."""


def starter_complete(path: Path, prebuilt: str) -> bool:
    """True if `path` holds a usable starter of the prebuilt workload `<N>c/<kind>`."""
    return (
        (path / "run" / "init_warmed.state.zstd").is_file()
        and (path / "run" / "init_warmed.bxdb").exists()
        and (not prebuilt.endswith("/dc") or (path / "run" / "prebuilt.json").is_file())
    )


class StarterStore:
    def __init__(self, env: EnvConfig, log: Callable[[str], None]) -> None:
        self.env = env
        self.log = log

    def _rclone(self, *args: str) -> list[str]:
        return ["rclone", *self.env.rclone_flags, *args]

    def decompressor(self) -> list[str] | None:
        """Command that writes the decompressed archive to stdout, the most parallel one available.

        Plain gzip is sequential: rapidgzip decodes a normal .tar.gz on all the cores, pigz only offloads
        reading, writing and the checksum to other threads.
        """
        n = str(self.env.download_threads)
        if shutil.which("rapidgzip"):
            return ["rapidgzip", "-d", "-c", "-P", n]
        if shutil.which("pigz"):
            return ["pigz", "-d", "-c", "-p", n]
        if shutil.which("gzip"):
            return ["gzip", "-d", "-c"]
        return None

    def tool_errors(self) -> list[str]:
        """What is missing to download and unpack a starter on this machine (empty = ready)."""
        errors = [f"'{tool}' not found in PATH" for tool in ("rclone", "tar") if shutil.which(tool) is None]
        if self.decompressor() is None:
            errors.append("no gzip decompressor (rapidgzip, pigz or gzip) in PATH")
        staging = self.env.staging_dir
        if not staging.is_dir() or not os.access(staging, os.W_OK):
            errors.append(f"staging directory {staging} missing or not writable (download.staging_dir in env.json)")
        return errors

    def remote_size(self, drive: str) -> int:
        """Size in bytes of the archive at the rclone path `drive`; raises if it is not there or not one file."""
        try:
            res = subprocess.run(self._rclone("size", "--json", drive), capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise StarterError("rclone not found in PATH") from exc
        if res.returncode != 0:
            raise StarterError(f"rclone cannot read {drive} (rc={res.returncode}): {res.stderr.strip()}")
        try:
            info = json.loads(res.stdout)
            count, size = int(info["count"]), int(info["bytes"])
        except (ValueError, KeyError, TypeError) as exc:
            raise StarterError(f"unexpected output of 'rclone size --json {drive}': {res.stdout.strip()!r}") from exc
        if count != 1:
            raise StarterError(f"{drive} must be the path of one .tar.gz file, but rclone found {count} files")
        return size

    def download(self, drive: str, archive: Path) -> None:
        """Download `drive` to `archive` on all the cores (parallel streams of the one file)."""
        size = self.remote_size(drive)
        free = shutil.disk_usage(archive.parent).free
        if free < size:
            raise StarterError(
                f"not enough space in {archive.parent} for the archive: {size / 1024**3:.1f} GB needed, "
                f"{free / 1024**3:.1f} GB free (point download.staging_dir in env.json to a bigger disk)"
            )
        n = str(self.env.download_threads)
        self.log(f"downloading {drive} ({size / 1024**3:.1f} GB) to {archive} with {n} streams")
        t0 = time.monotonic()
        cmd = self._rclone(
            "copyto", drive, str(archive),
            "--multi-thread-streams", n,
            "--multi-thread-cutoff", "64M",
            "--transfers", n,
            "--stats", "30s", "--stats-log-level", "NOTICE",
        )
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            raise StarterError(f"rclone failed to download {drive} (rc={res.returncode})")
        dt = max(time.monotonic() - t0, 1e-9)
        self.log(f"downloaded in {dt:.0f} s ({size / 1024**2 / dt:.0f} MB/s)")

    def extract(self, archive: Path, starter: Path, prebuilt: str) -> None:
        """Unpack `archive` into `starter` (the archive may or may not have a top-level folder)."""
        if starter.exists() or starter.is_symlink():
            raise StarterError(f"{starter} already exists, not unpacking over it")
        decompressor = self.decompressor()
        if decompressor is None:
            raise StarterError("no gzip decompressor (rapidgzip, pigz or gzip) in PATH")
        tmp = starter.parent / f".{starter.name}.partial"
        if tmp.is_symlink() or tmp.is_file():
            tmp.unlink()
        elif tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)

        if decompressor[0] == "gzip":
            self.log("WARNING: unpacking with plain gzip, one core only: install rapidgzip (or pigz) to use them all")
            threads = "1 thread"
        else:
            threads = f"{self.env.download_threads} threads"
        self.log(f"unpacking {archive.name} into {starter} with {decompressor[0]} ({threads})")
        t0 = time.monotonic()
        try:
            gz = subprocess.Popen([*decompressor, str(archive)], stdout=subprocess.PIPE)
            try:
                tar = subprocess.run(["tar", "-xpf", "-", "-C", str(tmp)], stdin=gz.stdout, check=False)
            finally:
                assert gz.stdout is not None
                gz.stdout.close()  # if tar died early the decompressor gets a broken pipe instead of hanging
                gz_rc = gz.wait()
            if tar.returncode != 0 or gz_rc != 0:
                raise StarterError(f"unpacking {archive} failed (tar rc={tar.returncode}, {decompressor[0]} rc={gz_rc})")

            entries = list(tmp.iterdir())
            candidates = [tmp]
            if len(entries) == 1 and entries[0].is_dir() and not entries[0].is_symlink():
                candidates.append(entries[0])  # archive made with `tar czf x.tar.gz <starter folder>`
            root = next((c for c in candidates if starter_complete(c, prebuilt)), None)
            if root is None:
                raise StarterError(
                    f"{archive.name} does not hold a complete {prebuilt} starter "
                    f"(top-level entries: {sorted(e.name for e in entries)[:8]})"
                )
            root.rename(starter)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        if tmp.exists():
            tmp.rmdir()
        os.sync()  # let the writeback finish now, not during the measurements of the first run
        self.log(f"unpacked in {time.monotonic() - t0:.0f} s")

    def fetch(self, prebuilt: str) -> None:
        """Download the archive of `prebuilt` to the staging directory, unpack it into its starter folder."""
        drive = self.env.drive_for(prebuilt)
        if drive is None:
            raise StarterError(f"env.json has no Drive path for the starter of {prebuilt} (section 'starters_drive')")
        starter = self.env.starter_for(prebuilt)
        archive = self.env.staging_dir / f"{starter.name}.tar.gz"
        try:
            self.download(drive, archive)
            self.extract(archive, starter, prebuilt)
        finally:
            # also the temporary names rclone uses while downloading: /dev/shm is RAM
            for leftover in archive.parent.glob(f"{archive.name}*"):
                leftover.unlink(missing_ok=True)
