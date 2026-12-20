**Simulated L1D coherence misses on server vCPUs (-coh instrumented WormCache, ratio vs. 8:8-coh)**

| Config | Runs | Host cores | L1D misses (M) | L1D coh. misses | L1I coh. misses | Coh. / L1D miss (%) | Coh. / ki | vs. 8:8-coh | Inval. / ki |
|---|---|---|---|---|---|---|---|---|---|
| 8:8-coh | 1 | 8 | 59.49 | 385,551 | 3 | 0.65% | 0.00449 | 1.00× | 0.0443 |
| 8:4-packed-coh | 1 | 4 | 58.63 | 276,648 | 1 | 0.47% | 0.00322 | 0.72× | 0.0409 |
| 8:4-packed-half-coh | 1 | 4 | 59.26 | 348,751 | 4 | 0.59% | 0.00400 | 0.89× | 0.0434 |
| 8:4-packed-quarter-coh | 1 | 4 | 56.62 | 310,558 | 6 | 0.55% | 0.00359 | 0.80× | 0.0413 |
| seq-coh | 1 | 1 | 56.78 | 299,197 | 1 | 0.53% | 0.00342 | 0.76× | 0.0418 |
