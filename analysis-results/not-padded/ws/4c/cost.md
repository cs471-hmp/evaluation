**Cost and gain over 8:8 (n = runs; std only with 3 or more runs; a dash means not recorded)**

| Config | Runs | Host cores | Wall time (s) | Cost (core-s/sim-s) | Gain | Efficiency (MIPS/core) | Barrier (%) | QEMU |
|---|---|---|---|---|---|---|---|---|
| 8:8 | 3 | 8 | 15,147 ± 362 | 24,236 ± 579 | 1.00 | 0.94 ± 0.02 | 65.9 ± 0.6 | 79669630 |
| 8:4 | 1 | 4 | 13,877 | 11,102 | 2.18 | 2.05 | 35.9 | ff32df96 |
| 8:4-packed | 1 | 4 | 11,589 | 9,271 | 2.61 | 2.46 | 59.4 | ff32df96 |
| 8:4-half | 1 | 4 | 13,298 | 10,639 | 2.28 | 2.14 | 36.9 | ff32df96 |
| 8:2 | 1 | 2 | 11,169 | 4,468 | 5.42 | 5.10 | 21.5 | ff32df96 |
| 8:2-servers | 1 | 2 | 16,547 | 6,619 | 3.66 | 3.50 | 47.5 | ff32df96 |
| seq | 1 | 1 | 16,795 | 3,359 | 7.22 | 6.77 | – | cb899959 |
