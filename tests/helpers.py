from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Prefer the workspace EC1 engine if it is not already importable.
os.environ.setdefault("EC2_ESTCON_PATH", "/workspace/esterian-conquest/estcon")
os.environ.setdefault("EC2_SCRYPT_N", "1024")  # faster hashes in tests; still a power of two


def temp_data_dir() -> str:
    return tempfile.mkdtemp(prefix="ec2-test-")


class DataTest(unittest.TestCase):
    def setUp(self):
        self.data = temp_data_dir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.data, ignore_errors=True)
