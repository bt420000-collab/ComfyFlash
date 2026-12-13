import contextlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from weakref import WeakSet

from engine import Flash, haishen
from engine.bank import t7


class NativeRelayVSRTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = root/'source.mp4'
        source.touch()
        self.video = {"width": 335, "height": 191, "frame_count": 37, "fps": 30000 / 1001,
                      "audio_present": True, "duration_s": 37 * 1001 / 30000}
        self.request = {"tone": "t7", "video_in": source, "output": root/'relay.mkv',
                        "seed": 71, "detail": .65, "protect_source": False}
        self.info = {"capabilities": ["relayvsr_x2"], "relayvsr": {"max_output_rgb_bytes": 1 << 30,
                     "max_output_dimension": 16384}, "limits": {"max_frames": 5, "max_width": 32}}
        self.enterContext(patch("engine.core.media.probe_video", return_value=self.video))
        self.enterContext(patch.object(haishen, "describe", return_value=self.info))
        self.flash = self.enterContext(Flash({"comfyui_root": str(root), "tone_backends": {"t7": "auto"}},
                                           _persist_history=False))
        self.enterContext(patch.object(self.flash, "_check_models", return_value={}))

    def test_source_controls_and_geometry_are_shared(self):
        result = self.flash.preflight(**self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["backend"], result["mode"]), ("haishen", "video_upscale"))
        resolved = result["resolved"]
        self.assertEqual((resolved["width"], resolved["height"], resolved["frames"]), (670, 382, 37))
        self.assertEqual(resolved["fps"], 30000 / 1001)
        self.assertEqual(resolved["advanced"]["detail"], .65)
        self.assertFalse(resolved["advanced"]["protect_source"])

    def test_auto_uses_legacy_when_companion_or_capacity_is_missing(self):
        self.info["capabilities"] = []
        result = self.flash.preflight(**self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["backend"], result["backend_fallback"]["code"]), ("comfy", "HAISHEN_CAPABILITY"))
        self.info["capabilities"] = ["relayvsr_x2"]
        self.info["relayvsr"]["max_output_rgb_bytes"] = 1
        result = self.flash.preflight(**self.request)
        self.assertEqual((result["backend"], result["backend_fallback"]["code"]), ("comfy", "HAISHEN_LIMIT"))

    def test_failed_native_run_retries_source_sized_request(self):
        rt = Mock(dynamic_vram=True, device="cpu")
        rt.generation.side_effect = contextlib.nullcontext
        rt.versions.return_value = rt.video_acceleration.return_value = {}
        rt.is_oom.return_value = False
        self.flash._rt = rt
        with patch.object(haishen, "render_relayvsr", side_effect=haishen.HaishenError("runner exited")), \
                patch.object(t7, "play", side_effect=lambda run: run.output) as legacy:
            result = self.flash.play(**self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["backend"], "comfy")
        request = legacy.call_args.args[0]
        self.assertEqual((request.seed, request.width, request.height), (71, 670, 382))
        self.assertEqual(request.params["detail"], .65)
        self.assertFalse(request.params["protect_source"])

    def test_shared_relay_worker_released_after_last_session(self):
        other = self.enterContext(Flash(self.flash._cfg, _persist_history=False))
        worker = Mock()
        worker.sessions = WeakSet((self.flash, other))
        with patch.dict(haishen._RELAY_WORKERS, {0:worker}, clear=True):
            self.flash.close()
            worker.stop.assert_not_called()
            self.assertIn(0, haishen._RELAY_WORKERS)
            other.close()
            worker.stop.assert_called_once_with()
            self.assertNotIn(0, haishen._RELAY_WORKERS)

    def test_relay_worker_closes_stdin_before_waiting_and_closing_job(self):
        calls = Mock()
        worker = SimpleNamespace(job=calls.job, process=calls.process, reader=calls.reader, log=calls.log)
        haishen.RelayWorker.stop(worker)
        names = [call[0] for call in calls.mock_calls]
        self.assertEqual(names[:3], ['process.stdin.close', 'process.wait', 'job.close'])
