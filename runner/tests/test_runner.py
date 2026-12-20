"""Unit tests for runner/ (schema, JSON configs, validators, resume cleanup, CLI)."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from runner.engine import RunnerEngine, RunnerError, preflight
from runner.main import DEFAULT_ENV_PATH, main as cli_main
from runner.schema import ConfigError, RunSpec, load_configs
from runner.starters import StarterError, StarterStore, starter_complete
from runner.validators import (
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

# The tests read frozen copies of the configs, so that editing runner/configs/ does not change them.
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ENV_JSON = FIXTURES / "env.json"
DC_JSON = FIXTURES / "dc" / "4c.json"
DC8_JSON = FIXTURES / "dc" / "8c.json"
WS_JSON = FIXTURES / "ws" / "4c.json"


class TestConfigsAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.env, self.runs = load_configs([DC_JSON, WS_JSON], env_path=ENV_JSON)

    def test_manifest_counts(self) -> None:
        self.assertEqual(len(self.runs), 46)
        dc = [r for r in self.runs if r.workload == "dc"]
        ws = [r for r in self.runs if r.workload == "ws"]
        self.assertEqual(len(dc), 22)
        self.assertEqual(len(ws), 24)
        self.assertEqual(sum(1 for r in dc if r.mode == "fw" and r.plugin == "std"), 7)
        self.assertEqual(sum(1 for r in dc if r.mode == "fw" and r.plugin == "coh"), 5)
        self.assertEqual(sum(1 for r in dc if r.mode == "stat"), 4)
        self.assertEqual(sum(1 for r in dc if r.mode == "c2c"), 4)
        self.assertEqual([r.name for r in dc if r.mode == "val"], ["dc-4c-val-8-2-p3", "dc-4c-val-seq"])
        self.assertEqual(sum(1 for r in ws if r.mode == "fw" and r.plugin == "std"), 9)
        self.assertEqual(sum(1 for r in ws if r.mode == "fw" and r.plugin == "coh"), 5)
        self.assertEqual(sum(1 for r in ws if r.mode == "stat"), 4)
        self.assertEqual(sum(1 for r in ws if r.mode == "c2c"), 4)
        self.assertEqual([r.name for r in ws if r.mode == "val"], ["ws-4c-val-8-2-p3", "ws-4c-val-seq"])
        self.assertTrue(all(r.prebuilt == f"4c/{r.workload}" and r.n_servers == 4 for r in self.runs))
        # The only sequential runs are the validation ones
        self.assertEqual([r.name for r in self.runs if r.sequential], ["dc-4c-val-seq", "ws-4c-val-seq"])
        # Verify priority order at the top of dc/4c.json and ws/4c.json
        self.assertEqual(
            [r.name for r in dc[:4]],
            [
                "dc-4c-parallel-orchestration",
                "dc-4c-parallel-orchestration-8-4-ts-10000",
                "dc-4c-parallel-orchestration-8-2-ts-10000",
                "dc-4c-parallel-orchestration-8-4-packed-ts-10000",
            ],
        )
        self.assertEqual(
            [r.name for r in ws[:4]],
            [
                "ws-4c-parallel-orchestration",
                "ws-4c-parallel-orchestration-8-4-ts-10000",
                "ws-4c-parallel-orchestration-8-2-ts-10000",
                "ws-4c-parallel-orchestration-8-4-packed-ts-10000",
            ],
        )

    def test_mixed_workloads_in_one_file(self) -> None:
        def run(name: str, **extra: object) -> dict:
            return {"name": name, "map": "8-8", "qemu": "qstats", "plugin": "std", "mode": "fw", "samples": 30,
                    "qstats": True, "time_slice_ns": None, **extra}

        with tempfile.TemporaryDirectory() as td:
            mixed = Path(td) / "mixed.json"
            mixed.write_text(json.dumps({"runs": [run("a", workload="dc"), run("b", workload="ws")]}), encoding="utf-8")
            _, runs = load_configs([mixed], env_path=ENV_JSON)
            # Listed order is kept, and each run gets the prebuilt workload of its own kind
            self.assertEqual([(r.name, r.workload, r.prebuilt) for r in runs], [("a", "dc", "4c/dc"), ("b", "ws", "4c/ws")])

            # The file-level workload stays the default for the runs that do not name one
            default = Path(td) / "default.json"
            default.write_text(json.dumps({"workload": "ws", "runs": [run("c"), run("d", workload="dc")]}), encoding="utf-8")
            _, runs = load_configs([default], env_path=ENV_JSON)
            self.assertEqual([(r.name, r.workload) for r in runs], [("c", "ws"), ("d", "dc")])

            # No workload at all, or an unknown one, is an error
            for bad in ({"runs": [run("e")]}, {"runs": [run("f", workload="xx")]}):
                p = Path(td) / "bad.json"
                p.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ConfigError):
                    load_configs([p], env_path=ENV_JSON)

    def test_duplicate_run_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            load_configs([DC_JSON, DC_JSON], env_path=ENV_JSON)

    def test_real_configs_load(self) -> None:
        # Every run config of runner/configs/ parses against the real env.json (no counts: those change)
        real = sorted(p for p in DEFAULT_ENV_PATH.parent.rglob("*.json") if p != DEFAULT_ENV_PATH)
        self.assertTrue(real)
        for p in real:
            with self.subTest(config=str(p.relative_to(DEFAULT_ENV_PATH.parent))):
                _, runs = load_configs([p], env_path=DEFAULT_ENV_PATH)
                self.assertTrue(runs)

    def test_cli_arg_generation(self) -> None:
        by_name = {r.name: r for r in self.runs}
        out = Path("/home/cs471-hmp/work/padded")

        qoff = RunSpec(
            name="ws-4c-parallel-orchestration-qstats-off-run1",
            workload="ws",
            map_name="8-8",
            qemu="qstats",
            plugin="std",
            mode="fw",
            samples=30,
            qstats=False,
            time_slice_ns=None,
            sequential=False,
            max_partitions=None,
            est_min=180,
        )
        self.assertNotIn("--qstats-dir", qoff.fw_cli_args(out))

        val = RunSpec(
            name="dc-4c-val-8-2-p3",
            workload="dc",
            map_name="8-2",
            qemu="p3",
            plugin="std",
            mode="val",
            samples=59,
            qstats=True,
            time_slice_ns=10000,
            sequential=False,
            max_partitions=20,
            est_min=65,
        )
        fw_args = val.fw_cli_args(out)
        timing_args = val.timing_cli_args(out)
        self.assertIn("--sample-size", fw_args)
        self.assertIn("--qstats-dir", fw_args)
        self.assertIn("--loadvm-name", fw_args)
        self.assertNotIn("--sample-size", timing_args)
        self.assertNotIn("--qstats-dir", timing_args)
        self.assertNotIn("--loadvm-name", timing_args)
        self.assertIn("--time-slice-ns", timing_args)

        seq = RunSpec(
            name="dc-4c-sequential",
            workload="dc",
            map_name="8-8",
            qemu="orig",
            plugin="std",
            mode="fw",
            samples=30,
            qstats=False,
            time_slice_ns=None,
            sequential=True,
            max_partitions=None,
            est_min=105,
        )
        seq_args = seq.fw_cli_args(out)
        self.assertIn("--sequential", seq_args)
        self.assertIn("--no-parallel", seq_args)
        self.assertIn("265", seq_args)

        perf = by_name["dc-4c-parallel-orchestration-8-4-ts-10000-perf-hitm"]
        perf_lines = perf.perf_args_lines(out)
        self.assertIn("--working-folder /home/cs471-hmp/work/padded", perf_lines)
        self.assertIn("--qstats-dir qstats", perf_lines)
        self.assertIn("--sample-size 30", perf_lines)

    def test_cli_list_with_out_work_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            # Mark one run DONE and one run INCOMPLETE
            (out / "results" / "dc-4c-parallel-orchestration").mkdir(parents=True)
            (out / "results" / "dc-4c-parallel-orchestration" / "DONE").touch()
            (out / "experiments" / "dc-4c-parallel-orchestration-8-4-ts-10000").mkdir(parents=True)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["--list", "--env", str(ENV_JSON), "-o", str(out), str(DC_JSON)])
            self.assertEqual(rc, 0)
            text = buf.getvalue()
            self.assertIn("Runs: 22 total (1 DONE, 21 remaining, 1 incomplete", text)
            self.assertIn("INCOMPLETE (will clean & rerun)", text)


class TestResumeAndCleanup(unittest.TestCase):
    def test_clean_incomplete_and_skip_done(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            starter = Path(td) / "dc-4c-starter"
            starter.mkdir(parents=True)
            env, dc_runs = load_configs([DC_JSON], env_path=ENV_JSON, out_work_override=out)
            engine = RunnerEngine(env)

            # 1. DONE run is skipped immediately
            done_spec = dc_runs[0]
            (out / "results" / done_spec.name).mkdir(parents=True)
            (out / "results" / done_spec.name / "DONE").touch()
            self.assertFalse(engine.run_one(done_spec))

            # 2. Incomplete perf run (without DONE) cleans exp_dir, res_dir, and perf_runs/<name>-stat-*
            perf_spec = next(r for r in dc_runs if r.mode == "stat")
            exp_dir = out / "experiments" / perf_spec.name
            res_dir = out / "results" / perf_spec.name
            pdir = out / "perf_runs" / f"{perf_spec.name}-stat-20261211_000000"
            for d in (exp_dir, res_dir, pdir):
                d.mkdir(parents=True)
                (d / "partial").write_text("x", encoding="utf-8")

            def fake_in_container(cmd: str, **_kw: object) -> None:
                if cmd.startswith("rm -rf "):
                    shutil.rmtree(exp_dir)

            with mock.patch.object(engine, "_in_container", side_effect=fake_in_container) as m_inC:
                cleaned = engine.clean_incomplete(perf_spec, starter, exp_dir, res_dir)
            self.assertTrue(cleaned)
            self.assertEqual(m_inC.call_count, 1)
            self.assertFalse(exp_dir.exists())
            self.assertFalse(res_dir.exists())
            self.assertFalse(pdir.exists())

            # 3. Safety guard: never delete starter directory
            with self.assertRaises(RunnerError):
                engine.clean_incomplete(perf_spec, starter, starter, res_dir)


class TestEightCore(unittest.TestCase):
    """Runs on the 8c workloads: 16 vCPUs, 8 measured cores, plugins built for 16 cores."""

    @staticmethod
    def _write_runs(td: str, name: str, plugin: str, map_name: str, prebuilt: str = "8c/dc") -> Path:
        p = Path(td) / "runs.json"
        p.write_text(
            json.dumps(
                {
                    "workload": "dc",
                    "prebuilt": prebuilt,
                    "runs": [
                        {
                            "name": name,
                            "map": map_name,
                            "qemu": "qstats",
                            "plugin": plugin,
                            "mode": "fw",
                            "samples": 30,
                            "qstats": True,
                            "time_slice_ns": None,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return p

    def test_dc8_loads(self) -> None:
        env, runs = load_configs([DC8_JSON], env_path=ENV_JSON)
        self.assertEqual(len(runs), 12)
        for r in runs:
            self.assertEqual((r.prebuilt, r.n_servers, r.n_vcpus), ("8c/dc", 8, 16))
            self.assertEqual(len(env.maps[r.map_name]), 16)
            self.assertIn("8c/dc", r.fw_cli_args(Path("/w")))
            self.assertIn("--prebuilt-workload 8c/dc", r.perf_args_lines(Path("/w")))
            self.assertEqual(env.plugins[r.plugin].has_coherence, r.name.endswith("-coh"))
        self.assertEqual(env.starter_for("8c/dc").name, "dc-8c-starter")
        self.assertGreater(env.min_gb_for("8c/dc", "fw"), 0)
        self.assertEqual(env.starter_for("4c/ws").name, "ws-4c-starter")
        with self.assertRaises(ConfigError):
            env.starter_for("48c/ws")

    def test_coh_suffix_follows_plugin_coherence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ok = self._write_runs(td, "dc-8c-x-coh", "coh-8c", "16-16")
            load_configs([ok], env_path=ENV_JSON)
            for name, plugin in (("dc-8c-x-coh", "std-8c"), ("dc-8c-x", "coh-8c")):
                bad = self._write_runs(td, name, plugin, "16-16")
                with self.assertRaises(ConfigError):
                    load_configs([bad], env_path=ENV_JSON)

    def test_map_must_match_vcpus_of_prebuilt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ConfigError):  # 8 vCPU map on a 16 vCPU workload
                load_configs([self._write_runs(td, "dc-8c-x", "std-8c", "8-8")], env_path=ENV_JSON)
            with self.assertRaises(ConfigError):  # 16 vCPU map on a 4c workload (the default)
                load_configs([self._write_runs(td, "dc-4c-x", "std", "16-16", prebuilt="4c/dc")], env_path=ENV_JSON)
            with self.assertRaises(ConfigError):  # prebuilt of the other workload
                load_configs([self._write_runs(td, "dc-8c-x", "std-8c", "16-16", prebuilt="8c/ws")], env_path=ENV_JSON)

    def test_statistics_counts_all_server_cores(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "s.csv"
            csv_path.write_text(
                "core_id,Instruction\n" + "".join(f"{i},100\n" for i in range(16)), encoding="utf-8"
            )
            self.assertEqual(validate_statistics_csv(csv_path, False).server_instructions, 400.0)
            self.assertEqual(validate_statistics_csv(csv_path, False, n_servers=8).server_instructions, 800.0)
            clients = Path(td) / "c.csv"
            clients.write_text("core_id,Instruction\n0,0\n8,500\n", encoding="utf-8")
            with self.assertRaises(ValidationError):
                validate_statistics_csv(clients, False, n_servers=8)

    def test_preflight_rejects_plugin_built_for_other_core_count(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = json.loads(ENV_JSON.read_text(encoding="utf-8"))
            base["paths"].update(builds_dir=str(root / "builds"), work_dir=str(root), out_work_dir=str(root / "out"))
            base["starters"]["8c/dc"] = str(root / "dc-8c-starter")
            env_json = root / "env.json"
            env_json.write_text(json.dumps(base), encoding="utf-8")
            run = self._write_runs(td, "dc-8c-x", "std-8c", "16-16")
            starter = root / "dc-8c-starter"
            (starter / "run").mkdir(parents=True)
            (starter / "cfg").mkdir()
            (starter / "run" / "init_warmed.state.zstd").write_text("x", encoding="utf-8")
            (starter / "run" / "init_warmed.bxdb").write_text("x", encoding="utf-8")
            (starter / "run" / "prebuilt.json").write_text("{}", encoding="utf-8")
            (starter / "cfg" / "parameter.rs").write_text("CORE_COUNT = 16;\n", encoding="utf-8")
            plug = root / "builds" / "wormcache" / "std-8c" / "src" / "src"
            plug.mkdir(parents=True)

            def messages(param_text: str | None) -> str:
                if param_text is not None:
                    (plug / "parameter.rs").write_text(param_text, encoding="utf-8")
                env, runs = load_configs([run], env_path=env_json)
                buf = io.StringIO()
                ok = subprocess.CompletedProcess(args=[], returncode=0)
                with contextlib.redirect_stdout(buf), mock.patch("runner.engine.subprocess.run", return_value=ok):
                    errs = preflight(env, runs, dry_run=True)
                return "\n".join(errs)

            self.assertIn("another parameter.rs", messages("CORE_COUNT = 8;\n"))
            self.assertNotIn("parameter.rs", messages("CORE_COUNT = 16;\n"))
            (plug / "parameter.rs").unlink()
            self.assertIn("parameter.rs missing", messages(None))


def make_starter(path: Path, marker: str = "") -> None:
    """A folder that passes starter_complete for the dc workloads (prebuilt.json) and also for ws."""
    (path / "run" / "init_warmed.bxdb").mkdir(parents=True)
    (path / "run" / "init_warmed.state.zstd").write_text(marker, encoding="utf-8")
    (path / "run" / "prebuilt.json").write_text("{}", encoding="utf-8")
    (path / "cfg").mkdir()
    (path / "cfg" / "parameter.rs").write_text("CORE_COUNT = 8;\n", encoding="utf-8")


def make_archive(src: Path, archive: Path, *, wrap: bool) -> None:
    """.tar.gz of a starter, with its folder as the only top-level entry (wrap) or with its content at the top."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as tf:
        if wrap:
            tf.add(src, arcname=src.name)
        else:
            for child in sorted(src.iterdir()):
                tf.add(child, arcname=child.name)


