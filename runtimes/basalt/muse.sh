#!/usr/bin/env bash
set -euo pipefail

base=${MUSE_HOME:-"$HOME/AI/muse-maxxing"}
runtime=${BASALT_DIR:-"$base/basalt/basalt-v0.11.0-linux-x64"}
model="$base/models/Muse-Glimmer-1.5-30B-STQ-2.00bpw-Attn2.50.basalt"
test -r "$model"
cd "$runtime"
printf "Muse basalt server PID %s\n" "$$" >&2
exec .venv/bin/python -m serve.server --engine-bin "$PWD/bin/basalt" \
  --model "$model" --gpu 0 --kv int8 --max-context 65536 --max-running 1 \
  --spec 0 --vram-reserve-mib 512 --reasoning-effort medium \
  --reasoning-wrap-up model --thinking-loop-tokens 32 --thinking-max-codeblocks 0 \
  --answer-room auto --grammar --host 127.0.0.1 --port 18086
