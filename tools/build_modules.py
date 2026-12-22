#!/usr/bin/env python3
"""Call the module builder with paths derived from a clean OpenWrt build."""
import os
from pathlib import Path
import subprocess
import sys
from build_paths import discover

paths = discover(sys.argv[1])
env = dict(os.environ)
env.update(MT76_DIR=str(paths['work']/'mt76'), KERNEL_DIR=str(paths['kernel']),
           TARGET_STAGING=str(paths['staging']), BACKPORTS_DIR=str(paths['backports']), MAC80211_SYMVERS=str(paths['symvers']),
           CROSS_COMPILE=paths['cross'], STAGING_DIR=str(paths['toolchain']),
           OUT=str(paths['work']/'module-build'))
subprocess.run(['bash', str(Path(__file__).resolve().parents[1]/'scripts/build-mt76.sh')], env=env, check=True)
