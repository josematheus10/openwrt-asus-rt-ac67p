"""Read/write Linux newc initramfs without extracting files onto the host."""
import stat
from pathlib import PurePosixPath

MAX_ARCHIVE = 128 * 1024 * 1024


def safe_name(name):
    if name.startswith('./'):
        name = name[2:]
    if not name or name.startswith('/') or '..' in name.split('/') or '\\' in name:
        raise ValueError('Unsafe archive path')
    return name


def read(blob):
    if len(blob) > MAX_ARCHIVE:
        raise ValueError('Archive exceeds limit')
    entries, pos = {}, 0
    while pos + 110 <= len(blob):
        if blob[pos:pos+6] != b'070701':
            raise ValueError('Expected newc magic')
        fields = [int(blob[pos+6+i*8:pos+14+i*8], 16) for i in range(13)]
        ns, size = fields[11], fields[6]
        if not 1 <= ns <= 4096 or pos+110+ns > len(blob):
            raise ValueError('Invalid filename size')
        raw = blob[pos+110:pos+110+ns]
        if raw[-1:] != b'\0' or b'\0' in raw[:-1]:
            raise ValueError('Invalid filename terminator')
        name = raw[:-1].decode('utf-8')
        start = (pos+110+ns+3) & ~3
        if start+size > len(blob):
            raise ValueError('Truncated entry')
        data = blob[start:start+size]
        if name == 'TRAILER!!!':
            if size:
                raise ValueError('Invalid trailer')
            return entries
        name = safe_name(name)
        if name in entries:
            raise ValueError('Duplicate archive path')
        entries[name] = (fields, data)
        pos = (start+size+3) & ~3
    raise ValueError('Missing archive trailer')


def put(entries, name, data=b'', mode=stat.S_IFREG | 0o600):
    name = safe_name(name)
    parent = str(PurePosixPath(name).parent)
    if parent != '.' and parent not in entries:
        put(entries, parent, mode=stat.S_IFDIR | 0o755)
    inode = max((f[0] for f, _ in entries.values()), default=0)+1
    fields = [inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name.encode())+1, 0]
    entries[name] = fields, data


def encode(name, fields, data):
    fields = fields.copy()
    fields[6], fields[11] = len(data), len(name.encode())+1
    chunk = b'070701'+''.join(f'{x:08x}' for x in fields).encode()+name.encode()+b'\0'
    chunk += b'\0'*(-len(chunk) % 4)
    return chunk+data+b'\0'*(-len(data) % 4)


def write(entries):
    out = b''.join(encode(n, f, d) for n, (f, d) in entries.items())
    out += encode('TRAILER!!!', [0]*13, b'')
    return out+b'\0'*(-len(out) % 512)
