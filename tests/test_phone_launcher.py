"""Check the macOS launch bundle without opening a window or sharing any files."""

import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class PhoneLauncherTests(unittest.TestCase):
    def test_bundle_directly_targets_ghostty(self):
        contents = Path("Phone Subscription.app/Contents")
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundlePackageType"], "APPL")
        self.assertTrue(info["LSUIElement"])
        entry = contents / "MacOS" / info["CFBundleExecutable"]
        self.assertTrue(os.access(entry, os.X_OK))
        subprocess.run(["/bin/sh", "-n", entry], check=True)
        self.assertIn("com.mitchellh.ghostty", entry.read_text())
        self.assertFalse(Path("Phone Subscription.command").exists())

    def test_share_runs_in_project_root_even_with_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Sample project's folder"
            bundle = Path("Phone Subscription.app")
            shutil.copytree(bundle, root / bundle)
            uv = Path(tmp) / ".local/bin/uv"
            uv.parent.mkdir(parents=True)
            uv.write_text('#!/bin/sh\npwd -P\nprintf "%s\\n" "$@"\n')
            uv.chmod(0o700)
            result = subprocess.run(
                ["/bin/sh", root / bundle / "Contents/Resources/share.sh"],
                env={"HOME": tmp, "PATH": "/usr/bin:/bin"},
                cwd="/",
                check=True,
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                result.stdout.splitlines(),
                [str(root.resolve()), "run", "--locked", "subconverter", "share", "--reuse"],
            )
