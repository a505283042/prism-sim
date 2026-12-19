"""Resolve the same firmware checkout for native build, UI resources and packaging."""
import os
import sys
from pathlib import Path


def select_firmware(root, explicit=None):
    configured = explicit or os.environ.get('PRISM_FIRMWARE')
    if configured:
        return Path(configured).expanduser().resolve()
    for name in ('PrismOS', 'aster-firmware'):
        candidate = root.parent / name
        if (candidate / 'systems/zephyr/ui/launcher/flux.c').is_file():
            return candidate.resolve()
    return (root.parent / 'PrismOS').resolve()


def build_stamp(root):
    return root / '.tools/desktop' / ('firmware-root-' + sys.platform + '.txt')


def runtime_firmware(root):
    bundled = root / 'resources/firmware'
    if bundled.is_dir():
        return bundled
    stamp = build_stamp(root)
    if stamp.is_file():
        from pathlib import Path
        # A successfully built native executable and fonts/distribution config
        # should refer to the same firmware checkout.
        return Path(stamp.read_text(encoding='utf-8').strip()).resolve()
    return select_firmware(root)
