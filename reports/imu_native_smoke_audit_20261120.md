# Native IMU Smoke Audit

- samples: `60`
- median dt: `0.500000 s`
- accelerometer norm median: `9.8783 m/s²`
- gyroscope norm median: `0.5018 rad/s`

## Correlation with pose-derived diagnostic

| signal | x | y | z |
|---|---:|---:|---:|
| accelerometer | +0.9666 | +0.7561 | +0.9922 |
| gyroscope | +0.2407 | -0.0033 | -0.0244 |

The pose-derived signal is diagnostic only; native sensor samples are the authoritative T019 output.
