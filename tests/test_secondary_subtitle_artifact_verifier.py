"""Reject missing layout options on either packaged macOS CPU slice."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / '.github/scripts/verify-macos-secondary-subtitle-artifacts.py'
SPEC = importlib.util.spec_from_file_location('secondary_artifacts', SCRIPT)
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


class SecondaryArtifactTests(unittest.TestCase):
    def test_every_style_and_layout_option_is_required(self):
        verifier.check_slice(b''.join(verifier.REQUIRED_OPTIONS), 'fixture')
        for missing in verifier.REQUIRED_OPTIONS:
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, missing[:-1].decode()):
                verifier.check_slice(b''.join(x for x in verifier.REQUIRED_OPTIONS if x != missing), 'fixture')

    def test_missing_layout_in_either_cpu_slice_blocks_the_probe(self):
        for stale in ('arm64', 'x86_64'):
            with self.subTest(stale=stale), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                library = root / 'Mpv.xcframework/macos/Mpv.framework/Versions/A/Mpv'
                library.parent.mkdir(parents=True)
                library.touch()

                def run(args, **kwargs):
                    if args[:2] == ['lipo', '-archs']:
                        return subprocess.CompletedProcess(args, 0, stdout='arm64 x86_64\n')
                    if args[0] == 'lipo':
                        data = b''.join(verifier.REQUIRED_OPTIONS)
                        if args[3] == stale:
                            data = data.replace(b'secondary-sub-position\0', b'')
                        Path(args[5]).write_bytes(data)
                        return subprocess.CompletedProcess(args, 0)
                    self.fail('A stale universal binary must not reach the runtime probe')

                with patch.object(verifier.subprocess, 'run', side_effect=run):
                    with self.assertRaisesRegex(ValueError, stale + '.*secondary-sub-position'):
                        verifier.verify_package(root)


if __name__ == '__main__':
    unittest.main(verbosity=2)
