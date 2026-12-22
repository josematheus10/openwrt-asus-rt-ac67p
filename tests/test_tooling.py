import argparse
import hashlib
import json
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
import shutil
import subprocess
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import cpio_newc as cpio
import router_tool as tool
from verify_image import fdt_nodes, negative_tests, validate
from check_memory import check as check_memory
from build_paths import discover


def fdt(tree):
    strings, body = bytearray(), bytearray()
    def number(n):
        return struct.pack('>I', n)
    def align(blob):
        return blob+bytes(-len(blob) % 4)
    def node(name, props, children):
        body.extend(number(1)+align(name.encode()+b'\0'))
        for key, value in props.items():
            offset = len(strings)
            strings.extend(key.encode()+b'\0')
            body.extend(number(3)+number(len(value))+number(offset)+align(value))
        for child in children:
            node(*child)
        body.extend(number(2))
    node(*tree)
    body.extend(number(9))
    total = 56+len(body)+len(strings)
    header = struct.pack('>10I', 0xd00dfeed, total, 56, 56+len(body), 40, 17, 16, 0, len(strings), len(body))
    return header+bytes(16)+body+strings


def sample_image():
    dt = fdt(('', {'compatible': b'asus,rt-acrh18\0'}, [
        ('reserved-memory', {}, [('wmac-emi@44000000', {'reg': struct.pack('>II', 0x44000000, 0x200000), 'no-map': b''}, [])]),
        ('snfi', {'compatible': b'mediatek,mt7629-snand\0', 'status': b'disabled\0'}, [])]))
    kernel = bytes(range(128))
    def image(name, payload, kind):
        return name, {'data': payload, 'type': kind+b'\0'}, [
            ('hash-1', {'algo': b'crc32\0', 'value': struct.pack('>I', zlib.crc32(payload))}, []),
            ('hash-2', {'algo': b'sha256\0', 'value': hashlib.sha256(payload).digest()}, [])]
    fit = fdt(('', {}, [('images', {}, [image('kernel-1', kernel, b'kernel'), image('fdt-1', dt, b'flat_dt')]),
                      ('configurations', {'default': b'config-1\0'}, [('config-1', {'kernel': b'kernel-1\0', 'fdt': b'fdt-1\0'}, [])])]))
    footer = bytearray(256)
    footer[:4] = b'hsqs'
    struct.pack_into('<HH', footer, 28, 4, 0)
    struct.pack_into('<Q', footer, 40, 96)
    payload = fit+bytes(-len(fit) % 4)+footer
    header = bytearray(struct.pack('>7I4B32s', 0x27051956, 0, 0, len(payload), 0x40008000,
                                  0x40008000, zlib.crc32(payload), 5, 2, 2, 3, bytes(32)))
    header[32:36] = bytes([3, 0, 0, 4])
    header[36:45] = b'RT-ACRH18'
    offset = 64+len(fit)+(-len(fit) % 4)
    header[60] = 0xa9
    header[61:64] = offset.to_bytes(3, 'big')
    data = header+payload
    fs, k = data[offset+(len(data)-offset)//2], data[offset//2]
    header[53] = ((k+~fs) if fs else (k % 3)-3) & 255
    header[4:8] = struct.pack('>I', zlib.crc32(header))
    return bytes(header)+payload


class ArchiveTests(unittest.TestCase):
    def test_roundtrip(self):
        entries = {}
        cpio.put(entries, 'etc/value', b'hello')
        cpio.put(entries, 'init', b'/sbin/init', stat.S_IFLNK | 0o777)
        self.assertEqual(cpio.read(cpio.write(entries)), entries)

    def test_unsafe_paths(self):
        for name in ('/etc/shadow', '../bad', 'etc/../bad', 'a\\b', ''):
            with self.subTest(name=name), self.assertRaises(ValueError):
                cpio.put({}, name, b'x')

    def test_truncation(self):
        entries = {}
        cpio.put(entries, 'x', b'hello')
        with self.assertRaises(ValueError):
            cpio.read(cpio.write(entries)[:113])

    def test_duplicate(self):
        fields = [1, stat.S_IFREG | 0o600, 0, 0, 1, 0, 0, 0, 0, 0, 0, 2, 0]
        with self.assertRaises(ValueError):
            cpio.read(cpio.encode('x', fields, b'')*2+cpio.encode('TRAILER!!!', [0]*13, b''))


class ImageTests(unittest.TestCase):
    def test_valid_structure(self):
        report = validate(sample_image())
        self.assertTrue(report['offline_validation'])
        self.assertFalse(report['hardware_validated'])

    def test_six_corruptions_rejected(self):
        negative_tests(sample_image())

    def test_invalid_fdt(self):
        for blob in (b'', b'\0'*40):
            with self.assertRaises(ValueError):
                fdt_nodes(blob)

    def test_random_input(self):
        with self.assertRaises(ValueError):
            validate(b'not firmware'*100)


class DeviceTests(unittest.TestCase):
    def make_backup(self, directory):
        data = b'\x29\x76\0\0\x02\x10\x20\x30\x40\x50'+bytes(1014)
        (directory/'Factory.bin').write_bytes(data)
        meta = {'model': tool.MODEL, 'read_only_backup': True, 'backup_complete': True,
                'partitions': [{'label': 'Factory', 'file': 'Factory.bin', 'size': len(data), 'sha256': tool.digest(data)}]}
        (directory/'backup.json').write_text(json.dumps(meta))
        return data, meta

    def test_calibration_is_from_matching_backup(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            data, _ = self.make_backup(path)
            self.assertEqual(tool.calibration_from_backup(path, 0), data)
            with self.assertRaises(ValueError):
                tool.calibration_from_backup(path, 1)

    def test_modified_factory_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            self.make_backup(path)
            (path/'Factory.bin').write_bytes(bytes(1024))
            with self.assertRaises(ValueError):
                tool.calibration_from_backup(path, 0)

    def test_partial_backup_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            _, meta = self.make_backup(path)
            meta['backup_complete'] = False
            (path/'backup.json').write_text(json.dumps(meta))
            with self.assertRaises(ValueError):
                tool.calibration_from_backup(path, 0)

    def test_hostapd_no_plaintext_password(self):
        result = tool.ap_config('My-Router', 'a'*64, 'CA', 2)
        self.assertIn(b'supported_rates=60 120 240', result)
        self.assertIn(b'wpa_psk=', result)
        self.assertNotIn(b'wpa_passphrase=', result)

    def test_hostapd_rejects_injection(self):
        for ssid in ('unsafe\nwpa=0', '', 'x'*33):
            with self.subTest(ssid=ssid), self.assertRaises(ValueError):
                tool.ap_config(ssid, 'a'*64, 'CA', 2)

    def test_firmware_rejects_wrong_image_before_extraction(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path/'vendor').write_bytes(b'wrong')
            args = argparse.Namespace(vendor_image=path/'vendor', out=path/'out', accept_vendor_terms=True)
            with self.assertRaises(ValueError):
                tool.extract_firmware(args)
            self.assertFalse(args.out.exists())

    def test_no_install_without_confirmation(self):
        args = argparse.Namespace(confirm_model='wrong', confirm_write_both=False)
        with self.assertRaises(ValueError):
            tool.install(args)

    def test_non_arm_modules_rejected(self):
        with self.assertRaises(ValueError):
            tool.module_version(b'not an ARM module')

    @unittest.skipUnless(all(shutil.which(n) for n in ('dropbearkey', 'ssh-keygen', 'openssl')), 'Native provisioning requires dropbearkey, ssh-keygen and openssl')
    def test_native_per_device_provisioning(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            backup = root/'backup'
            backup.mkdir()
            eeprom, _ = self.make_backup(backup)
            entries = {}
            for name, data in [('init', b'init'), ('etc/rc.common', b'rc'),
                               ('etc/config/firewall', b'config defaults\n'),
                               ('lib/modules/hwmon.ko', b'fixture'),
                               ('etc/dropbear/old_host_key', b'old-private-material'),
                               ('etc/modules.d/old-wifi', b'mt76\n')]:
                cpio.put(entries, name, data)
            archive = root/'base.cpio'
            archive.write_bytes(cpio.write(entries))
            key = root/'admin'
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)], check=True)
            elf = bytearray(52)
            elf[:6] = b'\x7fELF\x01\x01'
            struct.pack_into('<H', elf, 18, 40)
            modules = root/'modules'
            modules.mkdir()
            for name in tool.MODULES:
                (modules/(name+'.ko')).write_bytes(bytes(elf)+b'vermagic=6.18.60 SMP mod_unload ARMv7\0')
            hostapd = root/'wpad'
            hostapd.write_bytes(bytes(elf)+b'ieee80211ac')
            args = argparse.Namespace(work=None, base_cpio=archive, backup=backup, factory_offset=0,
                modules=modules, hostapd=hostapd, firmware=root/'firmware', authorized_key=key.with_suffix('.pub'),
                ssid24='UnitTest2G', ssid5='UnitTest5G', country='US', out=root/'device')
            fake_fw = {name:b'unit-test firmware' for name in tool.FW['artifacts']}
            fake_fw.update(FWDOC=b'a'*64, SHA256SUMS=b'fixture')
            with patch.object(tool.getpass, 'getpass', return_value='unit-test-passphrase'), patch.object(tool, 'checked_firmware', return_value=fake_fw):
                tool.provision(args)
            out = cpio.read((args.out/'rootfs.cpio').read_bytes())
            self.assertNotIn('etc/dropbear/old_host_key', out)
            self.assertNotIn('etc/modules.d/old-wifi', out)
            self.assertEqual(out['lib/firmware/mediatek/mt7629_factory.bin'][1], eeprom)
            self.assertIn(b'$6$', out['etc/shadow'][1])
            self.assertIn(b"PasswordAuth 'off'", out['etc/config/dropbear'][1])
            self.assertIn('etc/dropbear/dropbear_ed25519_host_key', out)
            self.assertIn(b'192.168.1.1 ssh-ed25519 ', (args.out/'known_hosts').read_bytes())
            self.assertNotIn(b'unit-test-passphrase', (args.out/'rootfs.cpio').read_bytes())


