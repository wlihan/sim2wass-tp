# Native IMU Smoke Audit

- verdict: `NATIVE_IMU_PASS`
- source: `metadata/imu.json`
- samples: `5476` (5475 with valid acceleration)
- synchronized pose frames: `180`
- sample rate: `49.999 Hz` (median dt `0.020000 s`)
- dt range: `0.019997`–`0.020004 s`
- accelerometer norm median: `9.8245 m/s²`
- gyroscope norm median: `0.5022 rad/s`
- integrated-gyro vs pose angle error (median / p95 / max): `1.1352 / 1.1549 / 1.1630 deg`

## Checks

- `high_rate_source`: PASS
- `sample_rate_at_least_20_hz`: PASS
- `sample_rate_matches_metadata`: PASS
- `finite_and_monotonic`: PASS
- `gravity_norm_median`: PASS
- `frame_contract`: PASS
- `orientation_median`: PASS
- `orientation_p95`: PASS

The orientation check initializes every synchronized pose interval from `poses.json`, integrates the high-rate body-frame gyroscope, and compares the result with the next pose quaternion. This isolated test does not hide accumulated drift inside the model.
