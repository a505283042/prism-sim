"""Unit tests for isolated simulator build outputs and SDK resolution."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app_build import compile_project, select_sdk, simulator_package, build_sdk


class AppBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='prism app test ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sim = self.root / 'prism-sim'
        self.sim.mkdir()
        self.sdk = self.root / 'prism-sdk'
        (self.sdk / 'tools').mkdir(parents=True)
        (self.sdk / 'tools/build.py').touch()
        self.project = self.root / '中文 App'
        self.project.mkdir()
        (self.project / 'app.toml').write_text('[app]\nid = "test.app"\n', encoding='utf-8')
        self.release = self.project / 'dist/riscv/test.app.ast'
        self.release.parent.mkdir(parents=True)
        self.release.write_bytes(b'device AOT')
        self.output = simulator_package(self.project, 'riscv', 'test.app')

    def finish_build(self, sdk, project, workspace, target, distro):
        self.assertEqual(sdk, self.sdk)
        self.assertEqual(project, self.project)
        self.assertEqual(target, 'riscv')
        self.assertEqual(distro, 'Ubuntu')
        self.assertEqual(workspace.parent, self.project / 'build/prism-sim')
        result = workspace / 'dist/riscv/test.app.ast'
        result.parent.mkdir(parents=True)
        result.write_bytes(b'ASTP new wasm')

    def test_success_uses_staging_and_preserves_device_package(self):
        with patch('app_build.build_sdk', side_effect=self.finish_build):
            result = compile_project(self.sim, self.project, 'riscv', 'Ubuntu', self.sdk)
            self.assertEqual(result, self.output)
            self.assertEqual(result.read_bytes(), b'ASTP new wasm')
        self.assertEqual(self.release.read_bytes(), b'device AOT')
        self.assertEqual(list((self.project / 'build/prism-sim').glob('stage-*')), [])

    def test_failed_build_never_returns_previous_artifact(self):
        self.output.parent.mkdir(parents=True)
        self.output.write_bytes(b'ASTP old')
        with patch('app_build.build_sdk', side_effect=subprocess.CalledProcessError(1, 'build')):
            with self.assertRaises(subprocess.CalledProcessError):
                compile_project(self.sim, self.project, 'riscv', 'Ubuntu', self.sdk)
        self.assertEqual(self.output.read_bytes(), b'ASTP old')
        self.assertEqual(self.release.read_bytes(), b'device AOT')

    def test_success_without_new_output_is_rejected(self):
        self.output.parent.mkdir(parents=True)
        self.output.write_bytes(b'ASTP old')
        with patch('app_build.build_sdk'):
            with self.assertRaisesRegex(ValueError, 'SDK 未生成'):
                compile_project(self.sim, self.project, 'riscv', 'Ubuntu', self.sdk)
        self.assertEqual(self.output.read_bytes(), b'ASTP old')

    def test_reject_non_project_and_invalid_id(self):
        with self.assertRaisesRegex(ValueError, 'APP 工程目录'):
            compile_project(self.sim, self.release, 'riscv', 'Ubuntu', self.sdk)
        (self.project / 'app.toml').write_text('[app]\nid = "../bad"\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'APP ID'):
            compile_project(self.sim, self.project, 'riscv', 'Ubuntu', self.sdk)

    def test_sdk_selection(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(select_sdk(self.sim), self.sdk)
        with patch.dict(os.environ, {'PRISM_SDK': str(self.sdk)}, clear=True):
            self.assertEqual(select_sdk(self.sim), self.sdk)
        with self.assertRaisesRegex(ValueError, '找不到 Prism SDK'):
            select_sdk(self.sim, self.root / 'missing')

    def test_sdk_aliases_and_explicit_precedence(self):
        with patch.dict(os.environ, {'ASTER_SDK': str(self.sdk),
                                     'PRISM_SDK': str(self.root / 'missing')}, clear=True):
            self.assertEqual(select_sdk(self.sim), self.sdk)
            with self.assertRaisesRegex(ValueError, '找不到 Prism SDK'):
                select_sdk(self.sim, self.root / 'missing')
        with patch.dict(os.environ, {'ASTER_SDK': str(self.root / 'missing'),
                                     'PRISM_SDK': str(self.sdk)}, clear=True):
            with self.assertRaisesRegex(ValueError, '找不到 Prism SDK'):
                select_sdk(self.sim)
            self.assertEqual(select_sdk(self.sim, self.sdk), self.sdk)

    def test_native_invocation_is_wasm_only_and_unsigned(self):
        workspace = self.project / 'build/prism-sim/stage'
        with patch('app_build.sys.platform', 'linux'), patch('app_build.subprocess.run') as run:
            with patch.dict(os.environ, {'ASTER_SIGN_KEY': 'should-not-use.pem'}):
                build_sdk(self.sdk, self.project, workspace, 'riscv', 'Ubuntu')
            args, kw = run.call_args
            self.assertEqual(args[0][-4:], [str(self.project), '--target', 'riscv', '--no-aot'])
            self.assertEqual(kw['env']['ASTER_WORKSPACE'], str(workspace))
            self.assertNotIn('ASTER_SIGN_KEY', kw['env'])
            self.assertTrue(kw['check'])

    def test_wsl_invocation_preserves_paths_as_arguments(self):
        workspace = self.project / 'build/prism-sim/stage'
        with patch('app_build.sys.platform', 'win32'), patch(
            'app_build.wsl_path', side_effect=['/mnt/d/SDK with spaces', '/mnt/d/中文 App', '/mnt/d/stage']
        ) as convert, patch('app_build.subprocess.run') as run:
            build_sdk(self.sdk, self.project, workspace, 'xtensa', 'Ubuntu')
        self.assertEqual(convert.call_count, 3)
        command = run.call_args.args[0]
        self.assertEqual(command[:6], ['wsl.exe', '-d', 'Ubuntu', '--exec', 'bash', '-c'])
        self.assertEqual(command[-5:], ['prism-sim-build', '/mnt/d/SDK with spaces', '/mnt/d/中文 App',
                                       '/mnt/d/stage', 'xtensa'])
        self.assertIn('--no-aot', command[6])
        self.assertIn('unset ASTER_SIGN_KEY', command[6])
        self.assertNotIn('/mnt/d/中文 App', command[6])
