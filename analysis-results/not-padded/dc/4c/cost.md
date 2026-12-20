**Cost and gain over 8:8 (n = runs; std only with 3 or more runs; a dash means not recorded)**

| Config | Runs | Host cores | Wall time (s) | Cost (core-s/sim-s) | Gain | Efficiency (MIPS/core) | Barrier (%) | QEMU |
|---|---|---|---|---|---|---|---|---|
| 8:8 | 1 | 8 | 2,210 | 4,420 | 1.00 | 3.84 | 49.4 | 79669630 |
| 8:4 | 1 | 4 | 2,919 | 2,919 | 1.51 | 5.94 | 28.4 | ff32df96 |
| 8:4-packed | 1 | 4 | 2,435 | 2,435 | 1.82 | 7.09 | 38.2 | ff32df96 |
| 8:4-packed-half | 1 | 4 | 2,372 | 2,372 | 1.86 | 7.09 | 38.0 | ff32df96 |
| 8:4-packed-quarter | 1 | 4 | 2,415 | 2,415 | 1.83 | 6.97 | 37.6 | ff32df96 |
| 8:2 | 1 | 2 | 3,419 | 1,710 | 2.59 | 10.49 | 16.0 | ff32df96 |
| seq | 1 | 1 | 6,261 | 1,565 | 2.82 | 12.15 | – | cb899959 |
