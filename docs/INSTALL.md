# Build and install on your own router

## 1. Requirements and limits

- Verify the physical label: **ASUS RT-AC67P**. RT-ACRH18 is the matching board identity used by the image; do not assume other ASUS models are compatible.
- Use a dedicated Ethernet connection for installation, not Wi-Fi. Do not interrupt power while programming.
- Have a Linux x86-64 build computer with sufficient disk space and RAM for a full OpenWrt build. Windows users can build in a Linux VM or WSL2; perform the actual Ethernet/TFTP transfer from an environment with direct network access to the router.
- Keep a full, verified backup and the original supported ASUS firmware on separate storage.
- Read [VALIDATION.md](VALIDATION.md) before flashing. This new end-to-end workflow still needs a complete clean build and hardware validation.

On Debian/Ubuntu, install the normal OpenWrt build prerequisites plus the tools used here:

```sh
sudo apt-get update
sudo apt-get install build-essential clang flex bison g++ gawk gcc-multilib \
  gettext git libncurses-dev libssl-dev python3 python3-setuptools \
  rsync unzip zlib1g-dev file wget curl subversion swig time xsltproc \
  squashfs-tools openssl openssh-client dropbear-bin bc xz-utils \
  device-tree-compiler
```

OpenWrt may report additional host dependencies for your distribution. Build as a regular user, never as root. Use workspace paths without spaces.

```sh
git clone https://github.com/josematheus10/openwrt-asus-rt-ac67p.git
cd openwrt-asus-rt-ac67p
python3 -m unittest discover -s tests -v
mkdir -m 700 private
```

Everything under `private/` stays on your computer and is ignored by Git.

## 2. Back up the router before changing firmware

Enable authenticated LAN-only SSH in your existing firmware if supported. Verify the SSH host key yourself. The backup tool deliberately keeps normal host-key checking enabled and never writes flash.

Use the SSH username and management address of **your existing router**, not an address copied from another installation:

```sh
python3 tools/router_tool.py backup \
  --router YOUR_SSH_USER@YOUR_ROUTER_ADDRESS \
  --identity /path/to/your/existing_ssh_private_key \
  --confirm-model RT-AC67P \
  --out private/backup
```

The tool reads `/proc/mtd` and every listed partition into local files, verifies each reported size and writes SHA256 records. A failed or incomplete backup cannot be used by the provisioner. Copy the complete directory to offline storage. If your current firmware cannot provide authenticated partition reads, obtain a verified read-only backup by another method before proceeding; this tooling does not bypass access controls.

## 3. Supply the supported ASUS firmware

Download **RT-AC67P 3.0.0.4.382_41683** from ASUS and extract the `.trx` from the downloaded ZIP. Consult the vendor terms before local extraction. The supported `.trx` checksum is pinned in `firmware/manifest.json`; a different revision is rejected rather than processed at guessed offsets.

```sh
python3 tools/router_tool.py firmware \
  --vendor-image /path/to/RT-AC67P_3.0.0.4_382_41683-gac7107a.trx \
  --accept-vendor-terms \
  --out private/firmware
```

This extracts only the two relevant modules from the vendor SquashFS into temporary storage, copies the six firmware arrays at version-specific offsets and verifies every resulting hash. It does not load the proprietary Linux modules and does not publish their contents. Do not upload the generated firmware directory.

## 4. Build the base and matching driver modules

```sh
bash scripts/apply-sources.sh work
bash scripts/build-base.sh work 4
```

`apply-sources.sh` refuses an existing destination, checks out the pinned OpenWrt and mt76 revisions and applies both patch sets. `build-base.sh` refuses a per-device `files/` overlay, builds the base kernel/packages, builds hostapd with VHT support and compiles all matching driver modules. Build logs are under `work/`. The complete build can take a long time.

Do not mix a downloaded kernel with modules from a different build. Do not flash an intermediate file from OpenWrt's `bin/` directory: continue through per-device provisioning and final packaging.

## 5. Create your per-device image settings

Use an existing SSH key pair or generate a new local one:

```sh
ssh-keygen -t ed25519 -f private/admin_ed25519
```

Keep `private/admin_ed25519` private; the **public** `.pub` file goes into the image. The provisioner also generates a separate, unique Dropbear SSH host key for this device. It remains stable across reboots of this generated image.

