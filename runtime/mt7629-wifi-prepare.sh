#!/bin/sh
# Cold-boot loader only. Never unload/reset/reload a running radio.
set -eu
P=/opt/mt7629
has_module() { grep -q "^$1 " /proc/modules; }
if has_module mt7629_wmac; then
  test -d /sys/class/ieee80211/phy0
  test -d /sys/class/ieee80211/phy1
else
  cd "$P/modules"
  sha256sum -c SHA256SUMS
  # Manifest must be generated from THIS device calibration at provisioning.
  (cd /lib/firmware/mediatek && sha256sum -c mt7629-calibration.sha256)
  (cd "$P/fw" && sha256sum -c SHA256SUMS)
  has_module hwmon || insmod hwmon
  for m in compat cfg80211 mac80211 mt76 mt76-connac-lib mt7615-common mt7615e; do
    name=$(echo "$m" | tr '-' '_')
    if ! has_module "$name"; then
      if [ "$m" = mt7615-common ]; then
        insmod "$P/modules/$m.ko" c4_dbdc=1
      else
        insmod "$P/modules/$m.ko"
      fi
    fi
  done
  doc=$(cat "$P/fw/FWDOC")
  test "${#doc}" -eq 64
  insmod "$P/modules/mt7629-wmac.ko" keep_mcu=1 mt76_attach=1 enable_9b=1 \
    fw_auth=2026-11-18 "fw_auth_doc=$doc" "fw_dir=$P/fw"
  i=0
  while [ ! -d /sys/class/ieee80211/phy1 ] && [ "$i" -lt 20 ]; do
    sleep 1
    i=$((i+1))
  done
  test -d /sys/class/ieee80211/phy1
  sleep 3
fi
ip link show br-lan >/dev/null
iw dev wlan0 info >/dev/null 2>&1 || iw phy phy0 interface add wlan0 type managed
iw dev wlan5 info >/dev/null 2>&1 || iw phy phy1 interface add wlan5 type managed
iw phy phy0 set txpower fixed 1000
iw phy phy1 set txpower fixed 1000
ip link set wlan0 up
ip link set wlan5 up
logger -t mt7629-wifi 'Radio preparation complete; starting 2.4 GHz and 5 GHz APs'
