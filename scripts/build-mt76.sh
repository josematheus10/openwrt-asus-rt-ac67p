#!/bin/bash
# Build modules against a PREPARED kernel/backport tree, never install them.
# SPDX-License-Identifier: BSD-3-Clause-Clear
set -euo pipefail
: "${MT76_DIR:?Patched mt76 source directory}"
: "${KERNEL_DIR:?Prepared matching kernel build directory}"
: "${TARGET_STAGING:?OpenWrt target staging directory}"
: "${MAC80211_SYMVERS:?Matching mac80211.symvers file}"
: "${CROSS_COMPILE:?Toolchain prefix including final dash}"
: "${OUT:?NEW output directory}"
test ! -e "$OUT"
test -f "$KERNEL_DIR/Makefile"
test -f "$MAC80211_SYMVERS"
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
mkdir "$OUT/mt76"
# Tracked files only; omit .git, build outputs and untracked private material.
git -C "$MT76_DIR" ls-files -z | tar -C "$MT76_DIR" --null -T - -cf - | tar -C "$OUT/mt76" -xf -
GINC=$("${CROSS_COMPILE}gcc" -print-file-name=include)
NSI="-nostdinc -isystem $GINC -I$OUT/mt76 -I$TARGET_STAGING/usr/include/mac80211-backport/uapi -I$TARGET_STAGING/usr/include/mac80211-backport -I$TARGET_STAGING/usr/include/mac80211/uapi -I$TARGET_STAGING/usr/include/mac80211 -include backport/autoconf.h -include backport/backport.h -DCONFIG_MAC80211_MESH -DCONFIG_MT7622_WMAC -DCONFIG_MT7629_MT76"
make -C "$KERNEL_DIR" M="$OUT/mt76" ARCH=arm CROSS_COMPILE="$CROSS_COMPILE" \
  KBUILD_EXTRA_SYMBOLS="$MAC80211_SYMVERS" NOSTDINC_FLAGS="$NSI" \
  CONFIG_MT76_CORE=m CONFIG_MT76_CONNAC_LIB=m CONFIG_MT7615_COMMON=m \
  CONFIG_MT7615E=m CONFIG_MT7622_WMAC=y CONFIG_MT7629_WMAC=m modules \
  > "$OUT/build.log" 2>&1 || { tail -60 "$OUT/build.log"; exit 1; }
mkdir "$OUT/modules"
find "$OUT/mt76" -name '*.ko' -exec cp {} "$OUT/modules/" \;
# The provisioner also needs the matching backports core modules.
if [ -n "${BACKPORTS_DIR:-}" ]; then
  cp "$BACKPORTS_DIR/compat/compat.ko" "$BACKPORTS_DIR/net/wireless/cfg80211.ko" \
     "$BACKPORTS_DIR/net/mac80211/mac80211.ko" "$OUT/modules/"
fi
for m in compat cfg80211 mac80211 mt76 mt76-connac-lib mt7615-common mt7615e mt7629-wmac; do
  test -f "$OUT/modules/$m.ko" || { echo "Missing module: $m.ko" >&2; exit 1; }
done
(cd "$OUT/modules" && sha256sum *.ko > SHA256SUMS)
echo "Modules built in $OUT/modules. Not installed; not a flashable image."
