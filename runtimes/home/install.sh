#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
dest=${AI_BIN_DIR:-"$HOME/.local/bin"}
mkdir -p -- "$dest"
for command in status models muse qwen stop logs bench; do
  path="$dest/ai-$command"
  if [[ -e "$path" || -L "$path" ]]; then
    [[ $(readlink -- "$path") == "$root/ai.py" ]] || {
      printf 'Existing command: %s\n' "$path" >&2
      exit 1
    }
  fi
done
for command in status models muse qwen stop logs bench; do
  path="$dest/ai-$command"
  [[ -L "$path" ]] || ln -s -- "$root/ai.py" "$path"
done
