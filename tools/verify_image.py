#!/usr/bin/env python3
"""Validate ASUS uImage/FIT/SquashFS structure; this does not prove bootability."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fdt_nodes(blob):
    require(len(blob) >= 40, 'Truncated FDT')
    h = struct.unpack_from('>10I', blob)
    require(h[0] == 0xD00DFEED and 40 <= h[1] <= len(blob), 'Invalid FDT size/magic')
    require(h[2]+h[9] <= h[1] and h[3]+h[8] <= h[1], 'FDT blocks exceed bounds')
    strings, pos, end = blob[h[3]:h[3]+h[8]], h[2], h[2]+h[9]
    stack, nodes = [], {}
    while pos+4 <= end:
        token = struct.unpack_from('>I', blob, pos)[0]
        pos += 4
        if token == 1:
            stop = blob.find(b'\0', pos, end)
            require(stop >= pos, 'Unterminated FDT node')
            stack.append(blob[pos:stop].decode())
            path = '/'+'/'.join(stack[1:])
            require(path not in nodes, 'Duplicate FDT node')
            nodes[path] = {}
            pos = (stop+4) & ~3
        elif token == 2:
            require(bool(stack), 'FDT END_NODE without BEGIN_NODE')
            stack.pop()
        elif token == 3:
            require(pos+8 <= end and bool(stack), 'Truncated FDT property')
            size, idx = struct.unpack_from('>II', blob, pos)
            pos += 8
            require(pos+size <= end and idx < len(strings), 'FDT property exceeds bounds')
            stop = strings.find(b'\0', idx)
            require(stop >= idx, 'Unterminated FDT property name')
            name = strings[idx:stop].decode()
            props = nodes['/'+'/'.join(stack[1:])]
            require(name not in props, 'Duplicate FDT property')
            props[name] = blob[pos:pos+size]
            pos = (pos+size+3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            require(not stack, 'Unclosed FDT nodes')
            return nodes
        else:
            raise ValueError('Invalid FDT token')
    raise ValueError('Missing FDT END')


def validate(data):
    require(128 <= len(data) < 50*1024**2, 'Unexpected image size')
    header = bytearray(data[:64])
    h = struct.unpack('>7I4B32s', header)
    require(h[0] == 0x27051956, 'Invalid uImage magic')
    header[4:8] = bytes(4)
    require(zlib.crc32(header) == h[1], 'Header CRC mismatch')
    require(h[3]+64 == len(data), 'uImage size mismatch')
    require(zlib.crc32(data[64:]) == h[6], 'Payload CRC mismatch')
    require(h[4:6] == (0x40008000, 0x40008000), 'Unexpected load/entry address')
    require(h[7:11] == (5, 2, 2, 3), 'Expected Linux ARM LZMA kernel uImage')
    require(data[32:36] == bytes([3, 0, 0, 4]) and data[36:48].rstrip(b'\0') == b'RT-ACRH18', 'Wrong ASUS model/version header')
    require(data[60] == 0xA9, 'Missing ASUS filesystem-offset prefix')
    offset = int.from_bytes(data[61:64], 'big')
    require(offset % 4 == 0 and 64 < offset and offset+128 <= len(data), 'Invalid filesystem offset')
    require(data[offset:offset+4] == b'hsqs', 'Missing SquashFS footer')
    used = struct.unpack_from('<Q', data, offset+40)[0]
    require(96 <= used <= len(data)-offset, 'SquashFS size exceeds bounds')
    require(struct.unpack_from('<HH', data, offset+28) == (4, 0), 'Unsupported SquashFS version')
    fs_byte, kernel_byte = data[offset+(len(data)-offset)//2], data[offset//2]
    marker = ((kernel_byte + ~fs_byte) if fs_byte else (kernel_byte % 3)-3) & 255
    require(data[53] == marker, 'ASUS TRX marker mismatch')
    fit_size = struct.unpack_from('>I', data, 68)[0]
    require(40 <= fit_size <= offset-64, 'FIT exceeds its container')
    require(data[64+fit_size:offset] == bytes(offset-64-fit_size), 'Unexpected FIT padding')
    nodes = fdt_nodes(data[64:64+fit_size])
    config_name = nodes['/configurations']['default'].rstrip(b'\0').decode()
    config = nodes['/configurations/'+config_name]
    selected = [config[k].rstrip(b'\0').decode() for k in ('kernel', 'fdt')]
    for name in selected:
        path = '/images/'+name
        payload = nodes[path]['data']
        checks = 0
        for sub, props in nodes.items():
            if sub.startswith(path+'/') and 'algo' in props:
                algorithm = props['algo'].rstrip(b'\0').decode()
                require(algorithm in ('crc32', 'sha1', 'sha256'), 'Unexpected FIT checksum algorithm')
                expected = struct.pack('>I', zlib.crc32(payload)) if algorithm == 'crc32' else hashlib.new(algorithm, payload).digest()
                require(props.get('value') == expected, 'FIT checksum mismatch')
                checks += 1
        require(checks > 0, 'Selected FIT image lacks a checksum')
    dt = fdt_nodes(nodes['/images/'+selected[1]]['data'])
    require(b'asus,rt-acrh18\0' in dt['/'].get('compatible', b''), 'Wrong Device Tree model')
    nand = [p for p in dt.values() if b'mediatek,mt7629-snand\0' in p.get('compatible', b'')]
    require(len(nand) == 1 and nand[0].get('status') == b'disabled\0', 'NAND must remain disabled in this recipe')
    reserved = dt.get('/reserved-memory/wmac-emi@44000000', {})
    require(reserved.get('reg') == struct.pack('>II', 0x44000000, 0x200000) and 'no-map' in reserved, 'Wrong EMI reservation')
    return {'model': 'RT-AC67P', 'image_sha256': hashlib.sha256(data).hexdigest(),
            'bytes': len(data), 'offline_validation': True, 'hardware_validated': False,
            'nand': 'disabled', 'emi': '0x44000000+0x200000'}


def negative_tests(data):
    for name in ('header_crc', 'payload_crc', 'fs_offset', 'model', 'squashfs', 'fit_payload'):
        bad = bytearray(data)
        if name == 'header_crc':
            bad[8] ^= 1
        elif name == 'payload_crc':
            bad[-1] ^= 1
        elif name == 'fs_offset':
            bad[61:64] = len(bad).to_bytes(3, 'big')
        elif name == 'model':
            bad[36] ^= 1
        elif name == 'squashfs':
            bad[int.from_bytes(bad[61:64], 'big')] ^= 1
        else:
            nodes = fdt_nodes(bytes(bad[64:]))
            kernel = next(p['data'] for p in nodes.values() if p.get('type') == b'kernel\0')
            pos = bad.find(kernel[:64], 64)
            require(pos >= 64, 'Cannot locate kernel for corruption test')
            bad[pos+32] ^= 1
        if name not in ('header_crc', 'payload_crc'):
            bad[24:28] = struct.pack('>I', zlib.crc32(bad[64:]))
            bad[4:8] = bytes(4)
            bad[4:8] = struct.pack('>I', zlib.crc32(bad[:64]))
        try:
            validate(bytes(bad))
        except (ValueError, KeyError, struct.error):
            continue
        raise ValueError('Corrupted image accepted: '+name)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('image', type=Path)
    p.add_argument('--self-test', action='store_true')
    args = p.parse_args()
    try:
        data = args.image.read_bytes()
        report = validate(data)
        if args.self_test:
            negative_tests(data)
            report['corruption_tests_rejected'] = 6
        print(json.dumps(report, indent=2))
    except (ValueError, KeyError, OSError, struct.error) as exc:
        p.exit(1, 'REJECTED: '+str(exc)+'\n')
