# Validation record and acceptance checklist

## Existing hardware evidence

The original private device image passed dual-band client traffic, software reboot and physical cold-boot tests. Its 2.4 GHz CCK mitigation is retained in the public provisioner. Subsequent sequential traffic tests completed 100 download/upload rounds per band without reported transfer/hash failures.

Those measurements are not a validation of a newly generated image. The prior ping ran between transfers, not simultaneously with them. The reconnection script's success count did not independently verify BSSID or a new DHCP lease in every cycle. Live queue sampling was collected only in the 5 GHz stage.

## Tooling checks

Automated tests cover newc archive handling, path/truncation/duplicate rejection, per-device calibration integrity, partial-backup rejection, hostapd input checks, wrong vendor-image rejection, ASUS/FIT/Device Tree validation and six image-corruption cases. CI also checks shell syntax and applies the source patches to pinned upstream revisions.

The public firmware extractor was exercised against the supported ASUS image: all six extracted artifacts matched the pinned hashes. The new container validator accepted the previously hardware-tested device image and rejected all six corruption variants. The English memory-contract checker also passed against that build's actual System.map, final Device Tree and FIT. These are offline interoperability checks; they did not change or reboot a router.

The **Clean base build** workflow completed on a fresh Ubuntu 24.04 runner: pinned sources, the patched kernel, the VHT hostapd and the mt76 modules all built. That run exposed one gap, now fixed: the module directory did not include the backports `compat`, `cfg80211` and `mac80211` modules required by the provisioner. The build script now collects them and fails if any of the eight modules is missing.

**Remaining acceptance work:** run per-device provisioning and final packaging from a clean build, verify the generated image's first access and port mapping on a router, then repeat WPA2/DHCP/download/upload, reboot and physical cold-boot tests. No new image from this tooling has yet been declared hardware-validated.

The installer requires explicit acceptance of an unvalidated generated image and defaults to a dry run. Do not remove that gate based only on CI success. Update this record with actual measurements when the new workflow is exercised.

## Required before calling a generated image validated

- Full verified backup of the intended unit, stored offline.
- No inherited development credentials; provisioned SSH host identity matches.
- Calibration matches that unit's Factory backup; no cross-device data.
- Firmware and matching kernel/module integrity checks pass.
- Image, selected FIT payloads, Device Tree, NAND-disabled status and EMI geometry pass offline checks and six corruption tests.
- Ethernet management and firewall behavior verified.
- Both radios: country-compliant channel setup, WPA2/CCMP, DHCP and real bidirectional traffic.
- Queues/credits recover after traffic; software reboot and physical power-cycle pass.
- Rescue recovery procedure verified for the unit being used.
