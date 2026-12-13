"""t1 · 海神优先，具体路由见 VIDEO_MODES 和 video_route。文字 t2va，首帧与首尾帧 fl2va。首尾帧仅支持海神。

t1 · Pika 文生视频 —— H3 fl2va 底盘 + Pika Flex 运动 LoRA，纯文本起手。

配方来源（本机实测可跑的资产）：
    底盘 diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors
    LoRA loras/pika_h3_flex_fl2va_v1_bf16.safetensors
         （Pika 2.0 运动/镜头参考 LoRA，baked_scale=1.0，50 个 block 全量对齐底盘）

采样沿用 Pika 工作流的六步 LCM、固定 sigma、cfg 1.0。
H3 是音视频联合模型，画面和 32 kHz 同期声一起生成，所以产物是带声音的 mp4。
"""

from __future__ import annotations

from copy import deepcopy

from .. import haishen
from . import haishen_contract
from .. import h3, media

from .h3_contract import derived_video_tone, h3_tone

TONE = h3_tone({
    "id": "t1",
    "name": "Pika 文生视频",
    "purpose": "一句 prompt 生成带同期声的短视频，Pika Flex 的运动与镜头质感",
    "output": "video",
    "inputs": {"required": ["prompt"], "optional": []},
    "prompt_format": {
        "required": True,
        "name": 'MiniMax H3 T2VA',
        "instruction": '必须改写为官方 T2VA 三段结构：integrated_multimodal_description、overall_soundscape、non_diegetic_music；不可默认直接传入原始需求或普通翻译。',
    },
    "controls": {
        "prompt": {"note": "必须按 H3 T2VA 三段专用格式编写：integrated_multimodal_description / overall_soundscape / non_diegetic_music；画面与声音描述用英文，对白保留原文。"},
        "resolution": {
            "default": "16:9",
            "presets": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "720p", "WxH"],
            "limits": "短边固定 768，面积上限 768x1344（约 1.03 MP），两轴 32 的倍数；"
                      "720p 等价于 16:9（1344x768），不是标准 720p 画布；1080p 超出模型能力，会被明确拒绝",
        },
        "duration": {
            "default": 5.0,
            "min": 1.0,
            "max": 15.0,
            "unit": "秒",
            "limits": "24 fps，帧数向上吸附到 17k+5 网格，5 秒对应 124 帧；"
                      "可用时长取决于画布和显存余量",
        },
        "seed": {"default": None, "limits": "None=随机（结果里回传实际种子）；整数=固定"},
    },
    "advanced": {
        "steps": {"default": 6, "min": 4, "max": 50},
        "cfg": {"default": 1.0, "min": 1.0, "max": 5.0},
        "sampler": {"default": "lcm", "choices": ["lcm", "res_multistep", "euler", "dpmpp_2m"]},
        "scheduler": {"default": "pika", "choices": ["pika", "simple", "beta", "normal"],
                      "note": "pika 使用原工作流的固定 sigma，需要 lcm 和 6 步"},
        "lora_strength": {"default": 1.0, "min": 0.0, "max": 1.5},
    },
    "models": {
        "diffusion": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "text_encoder": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "vae_video": "minimax_h3_video_vae_int8_convrot.safetensors",
        "vae_audio": "minimax_h3_audio_vae_fp32.safetensors",
        "lora": "pika_h3_flex_fl2va_v1_bf16.safetensors",
    },
    "reserve_vram_gb": 3.0,
    "notes": [
        "只吃 prompt；需要参考图请换 t2。",
        "声音由模型联合生成，v0.1 不接受 audio_in。",
    ],
}, capability="text_to_video")


def play(run):
    cond, latent, frame_count = run.condition(
        h3.cond_text_av, run.clip(), run.prompt, run.width, run.height, run.frames,
    )
    samples = run.sample(run.with_lora(run.unet()), cond, latent)
    audio = run.decode_audio(run.vae("vae_audio"), samples)
    frames = run.decode_frames(run.vae("vae_video"), samples)

    if frames.shape[0] != frame_count:
        run.meta["frames_note"] = "VAE 解出 {} 帧，期望 {}".format(frames.shape[0], frame_count)
    return run.save_video(frames, audio)


FIRST_FRAME = derived_video_tone(
    TONE, tone_id="t1", name="Pika 首帧生视频",
    purpose="用单张图片作为首帧条件，生成带同期声的短视频",
    capability="first_frame_to_video", image_role="first_frame",
    prompt_format={
        "required": True, "name": "MiniMax H3 I2VA",
        "instruction": "先写 I2VA 首帧对齐句，将 <Picture 1> 对齐至 0.00 秒。空一行后写基础模式的三个字段，重点描述后续动作、镜头和声音的变化。",
    },
    image_control={"min_items": 1, "max_items": 1,
                   "note": "首帧图片的绝对路径或图像 Artifact。",
                   "limits": "模型会把首帧调整到生成画布尺寸，建议让图片和输出画布使用同一宽高比。"},
    notes=["首帧条件通过 MiniMaxH3ImageToVideo 编码。", "声音由模型联合生成。"],
)


