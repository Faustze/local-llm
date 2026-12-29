#!/usr/bin/env bash
set -euo pipefail

base=${MUSE_HOME:-"$HOME/AI/muse-maxxing"}
release=2026-12-29.2
bin=${NINFER_DIR:-"$base/ninfer/$release/ninfer-linux-x64-cuda13.4-sm75-80-86-89-120a-396047552d46"}
extra=()
case "${1:-xs}" in
  xs) quant=IQ2_XS; context=65536; spec=none ;;
  xs-dflash2) quant=IQ2_XS; context=65536; spec=dflash2 ;;
  s) quant=IQ2_S; context=65536; spec=none ;;
  s-int8) quant=IQ2_S; context=65536; spec=none; extra=(--kv-dtype int8) ;;
  s-dflash2) quant=IQ2_S; context=32768; spec=dflash2 ;;
  *) printf 'Usage: %s [xs|xs-dflash2|s|s-int8|s-dflash2]\n' "$0" >&2; exit 2 ;;
esac
model="$base/models/Muse-Glimmer-1.5-30B-GSQ-RCO-$quant-ninferall-v4.ninfer"
test -r "$model"
cd "$bin"
printf "Muse ninfer server PID %s\n" "$$" >&2
exec ./ninfer-serve "$model" --host 127.0.0.1 --port 18087 \
  --model-id muse-glimmer-1.5 --max-context "$context" --max-concurrency 1 \
  --embedding-residency host --spec "$spec" --default-reasoning-effort high "${extra[@]}"
