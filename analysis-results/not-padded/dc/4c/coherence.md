**Simulated L1D coherence misses on server vCPUs (-coh instrumented WormCache, ratio vs. 8:8-coh)**

| Config | Runs | Host cores | L1D misses (M) | L1D coh. misses | L1I coh. misses | Coh. / L1D miss (%) | Coh. / ki | vs. 8:8-coh | Inval. / ki |
|---|---|---|---|---|---|---|---|---|---|
| 8:8-coh | 1 | 8 | 50.57 | 1,936,285 | 0 | 3.83% | 0.10278 | 1.00× | 0.3221 |
| 8:4-packed-coh | 1 | 4 | 49.44 | 1,890,201 | 0 | 3.82% | 0.09437 | 0.92× | 0.2968 |
| 8:4-packed-half-coh | 1 | 4 | 49.26 | 1,950,475 | 0 | 3.96% | 0.10196 | 0.99× | 0.3163 |
| 8:4-packed-quarter-coh | 1 | 4 | 49.80 | 1,979,698 | 0 | 3.98% | 0.10254 | 1.00× | 0.3192 |
| 8:2-coh | 1 | 2 | 45.21 | 1,769,598 | 0 | 3.91% | 0.07765 | 0.76× | 0.2536 |
| seq-coh | 1 | 1 | 56.90 | 2,204,270 | 0 | 3.87% | 0.09863 | 0.96× | 0.3298 |
