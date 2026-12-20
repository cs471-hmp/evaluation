"""
Decodes the warmed state of a checkpoint (run/snapshot_<k>.uarch): zstd-compressed rkyv 0.8 archives of WormCache.

rkyv 0.8, little endian: an archived Vec is {i32 pointer relative to its own position, u32 length}, usize is stored as
u32 and the root object is at the end of the file. The layouts below were derived from the files, not from the Rust
types: load() asserts on the sizes and on the uniqueness of the lines, so a change of WormCache shows up as an error.
"""

import subprocess

import numpy as np

CORES = 4
L1_SETS, L1_WAYS = 256, 4
LLC_SETS, LLC_WAYS = 8192, 16
STLB_SETS, STLB_WAYS = 256, 5


def raw(path) -> bytes:
    return subprocess.run(
        ["zstd", "-q", "-d", "-c", str(path)], check=True, stdout=subprocess.PIPE
    ).stdout


def vec(b: bytes, pos: int) -> tuple[int, int]:
    """Archived Vec at pos -> (offset of element 0, length)."""
    ptr, n = np.frombuffer(b, "<i4", 1, pos)[0], np.frombuffer(b, "<u4", 1, pos + 4)[0]
    return pos + int(ptr), int(n)


# Defined in WormCache/src/components/cache_hierarchy/common/private_cache/set_and_line.rs:PrivateCacheLine
LINE = np.dtype(
    {
        "names": ["id", "ts", "instr", "wr", "mod"],
        "formats": ["<u8", "<u8", "u1", "u1", "u1"],
        "offsets": [0, 8, 16, 17, 18],
        "itemsize": 24,
    }
)
# Defined in WormCache/src/components/cache_hierarchy/common/shared_cache/set_and_line.rs:SharedCacheBlock
LLC = np.dtype(
    {
        "names": ["id", "ts", "mod", "tag", "core"],
        "formats": ["<u8", "<u8", "u1", "u1", "<u4"],
        "offsets": [0, 8, 16, 20, 24],
        "itemsize": 32,
    }
)
# Defined in WormCache/src/components/cache_hierarchy/mmu/tlb.rs:TLBEntry
TLB = np.dtype(
    {
        "names": ["valid", "ts", "atag", "asid", "vpn", "ppn"],
        "formats": ["u1", "<u8", "u1", "<u2", "<u8", "<u8"],
        "offsets": [0, 8, 16, 18, 24, 32],
        "itemsize": 48,
    }
)

# Defined in WormCache/src/components/bp/fetch/btb.rs:BTBEntry
BTB = np.dtype(
    {
        "names": ["tag", "target", "ts", "bt"],
        "formats": ["<u8", "<u8", "<u8", "u1"],
        "offsets": [0, 8, 16, 24],
        "itemsize": 32,
    }
)

# Defined in WormCache/src/components/cache_hierarchy/common/directory.rs:DirectoryEntry
DIR = np.dtype(
    {
        "names": ["id", "lru", "vptr", "vlen", "in_llc", "shared"],
        "formats": ["<u8", "<u8", "<i4", "<u4", "u1", "u1"],
        "offsets": [0, 8, 16, 20, 24, 25],
        "itemsize": 32,
    }
)


def nested(b: bytes, pos: int, stride: int, dt: np.dtype) -> tuple[np.ndarray, int]:
    """Vec of sets (each `stride` bytes, starting with a Vec of dt) -> (all the entries, number of sets)."""
    off, n = vec(b, pos)
    out = []
    for i in range(n):
        o, m = vec(b, off + i * stride)
        if m:
            out.append(np.frombuffer(b, dt, m, o))
    return (np.concatenate(out) if out else np.empty(0, dt)), n


