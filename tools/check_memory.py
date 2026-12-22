#!/usr/bin/env python3
"""Check the MT7629 EMI memory contract against the final kernel and DTB."""
import argparse
from pathlib import Path
import re
import struct
import sys
from verify_image import fdt_nodes


def require(ok, message):
    if not ok:
        raise ValueError(message)


def words(blob):
    require(len(blob) % 4 == 0, 'Property is not a sequence of 32-bit cells')
    return list(struct.unpack('>'+str(len(blob)//4)+'I', blob))


def number(cells):
    result = 0
    for cell in cells:
        result = (result << 32) | cell
    return result


def ranges(nodes, path):
    parent = path.rsplit('/', 1)[0] or '/'
    ac = number(words(nodes[parent].get('#address-cells', struct.pack('>I', 2))))
    sc = number(words(nodes[parent].get('#size-cells', struct.pack('>I', 1))))
    require(ac in (1, 2) and sc in (1, 2), 'Unsupported address/size cell count')
    values = words(nodes[path]['reg'])
    require(values and len(values) % (ac+sc) == 0, 'Invalid reg geometry')
    return [(number(values[i:i+ac]), number(values[i+ac:i+ac+sc])) for i in range(0, len(values), ac+sc)]


def check(system_map, dtb, load, margin):
    require(margin >= 0x200000, 'Minimum kernel/EMI margin is 2 MiB')
    symbols = {}
    for line in system_map.splitlines():
        m = re.fullmatch(r'([0-9a-fA-F]+)\s+\S\s+(_text|_end)', line.strip())
        if m:
            symbols[m[2]] = int(m[1], 16)
    require('_text' in symbols and '_end' in symbols and symbols['_end'] > symbols['_text'], 'Missing or invalid kernel boundary symbols')
    physical_end = load+symbols['_end']-symbols['_text']
    nodes = fdt_nodes(dtb)
    radios = [p for p, props in nodes.items() if b'mediatek,mt7629-wmac\0' in props.get('compatible', b'')]
    require(len(radios) == 1, 'Expected one MT7629 WMAC node')
    ref = words(nodes[radios[0]].get('memory-region', b''))
    require(len(ref) == 1, 'Expected a single EMI memory-region reference')
    matches = [p for p, props in nodes.items() if props.get('phandle', props.get('linux,phandle')) == struct.pack('>I', ref[0])]
    require(len(matches) == 1, 'EMI phandle does not resolve uniquely')
    emi = matches[0]
    values = ranges(nodes, emi)
    require(len(values) == 1, 'EMI must have one address/size range')
    base, size = values[0]
    require(size == 0x200000 and base % 0x1000000 == 0 and 'no-map' in nodes[emi], 'EMI requires 2 MiB, 16 MiB alignment and no-map')
    require(base >= physical_end+margin, 'Kernel/initramfs overlaps the EMI safety margin')
    dram = [pair for p, props in nodes.items() if props.get('device_type') == b'memory\0' for pair in ranges(nodes, p)]
    require(any(start <= base and base+size <= start+length for start, length in dram), 'EMI is outside declared DRAM')
    for path, props in nodes.items():
        if path.startswith('/reserved-memory/') and path != emi and 'reg' in props:
            for start, length in ranges(nodes, path):
                require(not (base < start+length and start < base+size), 'EMI overlaps another reserved-memory range')
    return physical_end, base, size


def fit_load(data):
    nodes = fdt_nodes(data)
    selected = nodes['/configurations']['default'].rstrip(b'\0').decode()
    kernel = nodes['/configurations/'+selected]['kernel'].rstrip(b'\0').decode()
    values = words(nodes['/images/'+kernel]['load'])
    require(len(values) in (1, 2), 'Invalid FIT load address')
    return number(values)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--system-map', type=Path, required=True)
    p.add_argument('--dtb', type=Path, required=True)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--fit', type=Path)
    source.add_argument('--uimage', type=Path)
    source.add_argument('--load-addr', type=lambda s:int(s, 0))
    p.add_argument('--margin', type=lambda s:int(s, 0), default=0x200000)
    args = p.parse_args()
    try:
        if args.fit:
            load = fit_load(args.fit.read_bytes())
        elif args.uimage:
            header = args.uimage.read_bytes()[:64]
            require(len(header) == 64 and header[:4] == bytes.fromhex('27051956'), 'Invalid uImage header')
            load = struct.unpack_from('>I', header, 16)[0]
        else:
            load = args.load_addr
        end, base, size = check(args.system_map.read_text(), args.dtb.read_bytes(), load, args.margin)
        print(f'PASS: kernel physical end={end:#x}, EMI={base:#x}+{size:#x}, margin={args.margin:#x}')
        print('Verify the actual reservation in /proc/iomem after boot; this is only the build-time contract.')
    except (ValueError, OSError, KeyError, struct.error) as exc:
        p.exit(1, 'REJECTED: '+str(exc)+'\n')
