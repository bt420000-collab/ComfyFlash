import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from engine import Flash, agent, haishen, telemetry
from engine.bank import TONES, haishen_contract
from engine.core import _MODEL_KINDS


class HaishenT2Tests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.models = self.root / "models"
        for spec in (TONES["t2"].TONE, haishen_contract.REFERENCES):
            for role, name in spec["models"].items():
                path = self.models / _MODEL_KINDS[role] / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
        reference = self.root / "reference.png"
        Image.new("RGB", (64, 64)).save(reference)
        self.request = dict(tone="t2", prompt="A person walks toward the shore.", image_in=reference,
                            output=self.root / "shot.mp4", duration=3, seed=1)
        self.cfg = dict(comfyui_models_path=str(self.models), tone_backends={"t2": "haishen"},
                        device="cuda:0", rsi_db_path=str(self.root / "rsi.sqlite3"))
        info = {"name": "haishen", "version": "0.1.5", "capabilities": ["ref2va", "fl2va"],
                "limits": {"max_frames": 192}, "device": {"index": 0}}
        self.describe = self.enterContext(patch.object(haishen, "describe", return_value=info))

    def test_t2_uses_the_selected_backend_for_discovery_and_preflight(self):
        with Flash(self.cfg, _persist_history=False) as flash:
            row = next(row for row in flash.tone_list() if row["tone"] == "t2")
            info = flash.tone_info("t2")
            accepted = flash.preflight(**self.request)
            long = flash.preflight(**{**self.request, "duration": 10})
            custom = flash.preflight(**self.request, steps=6)
        self.assertEqual(row["engine"], "haishen")
        self.assertEqual(info["schema_hash"], row["schema_hash"])
        self.assertTrue(info["engine_ready"])
        self.assertEqual(accepted["backend"], "haishen")
        self.assertEqual(accepted["resolved"]["frames"], 73)
        self.assertEqual(long["error"]["code"], "BAD_DURATION")
        self.assertEqual(custom["error"]["code"], "UNSUPPORTED_CONTROL")

    def test_without_selection_t2_still_exposes_legacy_range(self):
        cfg = {**self.cfg, "comfyui_root": str(self.root / "ComfyUI"), "tone_backends": {}}
        with Flash(cfg, _persist_history=False) as flash:
            row = next(row for row in flash.tone_list() if row["tone"] == "t2")
            long = flash.preflight(**{**self.request, "duration": 10}, steps=6)
        self.assertEqual(row["engine"], "comfy")
        self.assertTrue(long["ok"], long)

    def test_native_t2_returns_its_metadata_without_initializing_legacy_runtime(self):
        def deliver(run):
            run.meta.update(run._artifact_details())
            return run.output

        with Flash(self.cfg, _persist_history=False) as flash, \
                patch.object(flash, "runtime", side_effect=AssertionError("legacy runtime initialized")), \
                patch.object(haishen, "render", side_effect=lambda run, **conditions: deliver(run)):
            result = flash.play(**self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tone"], "t2")
        self.assertEqual(result["backend"], "haishen")
        self.assertEqual(result["telemetry"]["workload"]["backend"], "haishen")
        journal = telemetry.legacy_execution(result["telemetry"], result, self.request, TONES["t2"].TONE)
        self.assertEqual(journal["spec"]["models"]["diffusion"], haishen_contract.REFERENCES["models"]["diffusion"])

    def test_native_preflight_reports_engine_limits_and_readiness(self):
        self.describe.return_value["limits"]["max_frames"] = 72
        with Flash(self.cfg, _persist_history=False) as flash:
            invalid = flash.preflight(**self.request)
            self.describe.side_effect = haishen.HaishenError("missing library", code="HAISHEN_MISSING")
            absent = flash.preflight(**self.request)
        self.assertEqual(invalid["error"]["code"], "BAD_PARAM")
        self.assertEqual(absent["error"]["code"], "HAISHEN_MISSING")

    def test_registration_checks_native_requirements_without_calling_torch_probe(self):
        config = self.root / "native.json"
        config.write_text(agent.json_text(self.cfg), encoding="utf-8")
        args = SimpleNamespace(config=config, project=None, video_workflow=None, agent="codex",
                               comfyui_root=None, models_path=None, python=None, auto_schedule=False)
        runtime = {"path": "native-python", "ready": True,
                   "gpus": [{"index": 0, "ready": True, "total_mib": 16384, "free_mib": 16000}]}
        with patch.object(agent, "model_issue", side_effect=lambda path, entry: None if path.is_file() else "missing"), \
                patch.object(agent, "probe_haishen", return_value=runtime), \
                patch.object(agent, "choose_python", side_effect=AssertionError("legacy Python probe")), \
                patch.object(agent, "find_comfyui", side_effect=AssertionError("legacy discovery")):
            result = agent.register(args)
        self.assertTrue(result["ok"], result)
        selected = next(row for row in result["functions"] if row["tone"] == "t2")
        legacy = next(row for row in result["functions"] if row["tone"] == "t1")
        self.assertTrue(selected["ready"])
        self.assertFalse(legacy["ready"])



    @unittest.skipUnless(os.name == "nt", "Windows worker lifetime")
    def test_worker_exits_when_its_host_process_is_killed(self):
        launcher = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from engine.haishen import Worker
root = Path(sys.argv[2])
worker = Worker(0, "test", Path(sys.executable), root, [], root)
worker.dir.mkdir()
(worker.dir / "worker").write_text("import time; time.sleep(90)", encoding="utf-8")
worker.start()
(root / "worker.pid").write_text(str(worker.process.pid), encoding="utf-8")
time.sleep(90)
"""
        self.assert_worker_stops_with_host(launcher)

    @unittest.skipUnless(os.name == "nt", "Windows worker lifetime")
    def test_batch_worker_exits_when_the_cli_host_is_killed(self):
        entry = self.root / "batch-worker.py"
        entry.write_text(
            "import os, time; from pathlib import Path; "
            "Path(__file__).with_name('worker.pid').write_text(str(os.getpid()), encoding='utf-8'); "
            "time.sleep(90)", encoding="utf-8"
        )
        launcher = """
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from engine import agent
root = Path(sys.argv[2])
agent.ENTRY = root / "batch-worker.py"
args = SimpleNamespace(config=root / "config.json", manage_haishen_workers=True)
agent.worker_results(args, [(0, root / "request.json")], 0)
"""
        self.assert_worker_stops_with_host(launcher)

    def assert_worker_stops_with_host(self, launcher):
        import psutil

        pid_file = self.root / "worker.pid"
        checkout = Path(__file__).resolve().parents[2]
        parent = subprocess.Popen([sys.executable, "-B", "-c", launcher, str(checkout), str(self.root)])
        child = None
        try:
            for _ in range(100):
                if pid_file.is_file() and pid_file.stat().st_size:
                    break
                if parent.poll() is not None:
                    self.fail("Worker launcher exited during setup")
                time.sleep(0.05)
            self.assertTrue(pid_file.is_file(), "Worker launcher did not start")
            child = psutil.Process(int(pid_file.read_text(encoding="utf-8")))
            parent.kill()
            parent.wait(timeout=5)
            child.wait(timeout=3)
        finally:
            if parent.poll() is None:
                parent.kill()
                parent.wait(timeout=5)
            if child and child.is_running():
                child.kill()
                child.wait(timeout=5)
