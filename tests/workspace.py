"""Run file-writing tests in a clean workspace with public policies only."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "configs/profiles").mkdir(parents=True)
        for name in (
            "clash",
            "custom",
            "dns",
            "groups",
            "nodes",
            "rules",
            "local.example",
            "profiles/full",
            "profiles/singapore",
        ):
            src = Path("configs", name + ".yaml")
            shutil.copyfile(src, self.root / src)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        engine = patch("subconverter.storage.check_mihomo", return_value=False)
        self.engine = engine.start()
        self.addCleanup(engine.stop)
