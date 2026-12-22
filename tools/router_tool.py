#!/usr/bin/env python3
"""Per-device preparation and guarded Rescue installation for RT-AC67P."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time

from cpio_newc import put, read, write
from build_paths import discover

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'RT-AC67P'
FW = json.loads((ROOT/'firmware/manifest.json').read_text())
MODULES = ('compat', 'cfg80211', 'mac80211', 'mt76', 'mt76-connac-lib',
           'mt7615-common', 'mt7615e', 'mt7629-wmac')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save_json(path, obj):
    path.write_text(json.dumps(obj, indent=2)+'\n')
    path.chmod(0o600)


def new_private_dir(path):
    require(not path.exists(), 'Output already exists; refusing to overwrite it')
    path.mkdir(parents=True, mode=0o700)


def backup(args):
    require(re.fullmatch(r'[A-Za-z0-9_.@:-]+', args.router) is not None
            and not args.router.startswith('-'), 'Invalid SSH target')
    require(args.confirm_model == MODEL, 'Confirm the label on the physical router')
    ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
    if args.identity:
        ssh += ['-i', str(args.identity)]
    ssh += [args.router]
    # Strict host-key verification is intentionally not disabled.
    table = subprocess.check_output(ssh+['cat /proc/mtd'], timeout=20).decode()
    partitions = []
    for line in table.splitlines():
        m = re.fullmatch(r'mtd(\d+): ([0-9a-fA-F]+) ([0-9a-fA-F]+) "([A-Za-z0-9_.-]+)"', line)
        require(not line.startswith('mtd') or m is not None, 'Unrecognized partition inventory row; refusing a partial backup')
        if m:
            n, size, erase, label = m.groups()
            partitions.append((int(n), int(size, 16), label))
    require(any(label == 'Factory' for _, _, label in partitions), 'Factory partition not found')
    require(sum(size for _, size, _ in partitions) <= 1024**3, 'Partition inventory exceeds safety limit')
    new_private_dir(args.out)
    (args.out/'proc-mtd.txt').write_text(table)
    manifest = {'model': MODEL, 'read_only_backup': True, 'backup_complete': False, 'partitions': []}
    for n, size, label in partitions:
        require(0 < size <= 128*1024**2, 'Unexpected partition size')
        dest = args.out/f'mtd{n}-{label}.bin'
        with dest.open('xb') as fh:
            subprocess.run(ssh+[f'cat /dev/mtd{n}'], stdout=fh, check=True, timeout=600)
        dest.chmod(0o600)
        require(dest.stat().st_size == size, 'Backup size mismatch; do not install')
        manifest['partitions'].append({'label': label, 'file': dest.name,
                                       'size': size, 'sha256': digest(dest.read_bytes())})
        save_json(args.out/'backup.json', manifest)
    manifest['backup_complete'] = True
    save_json(args.out/'backup.json', manifest)
    print('Read-only partition backup complete. Keep this directory private and offline.')


def calibration_from_backup(directory, offset):
    require(offset >= 0, 'Calibration offset must not be negative')
    manifest = json.loads((directory/'backup.json').read_text())
    require(manifest.get('model') == MODEL and manifest.get('read_only_backup') is True,
            'Not a supported backup manifest')
    require(manifest.get('backup_complete') is True, 'Backup did not complete; do not install')
    matches = [p for p in manifest['partitions'] if p['label'] == 'Factory']
    require(len(matches) == 1, 'Expected one Factory partition')
    record = matches[0]
    require(Path(record['file']).name == record['file'], 'Unsafe backup filename')
    data = (directory/record['file']).read_bytes()
    require(len(data) == record['size'] and digest(data) == record['sha256'], 'Factory backup changed')
    eeprom = data[offset:offset+1024]
    require(len(eeprom) == 1024 and eeprom[:2] == b'\x29\x76',
            'Expected a 1 KiB MT7629 EEPROM at this offset; do not guess another unit calibration')
    mac = eeprom[4:10]
    require(not mac[0] & 1 and mac not in (bytes(6), b'\xff'*6), 'Invalid Factory MAC')
    return eeprom


def extract_firmware(args):
    require(args.accept_vendor_terms, 'Read the vendor terms and pass --accept-vendor-terms if permitted')
    source = args.vendor_image.read_bytes()
    require(digest(source) == FW['vendor_image_sha256'], 'Unsupported vendor image or checksum mismatch')
    candidates = []
    start = 0
    while True:
        pos = source.find(b'hsqs', start)
        if pos < 0:
            break
        if pos+96 <= len(source):
            size = struct.unpack_from('<Q', source, pos+40)[0]
            version = struct.unpack_from('<HH', source, pos+28)
            if version == (4, 0) and 96 <= size <= len(source)-pos:
                candidates.append(pos)
        start = pos+4
    require(len(candidates) == 1, 'Expected one bounded SquashFS filesystem')
    unsquashfs = shutil.which('unsquashfs') or shutil.which('unsquashfs4')
    require(unsquashfs, 'Install squashfs-tools (unsquashfs)')
    require(not args.out.exists(), 'Output already exists')
    with tempfile.TemporaryDirectory(prefix='router-fw-') as temp:
        temp = Path(temp)
        paths = ['lib/modules/4.4.198/kernel/drivers/'+m for m in ('mt_wifi.ko', 'wifi_emi_loader.ko')]
        subprocess.run([unsquashfs, '-no-progress', '-no-xattrs', '-o', str(candidates[0]),
                        '-d', str(temp/'rootfs'), str(args.vendor_image.resolve()), *paths], check=True)
        extracted = {}
        for name, spec in FW['artifacts'].items():
            path = temp/'rootfs/lib/modules/4.4.198/kernel/drivers'/spec['module']
            require(not path.is_symlink(), 'Unexpected module symlink')
            module = path.read_bytes()
            data = module[spec['offset']:spec['offset']+spec['size']]
            require(len(data) == spec['size'] and digest(data) == spec['sha256'],
                    'Extracted firmware does not match the supported artifact: '+name)
            extracted[name] = data
        new_private_dir(args.out)
        for name, data in extracted.items():
            (args.out/name).write_bytes(data)
        (args.out/'SHA256SUMS').write_text(''.join(digest(b)+'  '+n+'\n' for n, b in extracted.items()))
        # Operator acknowledgement record, not a license or a legal authorization.
        record = {'vendor_image_sha256': digest(source), 'operator_acknowledged_vendor_terms': True,
                  'redistribution_permission_established': False}
        save_json(args.out/'provenance.json', record)
        (args.out/'FWDOC').write_text(digest(json.dumps(record, sort_keys=True).encode()))
    print('Six firmware files extracted and verified locally. Do not upload them to this repository.')


def checked_firmware(directory):
    result = {}
    for name, spec in FW['artifacts'].items():
        data = (directory/name).read_bytes()
        require(len(data) == spec['size'] and digest(data) == spec['sha256'], 'Firmware integrity check failed: '+name)
        result[name] = data
    doc = (directory/'FWDOC').read_text().strip()
    require(re.fullmatch('[a-f0-9]{64}', doc) is not None, 'Missing firmware acknowledgement record')
    result['FWDOC'] = doc.encode()
    result['SHA256SUMS'] = ''.join(digest(result[n])+'  '+n+'\n' for n in FW['artifacts']).encode()
    return result


def ap_config(ssid, psk, country, band):
    require(1 <= len(ssid.encode()) <= 32 and not any(c in ssid for c in '\r\n\0'), 'Invalid SSID')
    require(re.fullmatch('[A-Z]{2}', country) is not None, 'Use the legal two-letter country code')
    require(re.fullmatch('[a-f0-9]{64}', psk) is not None, 'Invalid derived WPA2 key')
    config = f'driver=nl80211\ninterface={"wlan0" if band == 2 else "wlan5"}\nbridge=br-lan\nssid={ssid}\ncountry_code={country}\nieee80211d=1\nwmm_enabled=1\nieee80211n=1\nauth_algs=1\nwpa=2\nwpa_key_mgmt=WPA-PSK\nrsn_pairwise=CCMP\nwpa_psk={psk}\n'
    if band == 2:
        config += 'hw_mode=g\nchannel=6\nsupported_rates=60 120 240\nbasic_rates=60\n'
    else:
        config += 'hw_mode=a\nchannel=36\nht_capab=[HT40+]\nieee80211ac=1\nvht_oper_chwidth=1\nvht_oper_centr_freq_seg0_idx=42\n'
    return config.encode()


def arm_elf(data):
    return (len(data) >= 20 and data[:6] == b'\x7fELF\x01\x01'
            and struct.unpack_from('<H', data, 18)[0] == 40)


def module_version(data):
    require(arm_elf(data), 'Expected a little-endian ARM32 ELF module')
    versions = re.findall(rb'vermagic=([^\0]+)\0', data)
    require(len(versions) == 1 and versions[0].startswith(b'6.18.60 '), 'Unexpected kernel module vermagic')
    return versions[0]


def provision(args):
    if args.work:
        paths = discover(args.work)
        args.base_cpio = args.base_cpio or paths['base_cpio']
        args.modules = args.modules or paths['modules']
        args.hostapd = args.hostapd or paths['hostapd']
    require(args.base_cpio and args.modules and args.hostapd, 'Supply --work or explicit --base-cpio, --modules and --hostapd')
    require(not args.out.exists(), 'Output already exists')
    eeprom = calibration_from_backup(args.backup, args.factory_offset)
    key = args.authorized_key.read_text().strip()
    require(len(key.splitlines()) == 1 and re.fullmatch(r'(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256) [A-Za-z0-9+/=]+(?: [^\r\n]*)?', key),
            'Provide one OpenSSH PUBLIC key, not a private key')
    subprocess.run(['ssh-keygen', '-l', '-f', str(args.authorized_key)], check=True, stdout=subprocess.DEVNULL)
    # Drop comments to avoid embedding a local account/hostname in the image.
    key = ' '.join(key.split()[:2])+'\n'
    require(shutil.which('dropbearkey'), 'Install dropbear-bin on the build host for a per-device SSH host key')
    with tempfile.TemporaryDirectory(prefix='router-host-key-') as temp:
        host_key_path = Path(temp)/'host-key'
        generated = subprocess.check_output(['dropbearkey', '-t', 'ed25519', '-f', str(host_key_path)], stderr=subprocess.STDOUT).decode()
        host_key = host_key_path.read_bytes()
        host_public = next((line for line in generated.splitlines() if line.startswith('ssh-ed25519 ')), None)
        require(host_public is not None, 'Host-key generation did not return an Ed25519 public key')
        host_public = ' '.join(host_public.split()[:2])+'\n'
    password = getpass.getpass('New Wi-Fi passphrase (8-63 printable ASCII characters): ')
    require(8 <= len(password) <= 63 and all(32 <= ord(c) <= 126 for c in password), 'Invalid Wi-Fi passphrase')
    require(password == getpass.getpass('Repeat Wi-Fi passphrase: '), 'Passphrases differ')
    psk24 = hashlib.pbkdf2_hmac('sha1', password.encode(), args.ssid24.encode(), 4096, 32).hex()
    psk5 = hashlib.pbkdf2_hmac('sha1', password.encode(), args.ssid5.encode(), 4096, 32).hex()
    aps = (ap_config(args.ssid24, psk24, args.country, 2), ap_config(args.ssid5, psk5, args.country, 5))
    base = read(args.base_cpio.read_bytes())
    require('init' in base and 'etc/rc.common' in base, 'Not an OpenWrt newc initramfs')
    for name in list(base):
        if (name == 'etc/shadow' or name.startswith(('etc/dropbear/', 'root/.ssh/', 'etc/mt7629-wifi/'))
            or name in ('etc/config/network', 'etc/config/dhcp', 'etc/config/dropbear', 'etc/config/system')
            or name.startswith('opt/mt7629/')
            or (name.startswith(('etc/modules.d/', 'etc/modules-boot.d/'))
                and any(m.encode() in base[name][1] for m in ('mt76', 'mt7615', 'mt7629', 'mac80211', 'cfg80211', 'compat')))):
            del base[name]
        elif name.startswith('etc/rc.d/') and any(s in name for s in ('wpad', 'uhttpd')):
            del base[name]
    # Give root a fresh, undisclosed random password hash; access is public-key only.
    root_hash = subprocess.check_output(['openssl', 'passwd', '-6', '-stdin'], input=(secrets.token_urlsafe(48)+'\n').encode()).strip()
    put(base, 'etc/shadow', b'root:'+root_hash+b':0:0:99999:7:::\n')
    put(base, 'etc/dropbear', mode=stat.S_IFDIR | 0o700)
    put(base, 'etc/dropbear/authorized_keys', key.encode())
    put(base, 'etc/dropbear/dropbear_ed25519_host_key', host_key)
    put(base, 'etc/config/dropbear', b"config dropbear\n option PasswordAuth 'off'\n option RootPasswordAuth 'off'\n option Interface 'lan'\n option Port '22'\n")
    put(base, 'etc/config/network', b"config interface 'loopback'\n option device 'lo'\n option proto 'static'\n option ipaddr '127.0.0.1'\n option netmask '255.0.0.0'\nconfig device\n option name 'br-lan'\n option type 'bridge'\n list ports 'lan1'\n list ports 'lan2'\n list ports 'lan3'\n list ports 'lan4'\nconfig interface 'lan'\n option device 'br-lan'\n option proto 'static'\n option ipaddr '192.168.1.1'\n option netmask '255.255.255.0'\nconfig interface 'wan'\n option device 'eth1'\n option proto 'dhcp'\n")
    put(base, 'etc/config/dhcp', b"config dnsmasq\n option domainneeded '1'\n option boguspriv '1'\n option localservice '1'\nconfig dhcp 'lan'\n option interface 'lan'\n option start '100'\n option limit '100'\n option leasetime '12h'\nconfig dhcp 'wan'\n option interface 'wan'\n option ignore '1'\n")
    put(base, 'etc/config/system', f"config system\n option hostname 'openwrt'\n option timezone 'UTC'\nconfig timezone\n option name 'UTC'\n".encode())
    # Existing upstream firewall policy is retained, but no web service is enabled.
    require('etc/config/firewall' in base, 'Base initramfs must include the upstream firewall configuration')
    versions = set()
    for module in MODULES:
        data = (args.modules/(module+'.ko')).read_bytes()
        versions.add(module_version(data))
        put(base, 'opt/mt7629/modules/'+module+'.ko', data)
    require(len(versions) == 1, 'Module kernel versions/configuration do not match')
    manifest = ''.join(digest(base['opt/mt7629/modules/'+m+'.ko'][1])+'  '+m+'.ko\n' for m in MODULES)
    put(base, 'opt/mt7629/modules/SHA256SUMS', manifest.encode())
    require(any(n.endswith('/hwmon.ko') for n in base), 'Base image is missing hwmon.ko')
    put(base, 'lib/firmware/mediatek/mt7629_factory.bin', eeprom)
    put(base, 'lib/firmware/mediatek/mt7629-calibration.sha256', (digest(eeprom)+'  mt7629_factory.bin\n').encode())
    put(base, 'opt/mt7629/fw', mode=stat.S_IFDIR | 0o700)
    for name, data in checked_firmware(args.firmware).items():
        put(base, 'opt/mt7629/fw/'+name, data)
    hostapd = args.hostapd.read_bytes()
    require(arm_elf(hostapd) and b'ieee80211ac' in hostapd, 'Provide the ARM hostapd/wpad binary built with VHT support')
    put(base, 'opt/mt7629/bin/hostapd', hostapd, stat.S_IFREG | 0o700)
    for src, dest in [('mt7629-wifi-prepare.sh', 'usr/libexec/mt7629-wifi-prepare'),
                      ('mt7629-hostapd24.sh', 'usr/libexec/mt7629-hostapd24'),
                      ('mt7629-wifi.init', 'etc/init.d/mt7629-wifi')]:
        put(base, dest, (ROOT/'runtime'/src).read_bytes(), stat.S_IFREG | 0o755)
    put(base, 'etc/mt7629-wifi/ap24.conf', aps[0])
    put(base, 'etc/mt7629-wifi/ap5.conf', aps[1])
    for name, target in [('etc/rc.d/S95mt7629-wifi', '../init.d/mt7629-wifi'),
                         ('etc/rc.d/K10mt7629-wifi', '../init.d/mt7629-wifi')]:
        put(base, name, target.encode(), stat.S_IFLNK | 0o777)
    new_private_dir(args.out)
    blob = write(base)
    (args.out/'rootfs.cpio').write_bytes(blob)
    (args.out/'host-key.pub').write_text(host_public)
    (args.out/'known_hosts').write_text('192.168.1.1 '+host_public)
    save_json(args.out/'device.json', {'model': MODEL, 'calibration_sha256': digest(eeprom),
        'rootfs_sha256': digest(blob), 'private_device_image': True,
        'authorized_key_sha256': digest(key.encode()), 'hardware_validated': False})
    print('Per-device initramfs prepared. This output contains your Wi-Fi key and calibration: keep it private.')


def install(args):
    from verify_image import validate, negative_tests
    require(args.confirm_model == MODEL and args.confirm_write_both, 'Confirm physical model and both kernel writes')
    require(args.accept_unvalidated_image, 'This generated image needs hardware validation; explicit acceptance is required')
    image = args.image.resolve()
    validate(image.read_bytes())
    negative_tests(image.read_bytes())
    manifest = json.loads(args.manifest.read_text())
    device = json.loads((args.device/'device.json').read_text())
    require(manifest.get('model') == MODEL and manifest.get('image_sha256') == digest(image.read_bytes()), 'Image/manifest mismatch')
    require(device.get('calibration_sha256') == manifest.get('calibration_sha256'), 'Image was built for a different device profile')
    require(manifest.get('offline_validation') is True, 'Image has not passed the offline packaging checks')
    require(re.fullmatch(r'[A-Za-z0-9_.:-]+', args.interface) and not args.interface.startswith('-'), 'Invalid interface name/address')
    require(args.target == '192.168.1.1', 'This Rescue recipe uses the documented fixed target address')
    with socket.socket() as sock:
        sock.settimeout(3)
        require(sock.connect_ex((args.target, 22)) != 0, 'SSH is running: router is not in the expected Rescue state')
    if not args.execute:
        print('Dry run: manifest and device profile match. No transfer performed. Use --execute only in physical Rescue Mode.')
        return
    require(sys.stdin.isatty(), 'Installation requires an interactive terminal')
    print('Connect only the intended router by Ethernet. Rescue writes Kernel AND Kernel2. Do not interrupt power.')
    require(input('Type WRITE BOTH KERNELS to send this image: ') == 'WRITE BOTH KERNELS', 'Cancelled')
    subprocess.run(['curl', '--interface', args.interface, '--tftp-blksize', '512',
                    '--connect-timeout', '10', '--max-time', '600', '--upload-file', str(image),
                    'tftp://'+args.target+'/'], check=True)
    print('Transfer complete, not proof of flash completion. Keep power connected and wait for the normal boot (up to 15 minutes).')
    for _ in range(90):
        time.sleep(10)
        with socket.socket() as sock:
            sock.settimeout(2)
            if sock.connect_ex((args.target, 22)) == 0:
                print('SSH is reachable. Verify SSH host identity and run the post-install checks; installation is not declared validated yet.')
                return
    raise ValueError('No SSH after 15 minutes. Do not retry flashing or interrupt power without investigating.')


def postcheck(args):
    require((args.device/'known_hosts').is_file(), 'Missing provisioned host identity')
    script = '''set -eu
test "$(cat /tmp/sysinfo/board_name)" = asus,rt-acrh18
grep -q '^40000000-43ffffff : System RAM' /proc/iomem
grep -q '^44200000-47ffffff : System RAM' /proc/iomem
grep -qx 'supported_rates=60 120 240' /etc/mt7629-wifi/ap24.conf
grep -qx 'basic_rates=60' /etc/mt7629-wifi/ap24.conf
echo 'Boot identity:'
cat /proc/sys/kernel/random/boot_id
cat /proc/uptime
for interface in wlan0 wlan5; do
 iw dev "$interface" info | grep -q 'type AP'
done
echo 'Transmit queues:'
cat /sys/kernel/debug/ieee80211/phy0/mt76/xmit-queues
echo 'PASS: board identity, EMI reservation, OFDM mitigation and both APs'
echo 'Client WPA2/DHCP/traffic, reboot and cold-boot tests are still required.'
'''
    subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'UserKnownHostsFile='+str((args.device/'known_hosts').resolve()),
        '-o', 'ConnectTimeout=10', '-i', str(args.identity), 'root@192.168.1.1', 'sh'],
        input=script.encode(), check=True, timeout=60)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    b = sub.add_parser('backup', help='Read all MTD partitions over existing SSH; never write flash')
    b.add_argument('--router', required=True)
    b.add_argument('--identity', type=Path)
    b.add_argument('--confirm-model', required=True, choices=[MODEL])
    b.add_argument('--out', required=True, type=Path)
    b.set_defaults(func=backup)
    f = sub.add_parser('firmware', help='Extract six verified blobs from your supported vendor image')
    f.add_argument('--vendor-image', required=True, type=Path)
    f.add_argument('--accept-vendor-terms', action='store_true')
    f.add_argument('--out', required=True, type=Path)
    f.set_defaults(func=extract_firmware)
    c = sub.add_parser('provision', help='Prepare private initramfs using YOUR backup and SSH public key')
    for name in ('backup', 'firmware', 'authorized-key', 'out'):
        c.add_argument('--'+name, required=True, type=Path)
    for name in ('work', 'base-cpio', 'modules', 'hostapd'):
        c.add_argument('--'+name, type=Path)
    c.add_argument('--factory-offset', type=lambda s:int(s, 0), default=0)
    c.add_argument('--ssid24', default='OpenWrt-2G')
    c.add_argument('--ssid5', default='OpenWrt-5G')
    c.add_argument('--country', required=True)
    c.set_defaults(func=provision)
    i = sub.add_parser('install', help='Guarded TFTP transfer; dry run unless --execute is passed')
    for name in ('image', 'manifest', 'device'):
        i.add_argument('--'+name, type=Path, required=True)
    i.add_argument('--target', default='192.168.1.1')
    i.add_argument('--interface', required=True)
    i.add_argument('--confirm-model', required=True, choices=[MODEL])
    i.add_argument('--confirm-write-both', action='store_true')
    i.add_argument('--accept-unvalidated-image', action='store_true')
    i.add_argument('--execute', action='store_true')
    i.set_defaults(func=install)
    v = sub.add_parser('postcheck', help='Check the installed router using the locally provisioned SSH host identity')
    v.add_argument('--device', type=Path, required=True)
    v.add_argument('--identity', type=Path, required=True)
    v.set_defaults(func=postcheck)
    args = p.parse_args()
    os.umask(0o077)
    try:
        args.func(args)
    except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
        p.exit(1, 'ERROR: '+str(exc)+'\n')


if __name__ == '__main__':
    main()
