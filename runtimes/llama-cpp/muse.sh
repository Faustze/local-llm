#!/usr/bin/env bash
set -euo pipefail

base=${MUSE_HOME:-"$HOME/AI/muse-maxxing"}
runtime=${LLAMA_DIR:-"$HOME/AI/llama.cpp/b13523/llama-b13523"}
case "${1:-iq2-s}" in
  iq2-s)
    model="$base/models/Muse-Glimmer-1.5-30B-GSQ-RCO-IQ2_S.gguf"
    profile=(-ngl 99 -fit off -c 65536 -ctk q8_0 -ctv q8_0 -b 512 -ub 128)
    ;;
  q4-control)
    model=${MUSE_Q4_MODEL:?Set MUSE_Q4_MODEL to the UD-Q4_K_XL GGUF}
    profile=(--fit on --fit-target 1024 --reasoning-effort high -c 16384 -ctk q8_0 -ctv q8_0 -b 512 -ub 128)
    ;;
  *) printf 'Usage: %s [iq2-s|q4-control]\n' "$0" >&2; exit 2 ;;
esac
test -r "$model"
cuda_runtime=${LLAMA_CUDA_DIR:-"$runtime/../cudart-llama-b13523-bin-ubuntu-cuda-13.5-x64"}
export LD_LIBRARY_PATH="$cuda_runtime${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
cd "$runtime"
printf 'Muse llama.cpp server PID %s\n' "$$" >&2
exec ./llama-server --model "$model" --alias muse-glimmer-1.5 \
  --host 127.0.0.1 --port 18085 --spec-type none -np 1 -fa on -t 8 --jinja "${profile[@]}"
