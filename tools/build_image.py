#!/usr/bin/env python3
"""Rebuild and package a per-device initramfs; never contact a router."""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import sys

from build_paths import discover
from cpio_newc import read
from verify_image import fdt_nodes, negative_tests, validate

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(args):
    os.umask(0o077)
    paths = discover(args.work)
    device = args.device.resolve()
    meta = json.loads((device/'device.json').read_text())
    require(meta.get('model') == 'RT-AC67P' and meta.get('private_device_image') is True, 'Invalid device profile')
    require(sha(device/'rootfs.cpio') == meta['rootfs_sha256'], 'Provisioned initramfs changed')
    entries = read((device/'rootfs.cpio').read_bytes())
    require(hashlib.sha256(entries['lib/firmware/mediatek/mt7629_factory.bin'][1]).hexdigest() == meta['calibration_sha256'], 'Calibration changed')
    require(not args.out.exists(), 'Output exists; refusing to overwrite it')
    args.out.mkdir(mode=0o700, parents=True)
    out = args.out.resolve()
    kernel = out/'kernel'
    before = {n:sha(paths['kernel']/n) for n in ('.config', 'vmlinux')}
    shutil.copytree(paths['kernel'], kernel, symlinks=True)
    env = dict(os.environ, STAGING_DIR=str(paths['toolchain']),
               SOURCE_DATE_EPOCH='1797289200',
               PATH=str(paths['host'])+':'+str(paths['openwrt']/'staging_dir/hostpkg/bin')+':'+os.environ['PATH'])
    def run(argv):
        with (out/'build.log').open('ab') as log:
            proc = subprocess.run([str(v) for v in argv], env=env, stdout=log, stderr=subprocess.STDOUT)
        require(proc.returncode == 0, 'Build command failed; see private build.log: '+str(argv[0]))
    run(['make', '-C', kernel, '-j'+str(args.jobs), 'ARCH=arm', 'CROSS_COMPILE='+paths['cross'],
         'CONFIG_INITRAMFS_SOURCE='+str(device/'rootfs.cpio'), 'LOCALVERSION=', 'Image'])
    require(all(sha(paths['kernel']/n) == value for n, value in before.items()), 'Base kernel tree changed')
    embedded = (kernel/'usr/initramfs_inc_data').read_bytes()
    require(lzma.decompress(embedded) == (device/'rootfs.cpio').read_bytes(), 'Embedded initramfs differs from provisioned input')
    for n in ('vmlinux.symvers',):
        if (paths['kernel']/n).is_file():
            require((kernel/n).read_bytes() == (paths['kernel']/n).read_bytes(), 'Kernel symbol CRCs changed')
    raw_kernel = kernel/'arch/arm/boot/Image'
    run([paths['host']/'lzma', 'e', raw_kernel, '-lc1', '-lp2', '-pb2', out/'kernel.lzma'])
    shutil.copyfile(paths['target']/'image-mt7629-asus-rt-acrh18.dtb', out/'board.dtb')
    dt = fdt_nodes((out/'board.dtb').read_bytes())
    require('/reserved-memory/wmac-emi@44000000' in dt, 'Build sources must reserve EMI at 0x44000000')
    its = '''/dts-v1/;
/ {
 description = "OpenWrt ASUS RT-AC67P";
 #address-cells = <1>;
 images {
  kernel-1 { data = /incbin/("kernel.lzma"); type = "kernel"; arch = "arm";
   os = "linux"; compression = "lzma"; load = <0x40008000>; entry = <0x40008000>;
   hash-1 { algo = "crc32"; }; hash-2 { algo = "sha256"; };
  };
  fdt-1 { data = /incbin/("board.dtb"); type = "flat_dt"; arch = "arm";
   compression = "none"; hash-1 { algo = "crc32"; }; hash-2 { algo = "sha256"; };
  };
 };
 configurations { default = "config-1"; config-1 { kernel = "kernel-1"; fdt = "fdt-1"; }; };
};
'''
    (out/'firmware.its').write_text(its)
    # mkimage resolves /incbin relative to the ITS file through dtc.
    run([paths['host']/'mkimage', '-f', out/'firmware.its', out/'firmware.fit'])
    run(['bash', paths['openwrt']/'scripts/cleanroom-emi/check-image.sh',
         '--system-map', kernel/'System.map', '--dtb', out/'board.dtb', '--fit', out/'firmware.fit'])
    run([paths['host']/'mkimage', '-A', 'arm', '-O', 'linux', '-T', 'kernel', '-C', 'lzma',
         '-a', '0x40008000', '-e', '0x40008000', '-n', 'RT-ACRH18', '-d', out/'firmware.fit', out/'container.uimg'])
    footer = (paths['target']/'root.squashfs').read_bytes()
    with (out/'container.uimg').open('ab') as fh:
        fh.write(footer)
    image = out/'openwrt-rt-ac67p-device.trx'
    run([paths['host']/'asusuimage', '-i', out/'container.uimg', '-o', image, '-v', '2',
         '-n', 'RT-ACRH18', '-K', '3.0', '-F', '0.4', '-b', '382', '-e', '41223'])
    run([paths['host']/'asusuimage', '-x', '-i', image])
    data = image.read_bytes()
    report = validate(data)
    negative_tests(data)
    report.update(calibration_sha256=meta['calibration_sha256'],
                  corruption_tests_rejected=6, private_device_image=True)
    (out/'image.json').write_text(json.dumps(report, indent=2)+'\n')
    (out/'SHA256SUMS').write_text(report['image_sha256']+'  '+image.name+'\n')
    print('Per-device image packaged and offline checks passed. No router was contacted.')
    print('Keep the entire output directory private. Hardware validation is still required.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--device', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--jobs', type=int, default=4)
    args = p.parse_args()
    try:
        require(args.jobs > 0, 'Job count must be positive')
        build(args)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        p.exit(1, 'ERROR: '+str(exc)+'\n')
