# sim2wass 数据审计

生成时间：2026-11-11T16:36:59+08:00

## 摘要

- 登记/发现 run：204
- 当前文件可访问：204
- 可解析独立波浪组：149
- 核心域候选组（3–10 s，排除 smoke/calib）：119
- 文件验证可用组：149
- 状态：{'usable': 202, 'rejected': 2}
- 平台模式：{'moving': 201, 'unknown': 1, 'stationary': 2}
- 多 run 波浪组：31
- 组内相机配置冲突：6

## 海况覆盖

- 候选 Tp 分组：{'[0,4)': 8, '[4,6)': 28, '[6,8)': 71, '[8,10)': 12}
- 候选 Hs 分组：{'[0.5,1)': 39, '[1.5,2)': 16, '[1,1.5)': 35, '[2,2.5)': 27, '[2.5,3)': 2}
- 候选浪向：{'60': 30, '-60': 28, '0': 39, '180': 2, '90': 11, '-90': 9}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| tp_balance_20261111_102005_shortmore05 | True | 1 | 1 | 3.00 | 0.89 | 60 | 0.5 | moving |
| tp_balance_20261111_102005_shortmore02 | True | 1 | 1 | 3.07 | 1.55 | 60 | 0.5 | moving |
| wave_5234c1f43487 | True | 1 | 1 | 3.11 | 0.90 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_shortmore06 | True | 1 | 1 | 3.23 | 1.41 | -60 | 0.5 | moving |
| tp_height_20261111_height_shorta | False | 3 | 3 | 3.35 | 0.86 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_shortmore03 | True | 1 | 1 | 3.36 | 0.86 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_shortmore01 | True | 1 | 1 | 3.36 | 0.95 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_short03 | True | 1 | 1 | 3.45 | 1.56 | 0 | 0.5 | moving |
| wave_9bc4a5a0607e | False | 1 | 1 | 3.62 | 1.49 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_shortmore04 | True | 1 | 1 | 3.70 | 1.45 | 0 | 0.5 | moving |
| tp_pilot_smoke_20261102_150626_tp4_w2.8_d0 | False | 1 | 1 | 4.00 | 1.44 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_short01 | True | 1 | 1 | 4.04 | 0.82 | -60 | 0.5 | moving |
| tp_height_20261111_height_shortb | False | 3 | 3 | 4.15 | 0.96 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_short04 | True | 1 | 1 | 4.15 | 0.96 | 0 | 0.5 | moving |
| tp_pilot_20261102_151136_tp4_w2.8_d180 | True | 3 | 3 | 4.36 | 1.51 | 180 | 0.5;3;6 | moving |
| tp_balance_20261111_102005_short02 | True | 1 | 1 | 4.40 | 1.62 | 60 | 0.5 | moving |
| wave_2fd1ec519752 | True | 1 | 1 | 4.63 | 0.88 | 60 | 0.5 | moving |
| tp_balance_20261111_102005_low01 | True | 1 | 1 | 4.66 | 0.50 | 60 | 0.5 | moving |
| tp_pilot_20261102_151136_tp4_w2.8_d90 | True | 3 | 3 | 4.67 | 1.50 | 90 | 0.5;3;6 | moving |
| wave_7db08179a48c | True | 2 | 2 | 4.75 | 0.81 | 60 | 0.5 | moving |
| wave_88d5a758ea19 | True | 1 | 1 | 4.69 | 1.43 | 60 | 0.5 | moving |
| wave_f652e059c839 | True | 2 | 2 | 4.76 | 2.14 | 60 | 0.5 | moving |
| wave_dcfb660fc86d | True | 1 | 1 | 4.73 | 2.06 | 60 | 0.5 | moving |
| wave_50619934bf62 | True | 2 | 2 | 4.75 | 0.84 | -60 | 0.5 | moving |
| wave_f7bd01d01819 | True | 1 | 1 | 4.74 | 0.88 | 0 | 0.5 | moving |
| wave_9a7fe2119c2e | True | 2 | 2 | 4.76 | 2.20 | -60 | 0.5 | moving |
| wave_03da61a5d9c1 | True | 2 | 2 | 4.78 | 0.84 | 0 | 0.5 | moving |
| wave_0ee84560db79 | True | 1 | 1 | 4.75 | 1.48 | 0 | 0.5 | moving |
| wave_fde02a757f2d | True | 1 | 1 | 4.76 | 2.16 | -60 | 0.5 | moving |
| wave_d06412f33a78 | True | 2 | 2 | 4.80 | 2.22 | 0 | 0.5 | moving |
| wave_270a119aa862 | True | 1 | 1 | 4.77 | 1.47 | -60 | 0.5 | moving |
| wave_4b0ee72f5402 | True | 1 | 1 | 4.77 | 2.15 | 0 | 0.5 | moving |
| wave_5e7530a4e3aa | False | 1 | 1 | 4.77 | 1.39 | 0 | 0.5 | moving |
| wave_167e30e446c3 | False | 2 | 2 | 4.86 | 1.24 | 0 | 0.5 | moving |
| tp_pilot_20261102_151136_tp4_w2.8_d0 | True | 3 | 3 | 4.98 | 1.51 | 0 | 0.5;3;6 | moving |
| tp_pilot_smoke_20261102_151024_tp4_w2.8_d0 | False | 1 | 1 | 4.98 | 1.51 | 0 | 0.5 | moving |
| wave_fc33484a7afa | True | 1 | 1 | 5.00 | 0.87 | 0 | 0.5 | moving |
| wave_6ad5f6b3e21f | False | 1 | 1 | 5.05 | 1.33 | 60 | 0.5 | moving |
| wave_882b836b5aa7 | True | 1 | 1 | 5.06 | 1.48 | 0 | 0.5 | moving |
| wave_9b8af150ea6c | False | 1 | 1 | 5.16 | 1.78 | 0 | 0.5 | moving |
| wave_098fb7f91226 | False | 1 | 1 | 5.24 | 1.43 | 0 | 0.5 | moving |
| wave_08faa5b58858 | True | 1 | 1 | 5.38 | 2.21 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_mode01 | True | 2 | 2 | 5.52 | 1.49 | 0 | 0;0.5 | moving;stationary |
| tp_height_20261111_height_mida | False | 3 | 3 | 5.58 | 1.42 | 0 | 0.5 | moving |
| wave_1451bcf5be51 | False | 1 | 1 | 5.77 | 6.38 | 0 | 0.5 | moving |
| tp_pilot_20261102_151136_tp9_w2.8_d0 | True | 3 | 3 | 5.83 | 1.15 | 0 | 0.5;3;6 | moving |
| wave_9189a1cbb3dc | False | 1 | 1 | 5.88 | 1.25 | 0 | 0.5 | moving |
| wave_741006c40abb | True | 1 | 1 | 5.90 | 2.14 | 0 | 0.5 | moving |
| wave_ff9b38f0e3f0 | True | 5 | 5 | 6.31 | 1.40 | 0 | 0.5;1;3;6 | moving |
| wave_c18cd4ffc6d2 | False | 1 | 1 | 5.91 | 1.35 | 0 | 0.5 | moving |
| wave_b06919ed2c7c | False | 1 | 1 | 5.92 | 0.15 | 0 | 0.5 | moving |
| wave_451aabd6be69 | True | 1 | 1 | 5.92 | 0.82 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_high01 | True | 1 | 1 | 6.02 | 2.85 | 0 | 0.5 | moving |
| wave_6648eebdbe82 | True | 2 | 2 | 6.13 | 0.76 | 0 | 0.5 | moving |
| wave_8d34389bf48d | False | 3 | 3 | 6.06 | 1.13 | 0 | 0.5 | moving |
| wave_9e5b6de460f8 | True | 2 | 2 | 6.14 | 2.00 | 0 | 0.5 | moving |
| tp_balance_smoke_20261111_102005 | False | 1 | 1 | 6.05 | 1.53 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_low02 | True | 1 | 1 | 6.07 | 0.57 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_long04 | True | 1 | 1 | 6.08 | 2.35 | 0 | 0.5 | moving |
| wave_f2c3bac1959a | True | 1 | 1 | 6.08 | 0.88 | 60 | 0.5 | moving |
| wave_ad95a33b50a4 | True | 1 | 1 | 6.09 | 1.50 | 60 | 0.5 | moving |
| wave_492ba7e036d7 | True | 1 | 1 | 6.11 | 2.20 | 60 | 0.5 | moving |
| tp_pilot_20261102_151136_tp9_w2.8_d90 | True | 3 | 3 | 6.11 | 1.17 | 90 | 0.5;3;6 | moving |
| wave_27dba79d00ad | False | 1 | 1 | 6.11 | 1.52 | 0 | 0.5 | moving |
| wave_d33191d4dab3 | True | 1 | 1 | 6.13 | 0.91 | 90 | 0.5 | moving |
| wave_b46a550e543a | True | 1 | 1 | 6.14 | 1.54 | 90 | 0.5 | moving |
| wave_efcab6f9ce90 | True | 1 | 1 | 6.14 | 2.26 | 90 | 0.5 | moving |
| wave_47d93dc0dcca | True | 1 | 1 | 6.17 | 2.16 | 0 | 0.5 | moving |
| wave_fca1efb41ca4 | True | 1 | 1 | 6.17 | 0.82 | 0 | 0.5 | moving |
| wave_1f697d7cb910 | True | 5 | 5 | 6.36 | 1.44 | 0 | 0.5;1;3;6 | moving |
| tp_balance_20261111_102005_long03 | True | 1 | 1 | 6.17 | 0.85 | -60 | 0.5 | moving |
| wave_8e2f2937ac64 | True | 1 | 1 | 6.19 | 0.90 | -60 | 0.5 | moving |
| wave_953fdd19df0b | True | 2 | 2 | 6.26 | 0.82 | 60 | 0.5 | moving |
| wave_384fbebbeedb | True | 2 | 2 | 6.26 | 2.17 | 60 | 0.5 | moving |
| wave_2791203a6248 | True | 1 | 1 | 6.20 | 1.53 | -60 | 0.5 | moving |
| wave_f635d87e5287 | True | 1 | 1 | 6.23 | 1.34 | 0 | 0.5 | moving |
| wave_1b23b4aa7e40 | True | 1 | 1 | 6.23 | 0.90 | -90 | 0.5 | moving |
| wave_59211673acf2 | True | 1 | 1 | 6.24 | 0.86 | 90 | 0.5 | moving |
| wave_fe55eebaa795 | True | 5 | 5 | 6.32 | 1.48 | 90 | 0.5;1;3;6 | moving |
| wave_c7a7967142ae | True | 1 | 1 | 6.25 | 0.84 | 60 | 0.5 | moving |
| wave_536774205388 | True | 1 | 1 | 6.25 | 2.28 | -60 | 0.5 | moving |
| wave_b7bf52bbd838 | True | 1 | 1 | 6.25 | 1.54 | -90 | 0.5 | moving |
| wave_0647d26c859f | True | 1 | 1 | 6.25 | 2.23 | 90 | 0.5 | moving |
| wave_8b6beced49dd | True | 1 | 1 | 6.25 | 1.44 | 60 | 0.5 | moving |
| wave_368f0c17c622 | True | 1 | 1 | 6.26 | 2.18 | 60 | 0.5 | moving |
| wave_00d47c243069 | True | 1 | 1 | 6.26 | 2.29 | -90 | 0.5 | moving |
| wave_91909c9d2950 | True | 1 | 1 | 6.29 | 0.89 | 60 | 0.5 | moving |
| wave_7845d68a70d4 | True | 1 | 1 | 6.29 | 1.57 | 60 | 0.5 | moving |
| wave_02bd6fa79dcd | True | 1 | 1 | 6.29 | 2.36 | 60 | 0.5 | moving |
| wave_854e8cd34b40 | True | 2 | 2 | 6.36 | 2.20 | -60 | 0.5 | moving |
| wave_782c48cc7e10 | True | 2 | 2 | 6.36 | 0.83 | -60 | 0.5 | moving |
| wave_8056fa8693a6 | True | 1 | 1 | 6.31 | 0.81 | 90 | 0.5 | moving |
| wave_1e7936e85e08 | True | 1 | 1 | 6.31 | 1.39 | 90 | 0.5 | moving |
| wave_5c8506cf1510 | True | 1 | 1 | 6.32 | 1.47 | 60 | 0.5 | moving |
| wave_9da8a478e48a | True | 1 | 1 | 6.32 | 2.12 | 90 | 0.5 | moving |
| wave_d4c1a44b2573 | True | 1 | 1 | 6.37 | 2.38 | -60 | 0.5 | moving |
| wave_d45419f500f2 | True | 1 | 1 | 6.37 | 1.59 | -60 | 0.5 | moving |
| wave_f7b0c5978eaa | True | 1 | 1 | 6.37 | 0.90 | -60 | 0.5 | moving |
| wave_7a9cd4715fc0 | True | 1 | 1 | 6.37 | 0.86 | -60 | 0.5 | moving |
| wave_521f16a5b384 | True | 1 | 1 | 6.38 | 1.48 | -60 | 0.5 | moving |
| wave_7982a5e9bf48 | True | 1 | 1 | 6.40 | 0.86 | -90 | 0.5 | moving |
| wave_536678cc1255 | True | 1 | 1 | 6.40 | 0.79 | 60 | 0.5 | moving |
| wave_c2686944377a | True | 1 | 1 | 6.40 | 2.24 | -60 | 0.5 | moving |
| wave_e2766bd9defc | True | 1 | 1 | 6.41 | 1.37 | 60 | 0.5 | moving |
| wave_4a91fe13e81d | True | 1 | 1 | 6.41 | 1.49 | -90 | 0.5 | moving |
| wave_b40304fc46a2 | True | 1 | 1 | 6.41 | 1.48 | -60 | 0.5 | moving |
| wave_8201b1710dca | True | 1 | 1 | 6.42 | 2.09 | 60 | 0.5 | moving |
| wave_6abf8db516b9 | True | 1 | 1 | 6.42 | 2.25 | -90 | 0.5 | moving |
| wave_4109f74849f9 | True | 1 | 1 | 6.59 | 0.82 | -60 | 0.5 | moving |
| wave_f4c1e2c88720 | True | 1 | 1 | 6.61 | 1.41 | -60 | 0.5 | moving |
| wave_72f76fca2d1f | True | 1 | 1 | 6.62 | 0.82 | -90 | 0.5 | moving |
| wave_5a7b816e9584 | True | 1 | 1 | 6.63 | 1.42 | -90 | 0.5 | moving |
| wave_215149016305 | True | 1 | 1 | 6.66 | 2.16 | -60 | 0.5 | moving |
| wave_d486f8e46e40 | True | 1 | 1 | 6.66 | 2.17 | -90 | 0.5 | moving |
| tp_balance_20261111_102005_long01 | True | 1 | 1 | 6.92 | 1.30 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_high02 | True | 1 | 1 | 7.19 | 2.83 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_long02 | True | 1 | 1 | 7.39 | 1.94 | 60 | 0.5 | moving |
| tp_pilot_20261102_151136_tp9_w2.8_d180 | True | 3 | 3 | 7.43 | 1.28 | 180 | 0.5;3;6 | moving |
| tp_long_20261102_155051_tp11_w2.8_seed101 | True | 1 | 1 | 7.47 | 1.10 | 0 | 0.5 | moving |
| tp_long_20261102_155051_tp12_w2.8_seed101 | True | 1 | 1 | 7.53 | 1.03 | 0 | 0.5 | moving |
| tp_height_20261111_height_longa | False | 3 | 3 | 7.60 | 1.01 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_longmore07 | True | 1 | 1 | 7.69 | 1.00 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_mode02 | True | 2 | 2 | 7.77 | 1.57 | 60 | 0;0.5 | moving;stationary |
| wave_541e6696d002 | True | 1 | 1 | 7.86 | 0.77 | 0 | 0.5 | moving |
| wave_795cf5275b6d | True | 1 | 1 | 7.88 | 1.33 | 0 | 0.5 | moving |
| wave_1f7dd3c48ca4 | True | 1 | 1 | 7.94 | 2.04 | 0 | 0.5 | moving |
| tp_height_20261111_height_longb | False | 3 | 3 | 8.07 | 1.26 | 60 | 0.5 | moving |
| tp_balance_20261111_102005_longmore02 | True | 1 | 1 | 8.12 | 1.25 | 60 | 0.5 | moving |
| wave_47fbbf226572 | True | 1 | 1 | 8.30 | 1.95 | -60 | 0.5 | moving |
| wave_cbe0b3a00bbf | True | 1 | 1 | 8.30 | 0.73 | -60 | 0.5 | moving |
| tp_long2_20261102_160643_tp11_w2.8_seed404 | True | 1 | 1 | 8.56 | 1.16 | 0 | 0.5 | moving |
| wave_0b8088ec2501 | True | 1 | 1 | 8.56 | 0.70 | 0 | 0.5 | moving |
| wave_a97bc8af059b | True | 1 | 1 | 8.57 | 1.87 | 0 | 0.5 | moving |
| wave_9326991d5e7a | True | 1 | 1 | 8.93 | 0.72 | 60 | 0.5 | moving |
| wave_91d0138cab3b | True | 1 | 1 | 8.96 | 1.91 | 60 | 0.5 | moving |
| tp_balance_20261111_102005_longmore04 | True | 1 | 1 | 9.06 | 0.93 | 0 | 0.5 | moving |
| tp_long2_20261102_160643_tp11_w2.8_seed606 | True | 1 | 1 | 9.07 | 1.41 | 0 | 0.5 | moving |
| tp_height_20261111_height_longc | False | 3 | 3 | 9.61 | 1.10 | 60 | 0.5 | moving |
| tp_balance_20261111_102005_longmore05 | True | 1 | 1 | 9.62 | 1.09 | 60 | 0.5 | moving |
| tp_long2_20261102_160643_tp11_w2.8_seed303 | True | 1 | 1 | 9.65 | 1.16 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_longmore08 | False | 1 | 1 | 10.53 | 1.40 | 60 | 0.5 | moving |
| tp_balance_20261111_102005_longmore06 | False | 1 | 1 | 10.80 | 1.11 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_longmore01 | False | 1 | 1 | 11.08 | 1.56 | 0 | 0.5 | moving |
| tp_long_20261102_155051_tp11_w2.8_seed202 | False | 1 | 1 | 11.18 | 1.18 | 0 | 0.5 | moving |
| tp_long2_20261102_160643_tp11_w2.8_seed505 | False | 1 | 1 | 11.77 | 1.17 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_longmore10 | False | 1 | 1 | 11.99 | 1.54 | 0 | 0.5 | moving |
| tp_balance_20261111_102005_longmore09 | False | 1 | 1 | 12.14 | 1.32 | -60 | 0.5 | moving |
| tp_balance_20261111_102005_longmore03 | False | 1 | 1 | 13.25 | 1.20 | -60 | 0.5 | moving |
| tp_long_20261102_155051_tp12_w2.8_seed202 | False | 1 | 1 | 13.40 | 1.22 | 0 | 0.5 | moving |

## 阻塞项与下一步

- 存在同一波浪组内相机/观测配置不一致，禁止直接合并训练。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/data_audit.json`
- run 清单：`reports/data_audit_runs.csv`
- 波浪组清单：`reports/data_audit_groups.csv`
