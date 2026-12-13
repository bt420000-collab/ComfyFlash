import unittest
from unittest.mock import patch
from engine import haishen
from engine.tests import test_unified_video as fixtures

class NativeVideoReferenceTests(unittest.TestCase):
    setUp = fixtures.UnifiedVideoTests.setUp

    def _video(self):
        video = self.root / "guide.mp4"
        video.touch()
        return video

    def test_capable_candidate_routes_ordered_images_and_visual_video(self):
        self.caps.return_value["capabilities"].append("ref2va_video")
        video = self._video()
        probe = {"frame_count":39,"duration_s":39/24,"fps":24,"audio_present":True,"width":64,"height":64}
        with patch("engine.core.media.probe_video", return_value=probe), patch.object(haishen,"render",side_effect=lambda run,**kw:run.output) as render:
            check = self.flash.preflight("t2",image_in=[self.image,self.image],video_in=video,**self.request)
            self.assertTrue(check["ok"],check)
            self.assertEqual(check["backend"],"haishen")
            result = self.flash.play("t2",image_in=[self.image,self.image],video_in=video,**self.request)
        self.assertTrue(result["ok"],result)
        self.assertEqual(render.call_args.kwargs["references"],[str(self.image),str(self.image)])
        self.assertEqual(render.call_args.kwargs["reference_video"],str(video))

    def test_v016_still_uses_legacy_and_forced_native_is_rejected(self):
        video = self._video()
        probe = {"frame_count":39,"duration_s":39/24,"fps":24,"audio_present":True,"width":64,"height":64}
        with patch("engine.core.media.probe_video",return_value=probe):
            check = self.flash.preflight("t2",image_in=self.image,video_in=video,**self.request)
            self.assertEqual(check.get("backend"),"comfy",check)
            self.flash._cfg["tone_backends"]["t2"] = "haishen"
            forced = self.flash.preflight("t2",image_in=self.image,video_in=video,**self.request)
        self.assertFalse(forced["ok"],forced)
        self.assertEqual(forced["error"]["code"],"HAISHEN_CAPABILITY")

    def test_condition_metadata_preserves_roles_and_order(self):
        self.assertEqual(haishen._condition_inputs(None,None,["a.png","b.png"],"motion.mp4"),
            [("reference_image","a.png"),("reference_image","b.png"),("reference_video","motion.mp4")])

    def test_delivery_retains_video_provenance(self):
        from types import SimpleNamespace
        from contextlib import nullcontext
        run = SimpleNamespace(frames=39,width=64,height=64,output=self.root/"out.mp4",
            req={"fps":24,"input_artifacts":[None],"requested_duration_s":1.5,
                 "requested_frame_count":36,"inspection_frames":1,"overwrite":False},
            image_paths=["a.png"],spec={"outputs":{}},attempt=SimpleNamespace(measure=lambda _:nullcontext()))
        run._artifact_details=lambda:{"provenance":{"inputs":[
            {"role":"reference_image","path":"a.png","metadata":None},
            {"role":"reference_video","path":"guide.mp4","metadata":None}]}}
        cond={"inputs":[{"role":"reference_image","path":"a.png"},{"role":"reference_video","path":"guide.mp4"}]}
        with patch.object(haishen,"_engine_block",return_value={}), patch.object(haishen.artifact,"deliver_video_file",side_effect=RuntimeError("stop")) as deliver:
            with self.assertRaisesRegex(RuntimeError,"stop"):
                haishen._deliver(run,self.root/"raw.mp4",{},None,{"name":"haishen","version":"candidate","device":{}},cond,"balanced",job_id="test",assets={},reused=False)
        self.assertEqual(deliver.call_args.args[2]["provenance"]["inputs"][-1]["path"],"guide.mp4")
