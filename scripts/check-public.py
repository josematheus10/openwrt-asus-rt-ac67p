"""Basic source-only publication gate; not a complete secret scanner."""
from pathlib import Path
import re
import subprocess

root = Path(__file__).resolve().parents[1]
forbidden_suffixes = {'.bin', '.ko', '.trx', '.img', '.cpio', '.pem', '.key', '.tgz', '.gz', '.squashfs'}
patterns = [
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
    r'\b(?:ssh-ed25519|ssh-rsa)\s+AAAA',
    r'\bgh[pousr]_[A-Za-z0-9]{20,}',
    r'\bAKIA[A-Z0-9]{16}\b',
    r'/home/[A-Za-z0-9_.-]+/',
    r'C:\\Users\\',
    # Private addresses other than the documented router default.
    r'\b(?:10\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}|192\.168\.(?!1\.)\d{1,3})\.\d{1,3}\b',
]
failures = []
names = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--cached', '--others', '--exclude-standard', '-z']).decode().split('\0')
for name in set(names):
    path = root/name
    if not name or not path.is_file():
        continue
    if path.is_symlink():
        failures.append(name+': source symlink requires review')
        continue
    if path.suffix in forbidden_suffixes:
        failures.append(str(path.relative_to(root))+': forbidden artifact type')
        continue
    text = path.read_text(encoding='utf-8')
    if any(re.search(pattern, text) for pattern in patterns):
        failures.append(str(path.relative_to(root))+': review required')
if failures:
    raise SystemExit('\n'.join(failures))
print('PASS: source-only gate; no matched private keys, tokens or development paths.')
