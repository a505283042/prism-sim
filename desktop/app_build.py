"""Build a local WASM APP for Prism Sim without touching the real device dist."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

TARGETS = ('riscv', 'xtensa')


def select_sdk(sim_root: Path, explicit=None) -> Path:
    configured = explicit or os.environ.get('ASTER_SDK') or os.environ.get('PRISM_SDK')
    sdk = Path(configured).expanduser().resolve() if configured else (
        sim_root.parent / 'prism-sdk'
    ).resolve()
    if not (sdk / 'tools/build.py').is_file():
        raise ValueError('找不到 Prism SDK 源码构建工具，请通过 --sdk 指定路径：' + str(sdk))
    return sdk


def project_identifier(project: Path) -> str:
    if not project.is_dir():
        raise ValueError('--build 需要包含 app.toml 的 APP 工程目录，而非 AST 安装包')
    with (project / 'app.toml').open('rb') as stream:
        identifier = tomllib.load(stream)['app']['id']
    if (not isinstance(identifier, str)
            or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}', identifier)
            or '..' in identifier):
        raise ValueError('APP ID 无效')
    return identifier


def simulator_package(project: Path, target: str, identifier: str) -> Path:
    return project / 'build/prism-sim/dist' / target / (identifier + '.ast')


def wsl_path(path: Path, distro: str) -> str:
    result = subprocess.run(
        ['wsl.exe', '-d', distro, '--exec', 'wslpath', '-a', '-u', path.as_posix()],
        check=True, capture_output=True, text=True, encoding='utf-8',
    )
    converted = result.stdout.strip()
    if not converted.startswith('/') or '\n' in converted:
        raise ValueError('无法将 Windows 路径转换为 WSL 路径：' + str(path))
    return converted


def build_sdk(sdk: Path, project: Path, workspace: Path, target: str, distro: str):
    """Run SDK build.py with an isolated output root. No deployment or signing."""
    if sys.platform == 'win32':
        sdk_linux, project_linux, work_linux = (
            wsl_path(p, distro) for p in (sdk, project, workspace)
        )
        # Paths are positional arguments, not interpolated into the shell script.
        script = (
            'set -eu\n'
            'sdk="$1"; project="$2"; workspace="$3"; target="$4"\n'
            'cd "$sdk"\n'
            'py=python3\n'
            'if [ -x "$sdk/.venv-linux/bin/python" ]; then py="$sdk/.venv-linux/bin/python"; fi\n'
            'unset ASTER_SIGN_KEY\n'
            'export ASTER_SDK="$sdk" ASTER_WORKSPACE="$workspace"\n'
            'exec "$py" "$sdk/tools/build.py" "$project" --target "$target" --no-aot\n'
        )
        subprocess.run(
            ['wsl.exe', '-d', distro, '--exec', 'bash', '-c', script,
             'prism-sim-build', sdk_linux, project_linux, work_linux, target],
            check=True,
        )
    else:
        sdk_python = sdk / '.venv-linux/bin/python'
        python = str(sdk_python) if sdk_python.is_file() else sys.executable
        env = dict(os.environ, ASTER_SDK=str(sdk), ASTER_WORKSPACE=str(workspace))
        env.pop('ASTER_SIGN_KEY', None)
        subprocess.run(
            [python, str(sdk / 'tools/build.py'), str(project),
             '--target', target, '--no-aot'],
            cwd=sdk, env=env, check=True,
        )


def compile_project(sim_root: Path, project: Path, target: str, distro: str, sdk_path=None) -> Path:
    """Build into a fresh staging directory and publish only a verified SDK result."""
    project = project.resolve()
    if target not in TARGETS:
        raise ValueError('不支持的模拟器构建架构：' + target)
    identifier = project_identifier(project)
    sdk = select_sdk(sim_root, sdk_path)
    out = simulator_package(project, target, identifier)
    out.parent.mkdir(parents=True, exist_ok=True)
    root = project / 'build/prism-sim'
    print('[Prism Sim] SDK:', sdk, flush=True)
    print('[Prism Sim] build WASM:', project, 'target=' + target, flush=True)
    # Keep a unique staging output on the same filesystem as the final package.
    # Failure never runs an old artifact, and existing device dist stays intact.
    with tempfile.TemporaryDirectory(prefix='stage-', dir=root) as stage:
        workspace = Path(stage)
        build_sdk(sdk, project, workspace, target, distro)
        result = workspace / 'dist' / target / (identifier + '.ast')
        if not result.is_file():
            raise ValueError('SDK 未生成预期 WASM 安装包：' + str(result))
        with result.open('rb') as stream:
            if stream.read(4) != b'ASTP':
                raise ValueError('SDK 输出不是 AST 安装包')
        os.replace(result, out)
    print('[Prism Sim] WASM package:', out, flush=True)
    return out
