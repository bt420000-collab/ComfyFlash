import json
import unittest
from unittest.mock import patch
from engine import haishen

class BudgetConfigTests(unittest.TestCase):
    def test_capability_query_and_metadata_use_configured_budget(self):
        cfg={"device":"cuda:0","haishen":{"budget_gib":8}}
        haishen._DESCRIBED.clear()
        with patch.object(haishen,"engine_path",return_value="candidate.exe"),patch.object(haishen,"_run_engine",side_effect=["candidate",json.dumps({"version":"candidate"})]) as invoke:
            info=haishen.describe(cfg)
        argv=invoke.call_args.args[0]
        self.assertIn("--budget-gib",argv)
        self.assertEqual(str(argv[argv.index("--budget-gib")+1]),"8")
        self.assertEqual(info["budget_gib"],8)
        haishen._DESCRIBED.clear()