def starter_env(root: Path, *, drive: tuple[str, ...] = ("4c/dc", "4c/ws", "8c/dc"), wrap: bool = True):
    """EnvConfig whose starters live in root/work/experiments and whose Drive is the local folder root/drive."""
    base = json.loads(ENV_JSON.read_text(encoding="utf-8"))
    base["paths"].update(
        work_dir=str(root / "work"), out_work_dir=str(root / "out"),
        builds_dir=str(root / "builds"), qflex_dir=str(root / "qflex"),
    )
    names = {"4c/dc": "dc-4c-starter", "4c/ws": "ws-4c-starter", "8c/dc": "dc-8c-starter"}
    base["starters"] = {pre: str(root / "work" / "experiments" / n) for pre, n in names.items()}
    base["starters_drive"] = {pre: str(root / "drive" / f"{names[pre]}.tar.gz") for pre in drive}
    base["download"] = {"staging_dir": str(root / "stage"), "threads": 2, "rclone_flags": []}
    (root / "stage").mkdir()
    for pre, n in names.items():  # what is on "Drive": a starter marked with its own name
        src = root / "src" / n
        make_starter(src, marker=pre)
        if pre in drive:
            make_archive(src, root / "drive" / f"{n}.tar.gz", wrap=wrap)
    env_json = root / "env.json"
    env_json.write_text(json.dumps(base), encoding="utf-8")
    return load_configs([DC_JSON], env_path=env_json)[0], env_json


