"""海神 Tone 的公共契约：把 Comfy Flash 的标准面板接到 Haishen 原生引擎上。

``h3_tone()`` 负责面板本身（提示词、图片、画布、时长、Seed、交付）；这里只替换采样旋钮：
引擎固定六步、INT8FP8 Attention、Sol 稀疏、默认一致模式，调用方唯一能选的是采样档位。
所以 ``sampling_policy`` / ``presets`` / ``advanced`` 都在这里改写，不让调用方去问引擎没有的配方。
"""

from __future__ import annotations

from .h3_contract import h3_tone

#: 引擎固定六步采样；Balanced 是已验证的生产口径，Fast 是显式可选项。
TIERS = ("balanced", "fast")


def haishen_tone(spec, *, capability, image_role):
    """A Tone that renders on the deployed Haishen engine instead of ComfyUI."""
    tone = h3_tone(spec, capability=capability, image_role=image_role)
    tone["advanced"] = {
        "sampling_tier": {
            "type": "string",
            "default": "balanced",
            "choices": list(TIERS),
            "note": "balanced=已验证的生产口径（前两步稠密）；fast=稀疏起点提前到第一步，"
                    "整镜更快，但动作时序与 balanced 不同，需要显式选择。",
        },
    }
    tone["presets"] = {"haishen": {"sampling_tier": "balanced"}}
    tone.pop("sampling_policy", None)
    tone["engine"] = "haishen"
    tone["haishen_capability"] = {
        "first_last_frame_to_video": "fl2va",
        "reference_image_to_video": "ref2va",
    }[capability]
    tone["tags"] = [*tone.get("tags", []), "haishen"]
    return tone

def _video_spec(tone, preset, capability, image_role, image_control, note):
    return haishen_tone({
        "id": tone,
        "output": "video",
        "inputs": {"required": ["prompt", "image_in"], "optional": []},
        "prompt_format": {"required": True},
        "controls": {
            "prompt": {},
            "image_in": image_control,
            "resolution": {
                "default": "768x448",
                "presets": ["768x448", "672x384", "832x480", "1024x576", "1280x720", "1344x768"],
                "limits": "宽高必须是 32 的倍数，画布面积上限约 1.03 MP",
            },
            "duration": {
                "default": 5.0, "min": 1.0, "max": 8.0, "unit": "秒",
                "limits": "24 fps，向上吸附到 17k+5 帧网格（5 秒 = 124 帧），上限 192 帧",
            },
            "seed": {"default": None, "limits": "None=随机（结果里回传实际种子）；整数=固定"},
        },
        "advanced": {},
        "models": {
            "diffusion": f"haishen_{preset}_nvfp4_formal.safetensors",
            "dit_base": f"haishen_{preset}_base_formal.safetensors",
            "text_encoder": "qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors",
            "vae_video": "minimax_h3_video_vae_int8_convrot.safetensors",
            "vae_audio": "minimax_h3_audio_vae_fp32.safetensors",
        },
        "notes": [
            "海神引擎版本、模型资产与采样配置记录在成片元数据。",
            "正式 NVFP4 权重已合并 Pika，推理时无需加载 LoRA。",
            note,
        ],
    }, capability=capability, image_role=image_role)


KEYFRAMES = _video_spec(
    "t1", "fl2va", "first_last_frame_to_video", "first_last_frame",
    {"min_items": 1, "max_items": 2,
     "note": "第 1 张为首帧，可选第 2 张为尾帧。",
     "limits": "首帧拉伸到生成画布，尾帧等比覆盖后居中裁切。建议与画布使用相同宽高比。"},
    "可提供首帧或首尾帧，按输入顺序引用。",
)
REFERENCES = _video_spec(
    "t2", "ref2va", "reference_image_to_video", "reference_image",
    {"min_items": 1, "max_items": 9,
     "note": "按 <Picture N> 的顺序提供一到九张参考图。",
     "limits": "按生成画布面积等比缩小参考图。"},
    "每张参考图都参与视觉编码与视频潜变量采样。",
)
