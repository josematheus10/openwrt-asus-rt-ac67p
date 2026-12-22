#!/bin/bash
# Build only in the source workspace created by apply-sources.sh.
# SPDX-License-Identifier: BSD-3-Clause-Clear
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(cd "${1:?Usage: build-base.sh WORKSPACE [JOBS]}" && pwd)
JOBS=${2:-4}
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]]
test -d "$WORK/openwrt/.git"
test -d "$WORK/mt76/.git"
test ! -e "$WORK/module-build"
test ! -e "$WORK/base-build.log"
# Do not build from a tree containing a per-device overlay.
test ! -e "$WORK/openwrt/files"
cp "$ROOT/config/openwrt.config" "$WORK/openwrt/.config"
make -C "$WORK/openwrt" defconfig > "$WORK/base-build.log" 2>&1
make -C "$WORK/openwrt" -j"$JOBS" V=s >> "$WORK/base-build.log" 2>&1 || {
  tail -60 "$WORK/base-build.log"; exit 1;
}
make -C "$WORK/openwrt" package/network/services/hostapd/compile \
  CONFIG_DRIVER_11AC_SUPPORT=y -j"$JOBS" V=s >> "$WORK/base-build.log" 2>&1 || {
  tail -60 "$WORK/base-build.log"; exit 1;
}
python3 "$ROOT/tools/build_modules.py" "$WORK"
echo 'Base kernel, hostapd and matching mt76 modules built. Next: per-device provisioning.'
