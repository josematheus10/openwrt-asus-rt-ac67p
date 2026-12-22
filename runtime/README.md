# Runtime integration

The per-device provisioner installs these files into its generated initramfs:

- `mt7629-wifi.init`: procd service owning both AP processes.
- `mt7629-wifi-prepare.sh`: verifies locally provisioned manifests and loads the matching modules only when the radio is not already loaded.
- `mt7629-hostapd24.sh`: waits for 5 GHz carrier/AP readiness before starting 2.4 GHz.

`router_tool.py provision` creates the hostapd configuration with your country, SSIDs and derived WPA2 PSKs. It enables the tested OFDM-only 2.4 GHz basic/supported rates and the 5 GHz VHT80 setup. There is no shared Wi-Fi password.

Calibration is copied from your verified Factory backup, not from a public default. Its local SHA256 manifest replaces the fixed device hash used during development. All eight modules are checked for matching vermagic; the hostapd binary must be ARM32 and contain VHT support.

Firmware is checked against `firmware/manifest.json`. The firmware directory has mode `0700`. `FWDOC` records an operator acknowledgement digest required by the loader: it is not itself a software license.

The generic wrapper checks carrier and AP type rather than a hard-coded development SSID. Validate its behavior on the resulting image; the previous device image's results do not automatically transfer to this integration.
