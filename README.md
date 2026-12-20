# evaluation

Experiment runner, analysis scripts and report tables of the CS-471 time-multiplexing project
(Huot, Moni, Prunotto). The simulator is in [cs471-hmp/qflex](https://github.com/cs471-hmp/qflex),
with [fw-qemu](https://github.com/cs471-hmp/fw-qemu) and [WormCache](https://github.com/cs471-hmp/WormCache).

| Folder              | Contents                                                                                                                                                                                                                                                                |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `runner/`           | runs the experiments on the server; the runs are in `runner/configs`, the server settings in `runner/configs/env.json`                                                                                                                                                  |
| `analysis/`         | builds the tables and figures from the results; the lists of runs to analyse are in `analysis/runs/`                                                                                                                                                                    |
| `analysis-results/` | output of the analysis, one folder per run list: `<list>/{ws,dc}/4c/` tables (`.csv`, `.md`, `.tex`) and figures                                                                                                                                                        |
| `reproducibility/`  | the figures, each with its data: `submitted-poster/` as submitted (without additional repetitions), `poster/` from the current `analysis-results/final/`, `report/` the figures and tables of the report, numbered as in the report; `make_figures.sh` redraws them all |
| `coherence-check/`  | false-sharing micro-benchmark and check script for the coherence-miss counters of WormCache (see [below](#coherence-miss-counters))                                                                                                                                     |
| `qflex/`            | submodule: qflex at a57b469 ("Integrate T=LR sampling framework"), the version the project started from; the analysis uses its `result.py`                                                                                                                              |

## Setup

```bash
git submodule update --init qflex   # not --recursive: the submodules of qflex are not needed here
uv sync                             # .venv with the package versions that built analysis-results/
```

The raw results (tens of GB) are not in git: the analysis reads them from `results/` at the root, or from
`--results <folder>` on every script. The paths in the run lists are relative to that folder.

## Usage

```bash
bash analysis/make_report.sh --runs analysis/runs/final.csv --workload ws    # Web Search
bash analysis/make_report.sh --runs analysis/runs/final.csv --workload dc    # Data Caching
```

## Reproducing the experiments

Everything below comes from the repositories of [cs471-hmp](https://github.com/cs471-hmp) and the public qflex
Docker image. These steps rebuild every run of `analysis/runs/final.csv` (90 runs, 4c Web Search `ws` and Data
Caching `dc`), from the starters to the tables.

### Versions

- **qflex**: [`main` @ 9760c1c](https://github.com/cs471-hmp/qflex/commit/9760c1c). Its Python code is what the runner calls. The simulators come from the Docker image
  `ghcr.io/parsa-epfl/qflex:qflex-worm-release-3.5.1` (qflex `VERSION` 3.5.1).
- **fw-qemu** ([cs471-hmp/fw-qemu](https://github.com/cs471-hmp/fw-qemu)), three builds (`qemu` in the run configs):
  - `orig`: [ff839e8](https://github.com/cs471-hmp/fw-qemu/commit/ff839e82cbdaf512ab6d540929685c00524cdc60), the
    original version. Sequential runs and perf runs of 8:8.
  - `qstats`: [b5ae24e](https://github.com/cs471-hmp/fw-qemu/commit/b5ae24e), adds the per-quantum host-time
    statistics. Parallel 8:8 runs.
  - `p3`: [c1c007a](https://github.com/cs471-hmp/fw-qemu/commit/c1c007a), adds the N:M scheduler. Runs whose map
    shares host cores.
- **WormCache** ([cs471-hmp/WormCache](https://github.com/cs471-hmp/WormCache)), two plugins that replace the one of
  the starter:
  - `std`: [af67c34](https://github.com/cs471-hmp/WormCache/commit/af67c34), pads the per-core structures to cache
    lines to avoid false sharing.
  - `coh`: [2e7f709](https://github.com/cs471-hmp/WormCache/commit/2e7f709), `std` plus the coherence-miss counters.
    `-coh` runs.

  The sources of the plugins that made the results are these two commits file for file, except `src/parameter.rs`,
  which is generated (step 4).

- **evaluation**: this branch (runner, run configs, analysis).

The server had 2 sockets of 12 cores, without SMT. Socket 0 has the even cores (0, 2, ..., 22), socket 1 the odd
ones. The maps of `env.json` put the vCPUs on the even cores of socket 0, except `8-8-socket1`, which uses the odd
cores 3 to 17 so that a second run can go at the same time. Core 1 runs the service commands of the
runner (`docker.service_core`). On another host, change the maps and the core map of step 3.

### 1. qflex and the container

```bash
W=/home/<user>/work                       # working folder: experiments, builds, outputs (env.json paths)
git clone --recurse-submodules https://github.com/cs471-hmp/qflex.git ~/qflex
cd ~/qflex && git checkout 9760c1c && git submodule update --init --recursive
uv run ./dep start-docker --worm --mounting-folder $W     # in tmux: the container lives as long as this shell
docker ps                                                  # its name goes into env.json docker.container
```

The container mounts `$W` at the same path, and the Python code of `~/qflex` over the one of the image. The runner
runs on the host and calls `docker exec <container> ...`. The fw-qemu URL in the `.gitmodules` of qflex
(`lorenzo-moni/cs-471-huot-moni-prunotto`) resolves to the same repository as `cs471-hmp/fw-qemu`.

If the host CPU has no AVX-512 and a Flexus simulator of the image dies with an illegal instruction, rebuild it in the
container: `just flexus semikraken <mem> && just flexus knottykraken <mem>`. It goes to `out/kraken/mem<mem>`, which
qflex prefers to the prebuilt `kraken_out`. The 4c workloads ran with the prebuilt one.

### 2. The three QEMU builds

`builds_dir` is `paths.builds_dir` of `env.json` (`$W/builds` on the server). The runner takes
`<builds_dir>/qemu/qemu-<name>`.

```bash
mkdir -p $W/builds/qemu
docker exec <container> cp /home/dev/qflex/fw-qemu-saved/build/qemu-system-aarch64 $W/builds/qemu/qemu-orig   # ff839e8, prebuilt

# qstats and p3: just fw-qemu (./configure --target-list=aarch64-softmmu --disable-gtk --enable-capstone
# --enable-zstd --disable-werror --with-bxdb=... && ninja -C build), in the image with the clone mounted
build_fw_qemu() {
    docker run --rm --entrypoint /bin/bash -v ~/qflex:/home/dev/qflex -w /home/dev/qflex \
        ghcr.io/parsa-epfl/qflex:qflex-worm-release-3.5.1 -lc 'just fw-qemu'
}
git -C ~/qflex/fw-qemu checkout b5ae24e && build_fw_qemu && cp ~/qflex/fw-qemu/build/qemu-system-aarch64 $W/builds/qemu/qemu-qstats
git -C ~/qflex/fw-qemu checkout c1c007a && build_fw_qemu && cp ~/qflex/fw-qemu/build/qemu-system-aarch64 $W/builds/qemu/qemu-p3
git -C ~/qflex/fw-qemu checkout b5ae24e                      # back to the submodule commit

grep -c -a -F 'slice_ns=%' $W/builds/qemu/qemu-*             # 1 only in qemu-p3 (the time slice of c1c007a)
```

### 3. The starters (4c/ws and 4c/dc)

A starter is an experiment that is initialized and trained until its U-IPC estimate reaches 5% error at 95%
confidence. Every run starts from a copy of it. Inside the container (`docker exec -it <container> bash`,
`cd /home/dev/qflex`), for `wl` = `ws`, then `dc`:

```bash
W=/home/<user>/work; wl=ws; E=$W/experiments/$wl-4c-001
A="--prebuilt-workload 4c/$wl --working-folder $W --experiment-name $wl-4c-001 --llc-size-per-tile-mb 2 --no-unique --quantum-size-ns 10000 --parallel"
./qflex image pull 4c/$wl --working-folder $W
./qflex initialize $A
```

`initialize` writes `$E/cfg/core_info.csv` with `host_core_idx` (first column) 0 to 7. Set it to `0,2,4,...,14`
(the 8 vCPUs on 8 cores of socket 0, core 1 left free), and set it again after every `train`, which rewrites the
file. Then repeat sampling and training until `result` exits with 0:

```bash
n=30
while :; do
    ./qflex fw --loadvm-name init_warmed --sample-size $n $A
    chunk=$(( (n + 15) / 16 )); ./qflex partition --partition-count $(( (n + chunk - 1) / chunk )) $A
    ./qflex run-partition --warming-ratio 2 --measurement-ratio 1 $A
    ./qflex result $A && break           # 255: the precision is not reached, $E/NEXT_SAMPLE_SIZE says how many samples
    n=$(cat $E/NEXT_SAMPLE_SIZE)
    ./qflex train $A                     # then the core map again
    ./qflex partition-cleanup $A
done
./qflex partition-cleanup $A
mv $E $W/experiments/$wl-4c-starter
ln -sfn $W/experiments/$wl-4c-starter/cfg/core_info.csv $W/experiments/$wl-4c-starter/run/core_info.csv
```

For reference, ws needed 179 samples. The starters keep the plain WormCache that `initialize` built: the runs replace
it with the padded plugins of step 4. A starter takes 25 to 40 GB; `image pull` needs about 45 GB free.

### 4. The padded WormCache plugins

A plugin is compiled for one configuration: `src/parameter.rs` has the core count and the cache sizes as constants.
It must be the `cfg/parameter.rs` that `initialize` wrote in the starter, the same for ws and dc at 4c. The runner
checks it against `<builds_dir>/wormcache/<plugin>/src/src/parameter.rs`.

```bash
B=$W/builds/wormcache
git clone https://github.com/cs471-hmp/WormCache.git $B/std/src && git -C $B/std/src checkout af67c34
git clone https://github.com/cs471-hmp/WormCache.git $B/coh/src && git -C $B/coh/src checkout 2e7f709
for v in std coh; do
    cp $W/experiments/ws-4c-starter/cfg/parameter.rs $B/$v/src/src/parameter.rs
    docker exec <container> bash -lc "cd $B/$v/src && cargo build --release"
    cp $B/$v/src/target/release/libworm_cache.so $B/$v/src/target/release/checkpoint_conversion $B/$v/
done
grep -c -a PrivateCacheCoherenceMiss $B/{std,coh}/libworm_cache.so   # 0 for std, more for coh (the runner checks it)
```

The original builds used cargo/rustc 1.99.0 of the image. The release profile keeps debug info, so the MD5 of the
binaries depends on the build path: yours will differ from the ones in `env.json` (step 5).

### 5. `runner/configs/env.json`

Set it for your host. The runner checks every file it names before a run.

- `paths`: `work_dir` (`$W`), `out_work_dir` (where the runs go, `$W/padded` on the server), `builds_dir`,
  `qflex_dir` (`~/qflex`, the preflight checks that its CLI has `--time-slice-ns`), and for the perf runs
  `perf_script` (a copy of `runner/run_fw_perf.py`, whose MD5 starts with `perf_script_md5_prefix` b0541762) and
  `perf_python` (the Python that runs it).
- `docker.container`: the name from `docker ps`. `docker.service_core`: the host core of the service commands.
- `starters`: the folders of step 3. Only `4c/ws` and `4c/dc` are needed for `final.csv`; the `8c` entries are not.
  `starters_drive` is for the team (see [below](#starters-from-google-drive)): leave it out and run with `--no-download`.
- `qemu_md5`: a prefix of the MD5 of each `qemu-<name>`. `plugins`: the full MD5 of `libworm_cache.so` and
  `checkpoint_conversion` of `std` and `coh`. Put yours there:
  `md5sum $W/builds/qemu/qemu-* $W/builds/wormcache/{std,coh}/{libworm_cache.so,checkpoint_conversion}`.
- `maps`: the host core of each vCPU (servers first, then clients). A repeated core is time multiplexing.
- `disk.min_gb`: free space a run needs before it starts (38 GB for ws fw). Each finished run leaves about 1.1 GB in
  `<out_work_dir>/experiments/`.

### 6. Run the experiments

`runner/configs/dc/4c.json` (48 runs) and `runner/configs/ws/4c.json` (44) hold the 90 runs of
`analysis/runs/final.csv`, plus one sequential `-coh` run each, which is not in that list:

- 8:8, 8:4, 8:4-packed and 8:2, three repetitions each, alone and with `perf stat` (`-hitm`);
- one `perf c2c` run (`-c2c`) of each of these four;
- 8:4 and 8:4-packed with time slices of 5000 and 2500 ns (10000 in the others);
- other pairings of the vCPUs: `8-4-split`, `8-4-three`, `8-2-servers`, and for dc only `8-2-s02-s13`, `8-2-s03-s12`,
  `8-2-c02-c13`, `8-2-c03-c12`;
- the coherence-miss runs (`-coh`) of 8:8, 8:2 and 8:4-packed (with the three time slices);
- the sequential run, with the `std` and with the `coh` plugin;
- the validation runs (`val`) of 8:2 and sequential, with more samples (59 for dc, 250 for ws).

From the root of this repository, on the host:

```bash
python3 runner/main.py -n --no-download runner/configs/{dc,ws}/4c.json              # status and preflight, runs nothing
taskset -c 1 python3 runner/main.py --no-download runner/configs/{dc,ws}/4c.json   # in tmux
```

They run in series: about 39 h for dc and 139 h for ws. To resume after a stop, run the same command again: a run with
`<out_work_dir>/results/<run>/DONE` is skipped, an interrupted one is deleted and restarted.

The perf runs need `perf` on the host and `/proc/sys/kernel/perf_event_paranoid` at 0 or less. Their events are the
ones of the server CPU (Haswell-EP): on another CPU, change `DEFAULT_EVENTS` in `runner/run_fw_perf.py`, its copy and
`perf_script_md5_prefix`.

### 7. Copy the results and build the tables

Copy the folders of the runs from the server into `results/`, where `final.csv` looks for them:

| On the server                      | In this repository               | Column of `final.csv` |
| ---------------------------------- | -------------------------------- | --------------------- |
| `<out_work_dir>/experiments/<run>` | `results/padded/<wl>/4c/<run>`   | `experiment`          |
| `<out_work_dir>/perf_runs/<dir>`   | `results/padded/perf_runs/<dir>` | `perf_dir`            |

The name of a `perf_runs` folder ends with the time of the run: put yours in the `perf_dir` column.

Then run the commands of [Usage](#usage) and `bash reproducibility/make_figures.sh`.

### Coherence-miss counters

`coherence-check/` holds the test of the `coh` plugin, from qflex PR #3 (`coherence-miss`, 449ec7a):

- `fs.c`: each thread is pinned to one vCPU and increments its own counter forever. `fs 0 <cpus>` puts all counters
  in one 64-byte line (false sharing), `fs 1 <cpus>` gives each its own line. Static build for the aarch64 guest:
  `gcc -O2 -static -pthread -o fs fs.c`.
- `fs.micro.args`: the qflex arguments of the test (4 measured cores, `--double-cores`, 10 µs quantum, 0.5 s
  simulated, image `fs-micro.qcow2` used directly). Change `--working-folder` (`/home/cs471-hmp/work-fs`) to yours.
  Copy it to `~/qflex/micro_scripts/`, which the container mounts, and run a command with
  `xargs -a ./micro_scripts/fs.micro.args -- ./qflex <command> ...`.
- `coherence_check.py`: reads `statistics.final.csv` files and checks that I + D coherence misses equal the total, that
  the total is at most the private-cache misses, and that the false-sharing cores have at least 10 times the coherence
  MPKI of the padded ones. `--expect-zero` is for a build with `TRACK_COHERENCE_MISSES = false`
  (`hierarchy.rs` of 2e7f709); `--wall-on`/`--wall-off` give the overhead of the tracking.

A snapshot with `fs 0` on vCPUs 0-1 and `fs 1` on vCPUs 2-3, then `./qflex fw` from it 3 times with
the tracking on and 3 times with it off, then
`python3 coherence_check.py <run>/statistics.final.csv ... --shared 0,1 --padded 2,3 --wall-on ... --wall-off ...`.
All checks passed: about 230 coherence MPKI on the false-sharing cores against about 0.001 on the padded ones. The
tracking costs +12.7% wall time in this worst case.

To regenerate the report figures and tables from the compact inputs committed under `reproducibility/report/`, run `uv sync` and then:

```bash
bash reproducibility/make_figures.sh --report-only
```

No raw experiment archives are needed. Each figure and table has its own folder, numbered as in the report.

## Starters from Google Drive

For the team, the starters made in step 3 are also on Drive, so a run does not need to rebuild them. The disk of the
server holds one starter (25-40 GB) at a time. Every starter of `starters` in `runner/configs/env.json`
has its `.tar.gz` on Drive, listed in `starters_drive` as an rclone path (`remote:folder/file.tar.gz`; the archive may
hold the starter folder or its content). When a run needs a starter that is not on the disk, the runner deletes the
other starters (only those with a Drive path, so they can be fetched again), downloads the right one to
`download.staging_dir` (`/dev/shm`, RAM), unpacks it next to its final place and removes the archive.
Download streams and decompression threads are all the cores (`download.threads` to lower them if Drive throttles).

```bash
python3 runner/main.py runner/configs/ws/4c.json                 # downloads ws-4c-starter if it is missing
python3 runner/main.py --no-download runner/configs/ws/4c.json   # never downloads nor deletes a starter
```

Needs `rclone` with the Drive remote configured (`rclone config`; the name before `:` in `starters_drive`) and `tar`.
Only `rapidgzip` decompresses a normal `.tar.gz` on all the cores; `pigz` is partly parallel, plain `gzip` is one core
(the runner uses the first one it finds, in this order, and warns about `gzip`). If the archive does not fit in
`/dev/shm` (half the RAM by default), set `download.staging_dir` to a folder on disk. The preflight (`-n`) checks the
tools and that the Drive file exists, without downloading.
