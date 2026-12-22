#!/bin/bash
# Enforce the memory contract during OpenWrt image generation.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
TOOL="$HERE/check_memory.py"
test -f "$TOOL" || TOOL="$HERE/../tools/check_memory.py"
python3 "$TOOL" "$@"