def load(folder) -> dict:
    r = {}
    # L1I, L1D: WormCache/src/checkpoint/helpers/private_cache.rs:HarvardPrivateCacheHelper
    b = raw(f"{folder}/harvard-0-worker-0.rkyv.zstd")
    off, n = vec(b, len(b) - 8)
    assert n == CORES
    for c in range(n):
        for name, o in (("L1I", 0), ("L1D", 8)):
            a, ns = nested(b, off + 16 * c + o, 28, LINE)
            assert ns == L1_SETS and len(a) == L1_SETS * L1_WAYS, (ns, len(a))
            v = a[(a["id"] & 1) == 1]  # bit 0 of the id is the valid bit
            assert len(np.unique(v["id"])) == len(v), "line twice in a cache"
            r[name, c] = np.sort(v["id"] >> 1)
            r[name + "mod", c] = int(v["mod"].sum())
    # LLC: WormCache/src/checkpoint/helpers/shared_cache.rs:SharedCacheHelper
    b = raw(f"{folder}/llc-0-shard-0.rkyv.zstd")
    a, ns = nested(b, len(b) - 12, 32, LLC)
    assert ns == LLC_SETS and len(a) == LLC_SETS * LLC_WAYS, (ns, len(a))
    v = a[(a["id"] & 1) == 1]
    assert len(np.unique(v["id"])) == len(v), "line twice in the LLC"
    r["LLC"], r["LLCmod"] = np.sort(v["id"] >> 1), int(v["mod"].sum())
    # Directory: WormCache/src/checkpoint/helpers/directory.rs:DirectoryHelper
    b = raw(f"{folder}/directory-0-shard-0.rkyv.zstd")
    a, _ = nested(b, len(b) - 8, 8, DIR)
    r["DIR"], r["DIRshared"] = np.sort(a["id"]), int(a["shared"].sum())
    # TLB (STLB): WormCache/src/checkpoint/helpers/mmu.rs:MMUsHelper
    b = raw(f"{folder}/mmus-0-worker-0.rkyv.zstd")
    off, n = vec(b, len(b) - 8)
    assert n == CORES
    for c in range(n):
        base = off + 88 * c
        assert b[base] == 1, ("MMU variant", b[base])
        a, ns = nested(b, base + 4 + 16, 12, TLB)
        assert ns == STLB_SETS and len(a) == STLB_SETS * STLB_WAYS, (ns, len(a))
        v = a[a["valid"] == 1]
        r["STLB", c] = np.unique(v["vpn"] * 70000 + v["asid"] * (v["atag"] == 1))
    # BTB: WormCache/src/checkpoint/helpers/bp.rs:FetchUnitHelper
    b = raw(f"{folder}/fetch-worker-0.rkyv.zstd")
    off, n = vec(b, len(b) - 8)
    assert n == CORES
    for c in range(n):
        o, m = vec(b, off + 80 * c)
        ent = []
        for i in range(m):
            oo, mm = vec(b, o + 8 * i)
            e = np.frombuffer(b, BTB, mm, oo)
            e = e[e["ts"] != 0]
            ent.append(e["tag"] * np.uint64(1 << 14) + np.uint64(i))
        r["BTB", c] = np.unique(np.concatenate(ent))
    return r


def common(a: np.ndarray, b: np.ndarray) -> float:
    """% of entries in common (Dice coefficient)."""
    if len(a) + len(b) == 0:
        return float("nan")
    return 200.0 * len(np.intersect1d(a, b, assume_unique=True)) / (len(a) + len(b))


STRUCTURES = ["LLC", "L1I", "L1D", "Directory", "TLB", "BTB"]


def similarity(x: dict, y: dict) -> dict:
    """% of entries in common of each structure of two checkpoints; the private ones are merged over the cores."""
    s = {"LLC": common(x["LLC"], y["LLC"]), "Directory": common(x["DIR"], y["DIR"])}
    for name, key in (("L1I", "L1I"), ("L1D", "L1D"), ("TLB", "STLB"), ("BTB", "BTB")):
        ux = np.unique(np.concatenate([x[key, c] for c in range(CORES)]))
        uy = np.unique(np.concatenate([y[key, c] for c in range(CORES)]))
        s[name] = common(ux, uy)
    return {k: s[k] for k in STRUCTURES}


def occupancy(x: dict) -> dict:
    """How full the caches of one checkpoint are, the share of modified lines, and the directory entries."""
    tot = lambda k: sum(len(x[k, c]) for c in range(CORES))
    return {
        "L1I valid (%)": 100 * tot("L1I") / (CORES * L1_SETS * L1_WAYS),
        "L1D valid (%)": 100 * tot("L1D") / (CORES * L1_SETS * L1_WAYS),
        "L1D modified (%)": 100
        * sum(x["L1Dmod", c] for c in range(CORES))
        / max(tot("L1D"), 1),
        "LLC valid (%)": 100 * len(x["LLC"]) / (LLC_SETS * LLC_WAYS),
        "LLC modified (%)": 100 * x["LLCmod"] / max(len(x["LLC"]), 1),
        "Directory entries": len(x["DIR"]),
        "Directory shared": x["DIRshared"],
    }
