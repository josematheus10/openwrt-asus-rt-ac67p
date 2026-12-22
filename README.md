# OpenWrt for ASUS RT-AC67P

Source patches, build tools and a per-device installation workflow for the MediaTek MT7629-based ASUS RT-AC67P / RT-ACRH18.

## Start here

Follow **[INSTALL.md](docs/INSTALL.md)** to back up your router, obtain the supported vendor firmware, build OpenWrt, prepare an image with your own settings and install it through Rescue Mode.

The workflow generates a device-specific `.trx` on your Linux build computer. It uses **your router's Factory calibration**, a new SSH host key, your SSH public key and a Wi-Fi passphrase you choose. Do not share that generated image or use somebody else's image on your router.

## What is included

- Complete tracked mt76 changes, including the MT7629 loader and dual-radio integration.
- OpenWrt board, pinctrl, memory-reservation and image-build changes, against pinned upstream revisions.
- A read-only MTD backup tool, verified local firmware extraction, per-device provisioning and kernel-module checks.
- Kernel/initramfs rebuild, ASUS image packaging, image validation and corruption tests.
- A guarded TFTP installer with a dry-run mode, physical-model confirmation and explicit acknowledgement of both kernel-partition writes.
- Post-install SSH checks using the host key generated for your device.

## Wi-Fi configuration

The tested setup uses WPA2-Personal/CCMP, 2.4 GHz on channel 6 with HT, and 5 GHz on channel 36 with VHT80. Select your actual regulatory country during provisioning; not every channel or mode is permitted everywhere.

Transmit power is fixed at 10 dBm on both radios, the level used during testing; coverage may be lower than with the vendor firmware.

**2.4 GHz CCK/802.11b is disabled** to avoid the observed transmit stall. OFDM/HT remains available. This is a mitigation, not a root-cause CCK fix.

## Validation

The original device image passed WPA2/DHCP/traffic tests on both bands, reboot and physical power-cycle tests. A subsequent Windows-client run completed 100 download/upload rounds of 1 MiB per band (400 MiB aggregate) without reported transfer/hash failures.

The tooling introduced here has separate validation requirements. See **[VALIDATION.md](docs/VALIDATION.md)** for exactly what has and has not been tested. Passing source checks or image checks does not prove that a newly generated image boots.

GitHub Actions provides **Source checks** for the tooling tests and pinned patches, and a manually triggered **Clean base build** workflow for the complete kernel/hostapd/module build. The latter does not contain credentials, obtain private firmware or flash a device.

## Important operating details

- **Rescue Mode writes Kernel and Kernel2.** Keep power connected throughout transfer and programming. The second kernel partition is not an untouched fallback.
- Factory, Factory2 and bootloader partitions must never be replaced by data from another device.
- This recipe boots an embedded initramfs, with NAND disabled. Built-in settings survive reboot because they are in the image; runtime configuration changes are not saved to an overlay. Rebuild your per-device image to change built-in settings.
- Do not use `sysupgrade`, reload the radio driver on a live interface or use netconsole during driver probes.
- No proprietary ASUS Linux driver module is loaded by this workflow. The modified Linux driver is mt76; the Wi-Fi microcontroller still requires vendor firmware extracted locally under the vendor terms.

This is an independent project, not an ASUS, MediaTek or OpenWrt release. See [NOTICE.md](NOTICE.md) for licensing and provenance.
