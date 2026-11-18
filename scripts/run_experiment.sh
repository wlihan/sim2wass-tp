#!/usr/bin/env bash
set -euo pipefail

ROOT=/home/lyh/sim2wass
PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

exec "$PY" -m viat.experiment_registry "$@"
