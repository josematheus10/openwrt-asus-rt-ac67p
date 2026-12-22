#!/bin/sh
# Serialize AP setup: band 1 first, then band 0. No driver reload/reset.
set -eu
i=0
while [ "$i" -lt 40 ]; do
  if [ "$(cat /sys/class/net/wlan5/carrier 2>/dev/null || true)" = 1 ] &&
     iw dev wlan5 info | grep -q 'type AP'; then
    sleep 2
    logger -t mt7629-wifi '5 GHz carrier ready; starting 2.4 GHz AP sequentially'
    exec /opt/mt7629/bin/hostapd -P /var/run/mt7629-ap24.pid /etc/mt7629-wifi/ap24.conf
  fi
  sleep 1
  i=$((i+1))
done
logger -t mt7629-wifi '5 GHz did not become ready; 2.4 GHz startup blocked, no radio reload'
exit 1
