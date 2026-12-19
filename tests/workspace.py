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
        (self.root / "config/profiles").mkdir(parents=True)
        for name in (
            "clash",
            "custom",
            "dns",
            "groups",
            "nodes",
            "rules",
            "local.example",
            "full",
            "checks",
        ):
            src = Path("config", name + ".yaml")
            shutil.copyfile(src, self.root / src)
        # Unit tests do not depend on the host FlClash version.
        engine_probe = patch("subconverter.engines.bundled_concord", return_value=None)
        engine_probe.start()
        self.addCleanup(engine_probe.stop)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        engine = patch("subconverter.storage.check_engine", return_value=False)
        self.engine = engine.start()
        self.addCleanup(engine.stop)
