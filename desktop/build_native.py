"""Build the firmware UI desktop adapter with CMake (Windows via WSL/MinGW)."""

from pathlib import Path
import argparse
import shutil
import hashlib
import subprocess
import sys
from firmware_paths import select_firmware, build_stamp

ROOT = Path(__file__).resolve().parents[1]


def linux_path(path):
    p = Path(path).resolve().as_posix()
    return '/mnt/' + p[0].lower() + p[2:] if len(p) > 2 and p[1] == ':' else p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wsl', default='Ubuntu-22.04')
    parser.add_argument('--firmware', help='Explicit PrismOS (or legacy Aster) checkout')
    parser.add_argument('--external-theme-poc', action='store_true', help='Enable local development-only external desktop layout')
    parser.add_argument('--scene-engine', '--storybook-poc', dest='storybook_poc', action='store_true',
                        help='Enable the desktop-only unified scene engine (schema 2)')
    parser.add_argument('--scene-runtime', action='store_true', help='Use the same asynchronous scene adapter as S31')
    parser.add_argument('--fairy', action='store_true', help='Explicitly build local Fairy theme experiment')
    args = parser.parse_args()
    if args.scene_runtime and (args.storybook_poc or args.external_theme_poc):
        parser.error('--scene-runtime is exclusive with reference scene/external POC')
    runtime = '-DPRISM_SCENE_RUNTIME=' + ('ON' if args.scene_runtime else 'OFF')
    poc = '-DPRISM_EXTERNAL_THEME_POC=' + ('ON' if args.external_theme_poc or args.storybook_poc else 'OFF')
    story = '-DPRISM_STORYBOOK_POC=' + ('ON' if args.storybook_poc else 'OFF')
    firmware = select_firmware(ROOT, args.firmware)
    if not (firmware / 'systems/zephyr/ui/launcher/flux.c').is_file():
        parser.error('找不到固件 UI 源码：' + str(firmware))
    print('Firmware UI source:', firmware)
    source = ROOT / 'desktop/native'
    fairy_option = '-DPRISM_ENABLE_FAIRY_EXPERIMENT=' + ('ON' if args.fairy else 'OFF')
    if sys.platform == 'win32':
        build = ROOT / 'build/desktop-windows'
        run = lambda command: subprocess.run(['wsl', '-d', args.wsl, '--', *command], check=True)
        run(
            [
                'cmake',
                '-S',
                linux_path(source),
                '-B',
                linux_path(build),
                '-DCMAKE_SYSTEM_NAME=Windows',
                '-DCMAKE_C_COMPILER=x86_64-w64-mingw32-gcc',
                '-DCMAKE_EXE_LINKER_FLAGS=-static',
                '-DCMAKE_BUILD_TYPE=Release',
                '-DASTER_FIRMWARE=' + linux_path(firmware),
                poc,
                story,
                fairy_option,
                runtime,
            ]
        )
        run(['cmake', '--build', linux_path(build), '-j', '8'])
        node = shutil.which('node')
        if node:
            destination = ROOT / '.tools/desktop/node.exe'
            destination.parent.mkdir(parents=True, exist_ok=True)
            if Path(node).resolve() != destination.resolve() and (
                not destination.exists()
                or hashlib.sha256(Path(node).read_bytes()).digest()
                != hashlib.sha256(destination.read_bytes()).digest()
            ):
                shutil.copy2(node, destination)
    else:
        build = ROOT / 'build/desktop-core'
        subprocess.run(
            ['cmake', '-S', str(source), '-B', str(build), '-DCMAKE_BUILD_TYPE=Release',
             '-DASTER_FIRMWARE=' + str(firmware), poc, story, fairy_option, runtime], check=True
        )
        subprocess.run(['cmake', '--build', str(build), '-j', '8'], check=True)
    stamp = build_stamp(ROOT)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(str(firmware) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()

