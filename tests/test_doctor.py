"""
Unit tests for SystemDoctor diagnostic engine.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from yt_manager.config import YTManagerConfig
from yt_manager.doctor import SystemDoctor, format_doctor_report


class TestSystemDoctor(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.config = YTManagerConfig(base_dir=self.temp_dir)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_doctor_runs_all_categories(self):
        doc = SystemDoctor(self.config)
        report = doc.run_all_checks()
        text = format_doctor_report(report)
        self.assertIn("[TOOLS]", text)
        self.assertIn("[WIRING]", text)
        self.assertIn("[DATABASE]", text)
        self.assertIn("[CLOUD]", text)
        self.assertIn("[PIPELINE]", text)
        self.assertIn("[SCHEDULER]", text)
        self.assertIn("Core Module Wiring", text)


if __name__ == "__main__":
    unittest.main()
