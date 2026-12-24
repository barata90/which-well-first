# Method validation on independent synthetic realisations

Seeds: 1, 2, 3, 4, 5, 6, 7, 8 (8 runs of the full pipeline). Thresholds were set on seed 42 and not changed for these runs.

## Data-quality rules (pooled)

| rule_id   |   injected |   caught |   flagged |   flagged_known |   recall_% |   precision_% |
|:----------|-----------:|---------:|----------:|----------------:|-----------:|--------------:|
| DQ01      |       6869 |     6869 |      6869 |            6869 |      100   |         100   |
| DQ02      |        856 |      856 |       856 |             856 |      100   |         100   |
| DQ03      |        338 |      337 |       347 |             347 |       99.7 |         100   |
| DQ04      |        178 |      169 |       165 |             165 |       94.9 |         100   |
| DQ05      |        919 |      915 |       915 |             915 |       99.6 |         100   |
| DQ06      |         24 |       24 |        24 |              24 |      100   |         100   |
| DQ07      |         32 |       32 |         0 |               0 |      100   |         nan   |
| DQ08      |         16 |       16 |         0 |               0 |      100   |         nan   |
| DQ09      |         72 |       50 |        62 |              58 |       69.4 |          93.5 |
| DQ10      |         32 |       32 |         0 |               0 |      100   |         nan   |
| DQ11      |         24 |       24 |         0 |               0 |      100   |         nan   |
| DQ12      |         16 |       16 |         0 |               0 |      100   |         nan   |
| DQ13      |         24 |       24 |         0 |               0 |      100   |         nan   |

## SCP detection (annulus level, pooled)

| method                        |   TP |   FP |   FN |   recall_min |   recall_max |   precision_% |   recall_% |
|:------------------------------|-----:|-----:|-----:|-------------:|-------------:|--------------:|-----------:|
| 24-h bleed-down/build-up test |  231 |   15 |   51 |        0.767 |        0.944 |          93.9 |       81.9 |
| Either method                 |  270 |   17 |   12 |        0.914 |        1     |          94.1 |       95.7 |
| SCADA build-up model          |  255 |    2 |   27 |        0.8   |        1     |          99.2 |       90.4 |

## Reliability model: does the 95% interval cover the simulated value?

| covariate   |   true_value |   mean_estimate |   ci_coverage |
|:------------|-------------:|----------------:|--------------:|
| h2s         |         0.7  |           0.694 |           100 |
| offshore    |         1    |           1.033 |           100 |
| vendor_B    |         0.55 |           0.584 |           100 |
| vendor_C    |         1.15 |           1.189 |            88 |

## Python vs SQL categorization parity: 0 mismatches
