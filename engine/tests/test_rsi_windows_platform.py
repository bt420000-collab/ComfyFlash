import json
import unittest
from unittest.mock import patch
from RSI import store

@unittest.skipUnless(hasattr(store.sys,"getwindowsversion"),"Windows direct version API")
class WindowsPlatformTests(unittest.TestCase):
    def test_rsi_environment_does_not_require_wmi(self):
        with patch.object(store.platform,"platform",side_effect=AssertionError("WMI must not run")):
            row=store._legacy_run_values({"ok":True},run_id="windows-env-test")
        env=json.loads(row[-1])
        self.assertTrue(env["platform"].startswith("Windows-"),env)
        self.assertTrue(env["python"])