class MemoryTests(unittest.TestCase):
    def dt(self, base=0x44000000, extra=False):
        reserve = [('wmac-emi@44000000', {'reg': struct.pack('>II', base, 0x200000), 'no-map': b'', 'phandle': struct.pack('>I', 7)}, [])]
        if extra:
            reserve.append(('overlap', {'reg': struct.pack('>II', 0x44000000, 0x1000)}, []))
        return fdt(('', {'#address-cells': struct.pack('>I', 1), '#size-cells': struct.pack('>I', 1)}, [
            ('memory@40000000', {'device_type': b'memory\0', 'reg': struct.pack('>II', 0x40000000, 0x8000000)}, []),
            ('reserved-memory', {'#address-cells': struct.pack('>I', 1), '#size-cells': struct.pack('>I', 1)}, reserve),
            ('wmac', {'compatible': b'mediatek,mt7629-wmac\0', 'memory-region': struct.pack('>I', 7)}, [])]))

    def test_valid_memory_contract(self):
        result = check_memory('c0008000 T _text\nc1100000 B _end\n', self.dt(), 0x40008000, 0x200000)
        self.assertEqual(result, (0x41100000, 0x44000000, 0x200000))

    def test_kernel_overlap_rejected(self):
        with self.assertRaises(ValueError):
            check_memory('c0008000 T _text\nc5000000 B _end\n', self.dt(), 0x40008000, 0x200000)

    def test_other_reserved_range_overlap_rejected(self):
        with self.assertRaises(ValueError):
            check_memory('c0008000 T _text\nc1100000 B _end\n', self.dt(extra=True), 0x40008000, 0x200000)

    def test_small_margin_rejected(self):
        with self.assertRaises(ValueError):
            check_memory('c0008000 T _text\nc1100000 B _end\n', self.dt(), 0x40008000, 0x1000)


class BuildPathTests(unittest.TestCase):
    def test_target_staging_and_cross_prefix(self):
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            for name in (
                'build_dir/target-arm/linux-mediatek_mt7629/linux-6.18.60/vmlinux',
                'staging_dir/target-arm/usr/include/mac80211-backport/backport/backport.h',
                'staging_dir/toolchain-arm/bin/arm-openwrt-linux-muslgnueabi-gcc',
                'build_dir/target-arm/hostapd-wpad-basic-mbedtls/hostapd-1/wpad',
                'build_dir/target-arm/linux-mediatek_mt7629/mac80211-regular/backports-7.2/compat/compat.ko',
            ):
                p = work/'openwrt'/name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b'fixture')
            result = discover(work)
            self.assertEqual(result['staging'], work/'openwrt/staging_dir/target-arm')
            self.assertTrue(result['cross'].endswith('arm-openwrt-linux-muslgnueabi-'))


if __name__ == '__main__':
    unittest.main()
