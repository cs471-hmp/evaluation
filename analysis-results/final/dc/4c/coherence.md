**Simulated L1D coherence misses on server vCPUs (-coh instrumented WormCache, ratio vs. 8:8-coh)**

| Config | Runs | Host cores | L1D misses (M) | L1D coh. misses | L1I coh. misses | Coh. / L1D miss (%) | Coh. / ki | vs. 8:8-coh | Inval. / ki |
|---|---|---|---|---|---|---|---|---|---|
| 8:8-coh | 1 | 8 | 50.99 | 2,016,440 | 0 | 3.95% | 0.10625 | 1.00× | 0.3371 |
| 8:4-packed-coh | 1 | 4 | 49.58 | 1,898,649 | 0 | 3.83% | 0.09583 | 0.90× | 0.3132 |
| 8:4-packed-half-coh | 1 | 4 | 49.91 | 1,964,117 | 0 | 3.94% | 0.10265 | 0.97× | 0.3385 |
| 8:4-packed-quarter-coh | 1 | 4 | 50.88 | 1,971,497 | 0 | 3.87% | 0.10225 | 0.96× | 0.3308 |
| 8:2-coh | 1 | 2 | 45.28 | 1,774,819 | 0 | 3.92% | 0.07826 | 0.74× | 0.2554 |
