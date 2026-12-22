# Licensing and provenance

The mt76 patch targets `openwrt/mt76` at the revision pinned in `sources.lock.json`. Preserve upstream copyright and SPDX notices. Its general upstream license is in `LICENSES/mt76-BSD.txt`; added port files use BSD-3-Clause-Clear, whose text is in `LICENSES/BSD-3-Clause-Clear.txt`. File-specific notices take precedence.

OpenWrt components retain their respective upstream terms. The GPL-2.0 text is included in `LICENSES/OpenWrt-GPL-2.0.txt`. New integration tools in this repository use BSD-3-Clause-Clear (the root `LICENSE` file covers only these tools); derived code retains the applicable original terms.

No vendor firmware, proprietary driver module, Factory dump, SSH credential or per-device image is distributed in this repository. The firmware extraction command requires a locally supplied, checksum-matched ASUS image and an operator acknowledgement of the vendor terms. That acknowledgement is not a grant of redistribution rights.

The source export includes the tracked driver changes and selected integration files, not the private development Git history or device logs. Public tooling generalizes device-specific settings and adds safety checks; those changes require their own build and hardware validation.
