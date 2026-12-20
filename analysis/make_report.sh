#!/usr/bin/env bash
# Tables of one workload in analysis-results/<list>/<workload>/4c/. From the repository root:
#   bash analysis/make_report.sh --runs analysis/runs/final.csv --workload ws|dc
set -eu
cd "$(dirname "$0")/.."

if [ $# -ne 4 ] || [ "$1" != "--runs" ] || [ "$3" != "--workload" ]; then
    echo "Usage: bash analysis/make_report.sh --runs <list>.csv --workload ws|dc" >&2
    exit 2
fi
RUNS=$2
WORKLOAD=$4
case "$WORKLOAD" in
    ws) SIM_SECONDS=5.0 ;;
    dc) SIM_SECONDS=4.0 ;;
    *) echo "Error: --workload is ws or dc" >&2; exit 2 ;;
esac
OUT="analysis-results/$(basename "$RUNS" .csv)/$WORKLOAD/4c"
PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
failed=""

echo "=== report_cost"
"$PY" analysis/report_cost.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --baseline 8:8 --sim-seconds "$SIM_SECONDS" \
    || failed="$failed report_cost"

echo "=== report_work"
"$PY" analysis/report_work.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    || failed="$failed report_work"

echo "=== report_warming"
"$PY" analysis/report_warming.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --reference seq \
    || failed="$failed report_warming"

echo "=== report_uarch"
"$PY" analysis/report_uarch.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --baseline 8:8 --reference seq \
    || failed="$failed report_uarch"

echo "=== report_uipc"
"$PY" analysis/report_uipc.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --reference seq-val --confidence 95.0 --cores 0-3 --unit-size 1 --index 2 \
    || failed="$failed report_uipc"

echo "=== report_busy_servers"
"$PY" analysis/report_busy_servers.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --busy-us 9.0 --idle-us 0.5 --skip 3000 \
    || failed="$failed report_busy_servers"

echo "=== report_perf"
"$PY" analysis/report_perf.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --baseline 8:8 \
    || failed="$failed report_perf"

echo "=== report_coherence"
"$PY" analysis/report_coherence.py \
    --runs "$RUNS" --results results --out "$OUT" --workload "$WORKLOAD" \
    --baseline 8:8-coh \
    || failed="$failed report_coherence"

if [ -n "$failed" ]; then
    echo "Failed:$failed"
    exit 1
fi
