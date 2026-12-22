#!/bin/bash
# Fetch public sources into a NEW workspace; never touch a router.
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "$0")/.." && pwd)
OUT=${1:?Usage: apply-sources.sh NEW_DIRECTORY}
test ! -e "$OUT" || { echo 'Destination already exists; refusing to overwrite.' >&2; exit 1; }
mkdir -p "$OUT"
git clone https://github.com/openwrt/openwrt.git "$OUT/openwrt"
git -C "$OUT/openwrt" checkout --detach 9ac6d39abdbf174d6a73dc4fac5e3dafb14245d4
git -C "$OUT/openwrt" apply --check "$ROOT/patches/openwrt-platform.patch"
git -C "$OUT/openwrt" apply --index "$ROOT/patches/openwrt-platform.patch"
git clone https://github.com/openwrt/mt76.git "$OUT/mt76"
git -C "$OUT/mt76" checkout --detach 0936617dc529ff9da0385221d3fa6de732231177
git -C "$OUT/mt76" apply --check "$ROOT/patches/mt76.patch"
git -C "$OUT/mt76" apply --index "$ROOT/patches/mt76.patch"
cp "$ROOT/config/openwrt.config" "$OUT/openwrt/.config"
echo 'Sources prepared. NOT a complete firmware build; see docs/RELEASE-BLOCKERS.md.'
