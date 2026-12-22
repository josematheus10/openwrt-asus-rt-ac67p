"""Discover the pinned OpenWrt target paths; reject ambiguous build trees."""
from pathlib import Path


def one(values, label):
    values = sorted(set(p.absolute() for p in values if p.is_file()))
    if len(values) != 1:
        raise ValueError(f'Expected one {label}; found {len(values)}. Use a clean build workspace.')
    return values[0]


def discover(work):
    work = Path(work).resolve()
    ow = work/'openwrt'
    target = one(ow.glob('build_dir/target-*/linux-mediatek_mt7629/linux-6.18.60/vmlinux'), 'kernel').parent.parent
    kernel = target/'linux-6.18.60'
    staging = one(ow.glob('staging_dir/target-*/usr/include/mac80211-backport/backport/backport.h'), 'backport headers').parents[4]
    gcc = one(ow.glob('staging_dir/toolchain-*/bin/arm-openwrt-linux-muslgnueabi-gcc'), 'cross compiler')
    hostapd = one(ow.glob('build_dir/target-*/hostapd-wpad-basic-mbedtls/hostapd-*/wpad'), 'VHT wpad binary')
    backports = one(target.glob('mac80211-regular/backports-*/compat/compat.ko'), 'backports build').parents[1]
    return dict(work=work, openwrt=ow, target=target, kernel=kernel, staging=staging, backports=backports,
                symvers=target/'symvers/mac80211.symvers',
                cross=str(gcc)[:-3], toolchain=gcc.parent.parent,
                hostapd=hostapd, host=ow/'staging_dir/host/bin',
                modules=work/'module-build/modules', base_cpio=kernel/'usr/initramfs_data.cpio')
