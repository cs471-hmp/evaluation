#!/usr/bin/env bash
# Redraws every figure of reproducibility/, one command per figure (run it from anywhere, after `uv sync`).
#   submitted-poster/  the submitted poster, from the data in its folders (figureN/data/)
#   poster/            poster style, from the current analysis-results/final/ (figure 4 from the
#                      timing.csv of the validation runs in results/padded/). Run make_report.sh first:
#                        bash analysis/make_report.sh --runs analysis/runs/final.csv --workload ws
#                        bash analysis/make_report.sh --runs analysis/runs/final.csv --workload dc
#   report/            the figures and tables of the report, from the data in their folders; the PDFs are copied to
#                      report/images/. --report-only skips both poster variants.
# Every script writes SVG, PDF and PNG, and copies the files it drew the figure from to figureN/data/.
set -e
cd "$(dirname "$0")/.."

if [[ "${1:-}" != "--report-only" ]]; then
# Submitted poster
SP=reproducibility/submitted-poster
.venv/bin/python analysis/plots/figure_barrier.py \
    --ws $SP/figure1/data/ws_cost.csv --dc $SP/figure1/data/dc_cost.csv --out $SP/figure1
.venv/bin/python analysis/plots/figure_h1_cost_wall.py \
    --ws $SP/figure2/data/ws_cost.csv --dc $SP/figure2/data/dc_cost.csv --auto-ylim --out $SP/figure2
.venv/bin/python analysis/plots/figure_h2_perf.py \
    --ws $SP/figure3/data/ws_perf.csv --dc $SP/figure3/data/dc_perf.csv --ylim 1.85 --out $SP/figure3
.venv/bin/python analysis/plots/figure_h3_poster.py \
    --ws-82 $SP/figure4/data/ws_82_timing.csv --ws-seq $SP/figure4/data/ws_seq_timing.csv \
    --dc-82 $SP/figure4/data/dc_82_timing.csv --dc-seq $SP/figure4/data/dc_seq_timing.csv --out $SP/figure4
.venv/bin/python analysis/plots/figure_h4_worker.py \
    --qstats-root $SP/figure5/data --ws-xlim 215 --dc-xlim 48 --out $SP/figure5

# Poster style, current analysis-results/final/
.venv/bin/python analysis/plots/figure_barrier.py --runs analysis/runs/final.csv --out reproducibility/poster/figure1
.venv/bin/python analysis/plots/figure_h1_cost_wall.py --runs analysis/runs/final.csv --auto-ylim --out reproducibility/poster/figure2
.venv/bin/python analysis/plots/figure_h2_perf.py --runs analysis/runs/final.csv --ylim 1.6 --out reproducibility/poster/figure3
.venv/bin/python analysis/plots/figure_h3_poster.py --ws-82 results/padded/ws/4c/ws-4c-val-8-2-p3/timing.csv --ws-seq results/padded/ws/4c/ws-4c-val-seq/timing.csv --dc-82 results/padded/dc/4c/dc-4c-val-8-2-p3/timing.csv --dc-seq results/padded/dc/4c/dc-4c-val-seq/timing.csv --out reproducibility/poster/figure4
.venv/bin/python analysis/plots/figure_h4_worker.py --runs analysis/runs/final.csv --ws-xlim 215 --dc-xlim 48 --out reproducibility/poster/figure5

fi

# Report: folders numbered as in the report, files named like their folder, each drawn from its own data/.
# Figure 1 is drawn by hand; Table II lists the mappings and has no data.
R=reproducibility/report
report_figure() {  # <folder> <script> [options]
    .venv/bin/python analysis/plots/$2 "${@:3}" --out $R/$1 --name $1
}
report_figure figure2-barrier-baseline figure_problem_analysis.py barrier --results $R/figure2-barrier-baseline/data
report_figure figure3-host-cache figure_problem_analysis.py cache --results $R/figure3-host-cache/data
report_figure figure4-h1-barrier figure_barrier.py --style report \
    --ws $R/figure4-h1-barrier/data/ws_cost.csv --dc $R/figure4-h1-barrier/data/dc_cost.csv
report_figure figure5-host-events figure_h2_perf.py --style report --ylim 1.6 \
    --ws $R/figure5-host-events/data/ws_perf.csv --dc $R/figure5-host-events/data/dc_perf.csv
report_figure figure6-h4-mapping figure_h4_report.py mapping --results $R/figure6-h4-mapping/data
report_figure figure7-h4-worker figure_h4_report.py worker --results $R/figure7-h4-worker/data
.venv/bin/python analysis/report_tables.py --out $R


for pair in figure2-barrier-baseline:problem_barrier_per_thread figure3-host-cache:problem_host_cache \
    figure4-h1-barrier:f7_barrier_poster figure5-host-events:f10_h2_perf \
    figure6-h4-mapping:f12_h4_mapping_wall figure7-h4-worker:f12_h4_worker_breakdown; do
    cp $R/${pair%%:*}/${pair%%:*}.pdf report/images/${pair#*:}.pdf
done
