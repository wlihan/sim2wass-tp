# Experiment Records

每个实验一个目录：

```text
experiments/<experiment-id>/
  meta.json
  command.txt
  logs.txt
  summary.md
  metrics.json / predictions.csv / figures...
```

统一入口：

```bash
./scripts/run_experiment.sh \
  --id TP-EXP-001 \
  --description "test hypothesis" \
  -- python -m viat.cv_benchmark ...
```

执行器自动记录：

- 完整命令和退出码；
- Git commit、脏工作区状态；
- 数据登记表 SHA256；
- Python、PyTorch、CUDA 和 GPU；
- 开始/结束时间；
- 实验目录内结果文件哈希。

它不会自动提交 Git，也不会自动修改 `PROJECT_STATE.md`。结果审查后由主流程更新。
