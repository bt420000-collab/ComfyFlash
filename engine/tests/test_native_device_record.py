import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from engine import haishen

class NativeDeviceRecordTests(unittest.TestCase):
    def test_describe_reports_physical_uuid_without_torch(self):
        import json
        haishen._DESCRIBED.clear()
        with patch.object(haishen,"engine_path",return_value=Path("candidate.exe")),patch.object(haishen,"_run_engine",side_effect=["candidate",json.dumps({"device":{"index":0,"name":"RTX","total_bytes":17000,"pci_bus_id":"0000:01:00.0"}})]),patch.object(haishen,"nvidia_inventory",return_value=[{"index":0,"uuid":"GPU-test"}]),patch.object(haishen.subprocess,"run",return_value=SimpleNamespace(stdout="00000000:01:00.0, GPU-test, 621.47\n")):
            info=haishen.describe({"device":"cuda:0"})
        self.assertEqual(info["device"].get("uuid"),"GPU-test")
        haishen._DESCRIBED.clear()

    def test_render_puts_native_device_in_rsi_attempt(self):
        with TemporaryDirectory() as tmp:
            cfg={"device":"cuda:0","comfyui_models_path":tmp}
            attempt=SimpleNamespace(device={})
            run=SimpleNamespace(engine=SimpleNamespace(_cfg=cfg),spec={"models":{}},params={},req={},attempt=attempt,
                _path=lambda role:str(Path(tmp)/(role+".safetensors")))
            info={"device":{"index":0,"uuid":"GPU-test","name":"RTX","total_bytes":17000}}
            with patch.object(haishen,"engine_path",return_value=Path("candidate.exe")),patch.object(haishen,"validate_request",return_value=info),patch.object(haishen,"_ensure_worker",side_effect=RuntimeError("stop before GPU")):
                with self.assertRaisesRegex(RuntimeError,"stop before GPU"):
                    haishen.render(run,references=["a.png"])
            self.assertEqual(attempt.device.get("uuid"),"GPU-test")
            self.assertEqual(attempt.device.get("total_vram_bytes"),17000)

    def test_uuid_is_bound_to_pci_even_if_cuda_and_nvml_orders_differ(self):
        import json
        haishen._DESCRIBED.clear()
        caps={"device":{"index":0,"name":"card B","pci_bus_id":"0000:02:00.0"}}
        inventory=[{"index":0,"uuid":"GPU-A","pci_bus_id":"0000:01:00.0"},{"index":1,"uuid":"GPU-B","pci_bus_id":"0000:02:00.0"}]
        with patch.object(haishen,"engine_path",return_value=Path("candidate.exe")),patch.object(haishen,"_run_engine",side_effect=["candidate",json.dumps(caps)]),patch.object(haishen,"nvidia_inventory",return_value=inventory),patch.object(haishen.subprocess,"run",return_value=SimpleNamespace(stdout="00000000:01:00.0, GPU-A, 621.47\n00000000:02:00.0, GPU-B, 621.47\n")):
            info=haishen.describe({"device":"cuda:0"})
        self.assertEqual(info["device"].get("uuid"),"GPU-B")
        haishen._DESCRIBED.clear()

    def test_missing_pci_does_not_guess_physical_identity(self):
        import json
        haishen._DESCRIBED.clear()
        with patch.object(haishen,"engine_path",return_value=Path("candidate.exe")),patch.object(haishen,"_run_engine",side_effect=["candidate",json.dumps({"device":{"index":0}})]),patch.object(haishen,"nvidia_inventory",return_value=[{"index":0,"uuid":"GPU-A"}]):
            info=haishen.describe({"device":"cuda:0"})
        self.assertIsNone(info["device"].get("uuid"))
        haishen._DESCRIBED.clear()
