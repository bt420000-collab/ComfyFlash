from pathlib import Path
import unittest

from engine.bank import TONES
from engine.core import Flash


ROOT = Path(__file__).resolve().parents[2]
SKILL_GUIDE = ROOT / "engine" / "skills" / "comfyflash" / "SKILL.md"


class PromptFormatMetadataTests(unittest.TestCase):
    def test_every_tone_declares_a_required_model_specific_prompt_format(self):
        expected = {
            "t1": "MiniMax H3 T2VA",
            "t2": "MiniMax H3 Ref2VA",
            "t3": "MiniMax H3-Image T2I",
            "t4": "MiniMax H3-Image Edit",
            "t8": "H3 TARA motion_transfer",
        }
        self.assertLessEqual(set(expected) | {"t7"}, set(TONES))
        self.assertFalse(TONES["t7"].TONE["prompt_format"]["required"])
        for tone_id, module in TONES.items():
            with self.subTest(tone=tone_id):
                spec = module.TONE
                metadata = spec.get("prompt_format")
                self.assertIsInstance(metadata, dict)
                requires_prompt = "prompt" in spec["inputs"]["required"]
                self.assertEqual(metadata.get("required"), requires_prompt)
                if not requires_prompt:
                    continue
                self.assertTrue(metadata.get("name"))
                guide = ROOT / metadata["guide"]
                self.assertTrue(guide.is_file(), str(guide))
                if tone_id in expected:
                    self.assertEqual(metadata["name"], expected[tone_id])
                    self.assertEqual(guide, SKILL_GUIDE)

    def test_tone_list_exposes_prompt_format_to_agents(self):
        flash = Flash({"comfyui_root": str(ROOT)})
        items = flash.tone_list()
        self.assertCountEqual([item["tone"] for item in items], TONES.keys())
        for item in items:
            with self.subTest(tone=item["tone"]):
                self.assertEqual(item["prompt_format"]["required"], "prompt" in item["inputs"]["required"])


if __name__ == "__main__":
    unittest.main()
