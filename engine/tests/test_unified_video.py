import contextlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from types import SimpleNamespace

from engine import Flash, agent, haishen
from engine.bank import TONES, t1


class UnifiedVideoTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flash = self.enterContext(Flash({
            "comfyui_root": str(self.root), "comfyui_models_path": str(self.root / "models"),
            "tone_backends": {"t1": "auto", "t2": "auto"},
        }, _persist_history=False))
        self.image = self.root / "reference.png"
        Image.new("RGB", (32, 32)).save(self.image)
        self.request = {"prompt": "A steady shot", "output": self.root / "out.mp4", "seed": 47}
        self.enterContext(patch.object(self.flash, "_check_models", return_value={}))
        self.caps = self.enterContext(patch.object(haishen, "describe", return_value={
            "name": "haishen", "version": "0.1.6", "capabilities": ["t2va", "fl2va", "ref2va"],
            "limits": {"max_frames": 192}, "device": {},
        }))

    def test_catalog_lists_capabilities_once_and_describes_branches(self):
        rows = {row["tone"]: row for row in self.flash.tone_list()}
        self.assertTrue({"t1", "t2"}.issubset(rows))
        self.assertEqual(list(rows), ["t1", "t2", "t3", "t4", "t7", "t8"])
        self.assertEqual(rows["t1"]["modes"], ["text", "first_frame", "first_last_frame"])
        self.assertEqual(rows["t2"]["modes"], ["images", "video_reference"])
        for tone in ("t1", "t2"):
            info = self.flash.tone_info(tone)
            self.assertEqual(rows[tone]["schema_hash"], info["schema_hash"])
        self.assertNotIn("aliases", rows["t1"])
        self.assertNotIn("aliases", rows["t2"])
        branch = self.flash.tone_info("t1")["modes"]["first_last_frame"]
        for model in branch["backends"]["haishen"]["models"]:
            path = Path(model["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        branch = self.flash.tone_info("t1")["modes"]["first_last_frame"]
        self.assertEqual(branch["backends"]["haishen"]["inputs"]["fields"]["image_in"]["min_items"], 2)
        self.assertEqual(branch["selected_backend"], "haishen")
        self.flash._cfg["tone_backends"]["t1"] = "comfy"
        branch = self.flash.tone_info("t1")["modes"]["first_last_frame"]
        self.assertFalse(branch["backends"]["haishen"]["eligible"])
        self.assertIsNone(branch["selected_backend"])

    def test_retired_video_ids_are_rejected_by_discovery_and_dispatch(self):
        config = {"comfyui_root": str(self.root), "rsi_enabled": False}
        for tone in ("t1_hs", "t2_hs", "t5", "t6"):
            with self.subTest(tone=tone):
                info = agent.discover(SimpleNamespace(tone=tone, config=config))
                self.assertEqual(info.get("code"), "UNKNOWN_TONE")
                preflight = self.flash.preflight(tone, image_in=self.image, **self.request)
                self.assertEqual(preflight.get("error", {}).get("code"), "UNKNOWN_TONE")

    def test_t1_selects_all_three_modes_by_image_count(self):
        for image_in, mode in ((None, "text"), (self.image, "first_frame"),
                               ([self.image, self.image], "first_last_frame")):
            with self.subTest(mode=mode):
                check = self.flash.preflight("t1", image_in=image_in, **self.request)
                self.assertTrue(check["ok"], check)
                self.assertEqual((check["backend"], check["mode"]), ("haishen", mode))

    def test_t1_preserves_the_text_only_default_canvas_across_backends(self):
        native = self.flash.preflight("t1", **self.request)
        self.flash._cfg["tone_backends"]["t1"] = "comfy"
        legacy = self.flash.preflight("t1", **self.request)
        for check in (native, legacy):
            self.assertTrue(check["ok"], check)
            self.assertEqual((check["resolved"]["width"], check["resolved"]["height"]), (1344, 768))

    def test_t2_passes_multiple_images_in_order_to_native_engine(self):
        second = self.root / "second.png"
        Image.new("RGB", (32, 32)).save(second)
        with patch.object(haishen, "render", side_effect=lambda run, **conditions: run.output) as render:
            result = self.flash.play("t2", image_in=[second, self.image], **self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual(render.call_args.kwargs["references"], [str(second), str(self.image)])
        self.assertEqual(result["mode"], "images")

    def test_t2_video_reference_and_legacy_parameters_route_before_render(self):
        video = self.root / "guide.mp4"
        video.touch()
        info = {"frame_count": 24, "duration_s": 1, "fps": 24, "audio_present": True, "width": 64, "height": 64}
        with patch("engine.core.media.probe_video", return_value=info):
            check = self.flash.preflight("t2", image_in=self.image, video_in=video, **self.request)
        self.assertTrue(check["ok"], check)
        self.assertEqual((check["backend"], check["mode"]), ("comfy", "video_reference"))
        long = self.flash.preflight("t2", image_in=self.image, duration=10, **self.request)
        self.assertTrue(long["ok"], long)
        self.assertEqual(long["backend"], "comfy")

    def test_native_failure_can_retry_once_without_changing_seed(self):
        fake = Mock(dynamic_vram=True, device="cpu")
        fake.generation.side_effect = contextlib.nullcontext
        fake.versions.return_value = {}
        fake.video_acceleration.return_value = {}
        fake.is_oom.return_value = False
        self.flash._rt = fake
        with patch.object(haishen, "render", side_effect=haishen.HaishenError("worker stopped")), \
                patch.object(TONES["t2"], "play", side_effect=lambda run: run.output) as legacy:
            result = self.flash.play("t2", image_in=self.image, **self.request)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["backend"], "comfy")
        self.assertEqual(legacy.call_args.args[0].seed, 47)
        self.assertEqual(result["backend_fallback"]["code"], "HAISHEN_FAILED")

    def test_reports_original_failure_when_legacy_cannot_accept_the_native_controls(self):
        with patch.object(haishen, "render", side_effect=haishen.HaishenError("worker stopped")), \
                patch.object(TONES["t2"], "play") as legacy:
            result = self.flash.play("t2", image_in=self.image, sampling_tier="fast", **self.request)
        legacy.assert_not_called()
        self.assertEqual((result["backend"], result["error"]["code"]), ("haishen", "HAISHEN_FAILED"))
        self.assertEqual(result["backend_fallback_unavailable"]["code"], "UNSUPPORTED_CONTROL")

    def test_no_legacy_retry_on_cancel_or_first_and_last_frame(self):
        with patch.object(t1, "play_first_frame") as legacy:
            for image_in, code in ((self.image, "HAISHEN_CANCELLED"),
                                   ([self.image, self.image], "HAISHEN_FAILED")):
                with patch.object(haishen, "render", side_effect=haishen.HaishenError("test", code=code)):
                    result = self.flash.play("t1", image_in=image_in, **self.request)
                self.assertEqual(result["error"]["code"], code)
            legacy.assert_not_called()