@unittest.skipUnless(shutil.which("rclone") and shutil.which("tar"), "needs rclone and tar")
class TestStarterDownload(unittest.TestCase):
    """rclone with local folders as the 'remote': same commands as with Google Drive."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)
        silent = contextlib.redirect_stdout(io.StringIO())
        silent.__enter__()
        self.addCleanup(silent.__exit__, None, None, None)

    def test_swap_replaces_the_current_starter(self) -> None:
        env, _ = starter_env(self.root)
        make_starter(env.starters["4c/dc"], marker="old")
        engine = RunnerEngine(env)
        self.assertTrue(engine.ensure_starter("4c/ws"))
        self.assertTrue(starter_complete(env.starters["4c/ws"], "4c/ws"))
        self.assertEqual((env.starters["4c/ws"] / "run" / "init_warmed.state.zstd").read_text(), "4c/ws")
        self.assertFalse(env.starters["4c/dc"].exists())  # the current one was deleted
        self.assertEqual(list((self.root / "stage").iterdir()), [])  # /dev/shm is RAM: nothing left there
        self.assertFalse(any(p.name.endswith(".partial") for p in env.starters["4c/ws"].parent.iterdir()))
        # the right one is there: nothing to do, nothing deleted
        self.assertFalse(engine.ensure_starter("4c/ws"))

    def test_archive_with_or_without_top_level_folder(self) -> None:
        for wrap in (True, False):
            with self.subTest(wrap=wrap), tempfile.TemporaryDirectory() as td:
                env, _ = starter_env(Path(td), wrap=wrap)
                self.assertTrue(RunnerEngine(env).ensure_starter("8c/dc"))
                self.assertTrue(starter_complete(env.starters["8c/dc"], "8c/dc"))
                self.assertTrue((env.starters["8c/dc"] / "cfg" / "parameter.rs").is_file())

    def test_starter_without_drive_path_is_never_deleted(self) -> None:
        env, _ = starter_env(self.root, drive=("4c/ws",))
        make_starter(env.starters["4c/dc"])  # cannot be downloaded again
        self.assertTrue(RunnerEngine(env).ensure_starter("4c/ws"))
        self.assertTrue(starter_complete(env.starters["4c/dc"], "4c/dc"))

    def test_no_download_changes_nothing(self) -> None:
        env, _ = starter_env(self.root)
        make_starter(env.starters["4c/dc"])
        with self.assertRaisesRegex(RunnerError, "--no-download"):
            RunnerEngine(env, download=False).ensure_starter("4c/ws")
        self.assertTrue(starter_complete(env.starters["4c/dc"], "4c/dc"))
        self.assertFalse(env.starters["4c/ws"].exists())
        # no Drive path at all: another message, still nothing deleted
        env2, _ = starter_env(Path(tempfile.mkdtemp(dir=self.root)), drive=())
        make_starter(env2.starters["4c/dc"])
        with self.assertRaisesRegex(RunnerError, "starters_drive"):
            RunnerEngine(env2).ensure_starter("4c/ws")
        self.assertTrue(starter_complete(env2.starters["4c/dc"], "4c/dc"))

    def test_unreachable_drive_path_deletes_nothing(self) -> None:
        env, _ = starter_env(self.root)
        make_starter(env.starters["4c/dc"])
        (self.root / "drive" / "ws-4c-starter.tar.gz").unlink()
        with self.assertRaisesRegex(RunnerError, "rclone cannot read"):
            RunnerEngine(env).ensure_starter("4c/ws")
        self.assertTrue(starter_complete(env.starters["4c/dc"], "4c/dc"))

    def test_bad_archive_leaves_no_starter(self) -> None:
        env, _ = starter_env(self.root)
        junk = self.root / "junk"
        (junk / "run").mkdir(parents=True)
        (junk / "run" / "something").write_text("x", encoding="utf-8")
        make_archive(junk, self.root / "drive" / "ws-4c-starter.tar.gz", wrap=True)
        with self.assertRaisesRegex(RunnerError, "does not hold a complete 4c/ws starter"):
            RunnerEngine(env).ensure_starter("4c/ws")
        self.assertEqual(list(env.starters["4c/ws"].parent.iterdir()), [])  # neither the starter nor its .partial
        self.assertEqual(list((self.root / "stage").iterdir()), [])

    def test_delete_guard(self) -> None:
        env, _ = starter_env(self.root)
        engine = RunnerEngine(env)
        for forbidden in (env.work_dir, env.work_dir.parent, env.out_work_dir, Path("/")):
            with self.assertRaises(RunnerError):
                engine._delete_starter(forbidden)
        link = self.root / "link"
        link.symlink_to(env.starters["4c/dc"].parent)
        with self.assertRaisesRegex(RunnerError, "symlink"):
            engine._delete_starter(link)
        self.assertTrue(env.work_dir.parent.exists())


class TestStarterConfigAndPreflight(unittest.TestCase):
    def test_default_env_has_a_drive_path_for_every_starter(self) -> None:
        env, _ = load_configs([DC_JSON], env_path=ENV_JSON)
        self.assertEqual(set(env.starters_drive), set(env.starters))
        self.assertTrue(all(":" in v and v.endswith(".tar.gz") for v in env.starters_drive.values()))
        self.assertEqual(str(env.staging_dir), "/dev/shm")
        self.assertGreaterEqual(env.download_threads, 1)  # null in env.json: all the cores

    def test_drive_path_needs_a_starter_folder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = json.loads(ENV_JSON.read_text(encoding="utf-8"))
            base["starters_drive"]["48c/ws"] = "gdrive:x.tar.gz"
            bad = Path(td) / "env.json"
            bad.write_text(json.dumps(base), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "48c/ws"):
                load_configs([DC_JSON], env_path=bad)

    def test_preflight_accepts_a_starter_that_can_be_downloaded(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env, env_json = starter_env(Path(td))
            runs = load_configs([TestEightCore._write_runs(td, "dc-8c-x", "std-8c", "16-16")], env_path=env_json)[1]
            ok = subprocess.CompletedProcess(args=[], returncode=0)

            def starter_errors(download: bool) -> str:
                with contextlib.redirect_stdout(io.StringIO()), mock.patch("runner.engine.subprocess.run", return_value=ok):
                    errs = preflight(env, runs, dry_run=True, download=download)
                return "\n".join(e for e in errs if "8c/dc" in e)

            with mock.patch.object(StarterStore, "tool_errors", return_value=[]), \
                    mock.patch.object(StarterStore, "remote_size", return_value=1):
                self.assertEqual(starter_errors(True), "")
                self.assertIn("--no-download", starter_errors(False))
            with mock.patch.object(StarterStore, "tool_errors", return_value=["'rclone' not found in PATH"]):
                self.assertIn("cannot be downloaded", starter_errors(True))
            with mock.patch.object(StarterStore, "tool_errors", return_value=[]), \
                    mock.patch.object(StarterStore, "remote_size", side_effect=StarterError("rclone cannot read x")):
                self.assertIn("rclone cannot read x", starter_errors(True))


class TestValidators(unittest.TestCase):
    def test_core_info_rewrite_and_validate(self) -> None:
        starter_csv = (
            "host_core_idx,vcpu_idx,c0,c1\n"
            + "\n".join(f"{i*2},{i},1.0,0.242" for i in range(8))
            + "\n"
        )
        new_cores = (0, 0, 2, 2, 4, 4, 6, 6)
        rewritten = rewrite_core_info(starter_csv, new_cores)
        with tempfile.TemporaryDirectory() as td:
            p_start = Path(td) / "starter.csv"
            p_run = Path(td) / "run.csv"
            p_start.write_text(starter_csv, encoding="utf-8")
            p_run.write_text(rewritten, encoding="utf-8")
            validate_core_info(p_run, p_start, new_cores)

            p_run.write_text(rewritten.replace("0.242", "0.999", 1), encoding="utf-8")
            with self.assertRaises(ValidationError):
                validate_core_info(p_run, p_start, new_cores)

    def test_statistics_validator_std_and_coh(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            std_csv = Path(td) / "std.csv"
            std_csv.write_text("core_id,Instruction\n0,1000\n1,2000\n4,500\n", encoding="utf-8")
            s = validate_statistics_csv(std_csv, expect_coherence=False)
            self.assertEqual(s.server_instructions, 3000.0)
            self.assertIsNone(s.coh_total)
            with self.assertRaises(ValidationError):
                validate_statistics_csv(std_csv, expect_coherence=True)

            coh_csv = Path(td) / "coh.csv"
            coh_csv.write_text(
                "core_id,Instruction,PrivateCacheCoherenceMiss,PrivateICacheCoherenceMiss,PrivateDCacheCoherenceMiss\n"
                "0,1000,15,5,10\n1,2000,25,10,15\n",
                encoding="utf-8",
            )
            sc = validate_statistics_csv(coh_csv, expect_coherence=True)
            self.assertEqual((sc.coh_total, sc.coh_l1i, sc.coh_l1d), (40, 15, 25))
            with self.assertRaises(ValidationError):
                validate_statistics_csv(coh_csv, expect_coherence=False)

            bad_coh = Path(td) / "bad_coh.csv"
            bad_coh.write_text(
                "core_id,Instruction,PrivateCacheCoherenceMiss,PrivateICacheCoherenceMiss,PrivateDCacheCoherenceMiss\n"
                "0,1000,99,5,10\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValidationError):
                validate_statistics_csv(bad_coh, expect_coherence=True)

    def test_qstats_validator(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            core_csv = root / "core_info.csv"
            core_csv.write_text("host_core_idx,v\n0,0\n0,1\n2,2\n2,3\n", encoding="utf-8")
            qdir = root / "qstats"
            qdir.mkdir()
            (qdir / "threads.csv").write_text("tid\n1\n", encoding="utf-8")
            for idx in (0, 1):
                (qdir / f"host_{idx}.csv").write_text("q,t\n1,10\n2,20\n", encoding="utf-8")
                (qdir / f"vcpu_{idx}.csv").write_text("q,t\n1,10\n", encoding="utf-8")
            threads, rows = validate_qstats_dir(qdir, core_csv)
            self.assertEqual((threads, rows), (2, 2))

            (qdir / "host_1.csv").write_text("q,t\n", encoding="utf-8")
            with self.assertRaises(ValidationError):
                validate_qstats_dir(qdir, core_csv)

    def test_perf_and_timing_and_binary_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stat_dir = root / "stat"
            stat_dir.mkdir()
            (stat_dir / "perf_per_ksi.csv").write_text("metric,val\nread_hitm,12\n", encoding="utf-8")
            validate_perf_output(stat_dir, "stat")

            c2c_dir = root / "c2c"
            c2c_dir.mkdir()
            (c2c_dir / "c2c.data").write_bytes(b"abc")
            (c2c_dir / "c2c_report.txt").write_text("  Total records                     :     1234\n", encoding="utf-8")
            validate_perf_output(c2c_dir, "c2c")

            timing = root / "timing.csv"
            timing.write_text("ckpt,ipc\ns0,1.0\ns0,1.1\ns1,1.2\n", encoding="utf-8")
            self.assertEqual(validate_timing_csv(timing, 2), 2)
            with self.assertRaises(ValidationError):
                validate_timing_csv(timing, 3)

            blob = root / "plugin.so"
            blob.write_bytes(b"\x00" * 16 + b"PrivateCacheCoherenceMiss" + b"\x00" * 16)
            self.assertTrue(binary_contains_bytes(blob, b"PrivateCacheCoherenceMiss"))
            self.assertFalse(binary_contains_bytes(blob, b"OtherSymbol"))
            self.assertEqual(len(md5_file(blob)), 32)


if __name__ == "__main__":
    unittest.main()