Choose the regulatory country where the router will operate (replace `US` below if appropriate). Enter a new Wi-Fi passphrase when prompted; it is not passed in the command line or stored in plaintext in a config file.

```sh
python3 tools/router_tool.py provision \
  --work work \
  --backup private/backup \
  --firmware private/firmware \
  --authorized-key private/admin_ed25519.pub \
  --ssid24 OpenWrt-2G --ssid5 OpenWrt-5G --country US \
  --out private/device
```

The default EEPROM offset is zero within Factory, with an MT7629 identifier/length/MAC check. `--factory-offset` exists for a verified layout, **not** for trial-and-error searching or using another router's data. Failure is a stop condition.

The provisioner removes inherited SSH credentials, installs your key, generates a fresh undisclosed root password hash, disables password SSH login and HTTP startup, disables competing Wi-Fi module autoloads and creates your AP settings. Administrative access is SSH-key-only over LAN. It retains the upstream firewall policy. There is no web-management setup in this recipe.

**The resulting initramfs is private:** it contains your derived Wi-Fi PSKs, SSH host private key and Factory calibration. The repository and tooling are shareable; this output is not a universal image.

## 6. Rebuild and package the final ASUS image

```sh
python3 tools/build_image.py \
  --work work --device private/device \
  --out private/image --jobs 4
python3 tools/verify_image.py private/image/openwrt-rt-ac67p-device.trx --self-test
```

The builder copies the base kernel build, embeds your initramfs, verifies symbol-CRC consistency where available, checks the embedded archive, packages the FIT/uImage/ASUS container and validates the NAND-disabled Device Tree and `0x44000000+0x200000` EMI reservation. The memory-contract checker also checks the kernel end/margin and geometry. Six deliberately corrupted variants must be rejected.

Outputs include the `.trx`, `SHA256SUMS` and `image.json`. These are offline checks, not proof of a successful boot. Do not publish the image directory.

## 7. Enter physical Rescue Mode and install

First complete all previous stages. Disconnect other routers that could answer at `192.168.1.1`. Connect your computer to an ASUS LAN port and manually set a spare static address such as `192.168.1.2/24` on that Ethernet interface, with no gateway. Do not change the default route of an unrelated management connection. Verify that your curl build supports TFTP (`curl --version`).

On the ASUS: power off, hold Reset, power on, and release Reset when the Power LED flashes slowly. This is **Rescue Mode**, not a normal OpenWrt boot.

Check the exact image/profile before sending anything (replace `YOUR_ETHERNET_INTERFACE` with the interface name or local address supported by curl):

```sh
python3 tools/router_tool.py install \
  --image private/image/openwrt-rt-ac67p-device.trx \
  --manifest private/image/image.json --device private/device \
  --interface YOUR_ETHERNET_INTERFACE --confirm-model RT-AC67P \
  --confirm-write-both --accept-unvalidated-image
```

Without `--execute` this is a dry run. It still validates the image and device profile and refuses a target with normal SSH running. It cannot independently prove that the physically connected unit is the intended one; check the cable and label yourself.

To send, repeat the command with `--execute`. An interactive prompt requires typing `WRITE BOTH KERNELS`. **This overwrites Kernel and Kernel2. Do not cut power or press buttons during programming.** Transfer completion is not flash completion; wait for the normal boot, up to 15 minutes. A timeout is a reason to investigate, not to retry writes automatically.

## 8. Verify the installation

Use the locally generated SSH host identity rather than accepting an unknown key:

```sh
python3 tools/router_tool.py postcheck \
  --device private/device --identity private/admin_ed25519
```

Connect a Wi-Fi client to each configured SSID. Confirm WPA2/CCMP association, DHCP, ping to `192.168.1.1`, and actual download/upload traffic. Verify transmit queues drain. Repeat after a normal reboot and after disconnecting power for approximately ten seconds, then powering on **without Reset**. Keep your per-device profile and backup for future checks.

The initramfs has no writable persistent overlay: edits made during runtime disappear on reboot. To change built-in settings, build a new per-device image. Regenerating the profile changes its SSH host key; use the new profile's `known_hosts` only after you have intentionally installed that image.

## Recovery

Keep the original vendor `.trx` available before installation. If normal boot fails, use the physical Rescue procedure and the manufacturer's recovery workflow. Do not write bootloader, NVRAM or Factory partitions using an unreviewed command. Backups contain secrets and must not be posted in issues. Recovery for every possible failure mode has not been validated by this tooling.
