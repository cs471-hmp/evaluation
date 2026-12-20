**Simulated L1D coherence misses on server vCPUs (-coh instrumented WormCache, ratio vs. 8:8-coh)**

| Config | Runs | Host cores | L1D misses (M) | L1D coh. misses | L1I coh. misses | Coh. / L1D miss (%) | Coh. / ki | vs. 8:8-coh | Inval. / ki |
|---|---|---|---|---|---|---|---|---|---|
| 8:8-coh | 1 | 8 | 59.56 | 382,724 | 7 | 0.64% | 0.00442 | 1.00× | 0.0455 |
| 8:4-packed-coh | 1 | 4 | 56.90 | 277,175 | 1 | 0.49% | 0.00315 | 0.71× | 0.0394 |
| 8:4-packed-half-coh | 1 | 4 | 59.65 | 374,789 | 10 | 0.63% | 0.00428 | 0.97× | 0.0440 |
| 8:4-packed-quarter-coh | 1 | 4 | 60.86 | 341,440 | 3 | 0.56% | 0.00390 | 0.88× | 0.0423 |
| 8:2-coh | 1 | 2 | 58.89 | 352,651 | 8 | 0.60% | 0.00409 | 0.93× | 0.0434 |