def _condition_first_frame(rt, clip, vae, prompt, width, height, length, first_frame):
    from comfy_extras.nodes_minimax_h3 import MiniMaxH3ImageToVideo

    return MiniMaxH3ImageToVideo.execute(
        clip=clip, vae=vae, prompt=prompt, width=width, height=height, length=length,
        first_frame=first_frame,
    ).result


def play_first_frame(run):
    first_frame = media.load_image(run.rt, run.image_paths[0])
    vae = run.vae("vae_video")
    cond, latent = run.condition(_condition_first_frame, run.clip(), vae, run.prompt, run.width, run.height,
                                 run.frames, first_frame)
    return h3.finish_conditioned_video(run, vae, cond, latent)


VIDEO_MODES = {"text": ("haishen", "comfy"), "first_frame": ("haishen", "comfy"),
               "first_last_frame": ("haishen",)}
_CAPABILITIES = {"text": "text_to_video", "first_frame": "first_frame_to_video",
                 "first_last_frame": "first_last_frame_to_video"}
_FRAME_PROMPT = {
    "required": True, "name": "MiniMax H3 FL2VA",
    "instruction": "先按官方 FL2VA 句式将 <Picture 1> 对齐至 0.00 秒，将 <Picture 2> 对齐至结尾。"
                   "空一行后写基础模式的三个字段，重点描述两帧之间的动作、镜头运动和同期声。",
    "guide": TONE["prompt_guide_ref"],
}


def input_mode(image_in, video_in):
    if image_in is None:
        return "text"
    return "first_last_frame" if isinstance(image_in, (list, tuple)) and len(image_in) > 1 else "first_frame"


def play_haishen(run):
    first, last = (list(run.image_paths) + [None, None])[:2]
    return haishen.render(run, first_frame=first, last_frame=last)


def video_route(mode, backend, *, single_reference=False, cfg=None):
    legacy, render = (TONE, play) if mode == "text" else (FIRST_FRAME, play_first_frame)
    prompt = _FRAME_PROMPT if mode == "first_last_frame" else legacy["prompt_format"]
    if backend == "haishen":
        spec = deepcopy(haishen_contract.KEYFRAMES)
        render = play_haishen
        spec["haishen_capability"] = "fl2va"
        if mode == "text":
            spec["inputs"]["required"].remove("image_in")
            spec["inputs"]["fields"].pop("image_in")
            spec["controls"].pop("image_in")
            spec["controls"]["resolution"] = deepcopy(legacy["controls"]["resolution"])
            spec["haishen_capability"] = "t2va"
            spec["notes"].pop()  # No image input in text mode.
        else:
            count = 1 if mode == "first_frame" else 2
            role = "first_frame" if count == 1 else "first_last_frame"
            spec["inputs"]["fields"]["image_in"].update(min_items=count, max_items=count, role=role)
            spec["controls"]["image_in"].update(min_items=count, max_items=count, note=(
                "提供 1 张图作为首帧。" if count == 1 else "第 1 张图为首帧，第 2 张图为尾帧。"
            ))
    else:
        spec = deepcopy(legacy)
    name = "H3 文字与关键帧生视频"
    purpose = "以指定的首尾帧生成带同期声的视频" if mode == "first_last_frame" else legacy["purpose"]
    capability = _CAPABILITIES[mode]
    spec["capabilities"][0] = capability
    spec["tags"][2] = capability
    spec.update(name=name, mode=mode, prompt_format=deepcopy(prompt), purpose=purpose)
    spec["controls"]["prompt"]["note"] = prompt["instruction"]
    return spec, render


def expand_public_spec(spec):
    shape = haishen_contract.KEYFRAMES
    spec["purpose"] = "按文字、首帧或首尾帧生成带同期声的视频"
    spec["inputs"] = deepcopy(shape["inputs"])
    spec["inputs"]["required"].remove("image_in")
    spec["inputs"]["optional"].append("image_in")
    spec["inputs"]["fields"]["image_in"].update(required=False, min_items=0)
    for key in ("image_in", "video_in"):
        if key in shape["controls"]:
            spec["controls"][key] = deepcopy(shape["controls"][key])
    spec["capabilities"] = list(_CAPABILITIES.values()) + ["joint_audio"]
