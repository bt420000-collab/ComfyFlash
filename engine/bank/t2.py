"""t2 · 海神优先，具体路由见 VIDEO_MODES 和 video_route。有序参考图 ref2va，可加参考视频 ref2va_video。

t2 · Pika 参考生视频 —— H3 ref2va 底盘 + Pika Flex 参考 LoRA，一张图定人物/场景。

配方来源（本机实测可跑的资产）：
    底盘 diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors
    LoRA loras/pika_h3_flex_ref2va_v1_bf16.safetensors
         （Pika 2.0 运动参考 LoRA，50 个 block 全量对齐 ref2va 底盘）

参考图的走法与 ComfyUI 的 MiniMaxH3ReferenceToVideo 一致（ref_image_size="match"）：
    1) 等比缩到本次生成画布的面积（只缩不放，32 的倍数）后进 Qwen3-VL 视觉通道；
    2) 同一张图过视频 VAE 变成 ref latent，随每一步采样回灌到底盘。
prompt 里用 <Picture 1> 指代这张参考图。
"""

from __future__ import annotations

from copy import deepcopy

from .. import haishen
from . import haishen_contract
from .. import h3, media
from ..contracts import ParamError

from .h3_contract import derived_video_tone, h3_tone

TONE = h3_tone({
    "id": "t2",
    "name": "Pika 参考生视频",
    "purpose": "给一张参考图，生成保持人物/场景一致、带同期声的短视频",
    "output": "video",
    "inputs": {"required": ["prompt", "image_in"], "optional": []},
    "prompt_format": {
        "required": True,
        "name": 'MiniMax H3 Ref2VA',
        "instruction": '必须改写为官方 Ref2VA 六段结构：subject_definitions、summary、retention_analysis、detailed_description、overall_soundscape、non_diegetic_music；统一引用标签。',
    },
    "controls": {
        "prompt": {"note": "必须按 H3 Ref2VA 六段专用格式编写；使用 <Picture 1> / <Subject N> 并保持引用标签一致。"},
        "image_in": {
            "max_items": 1,
            "min_items": 1,
            "note": "单张参考图（绝对路径或图像 Artifact，可传 1 个元素的列表）；超出数量会在生成前拒绝",
            "limits": "会按本次画布面积等比缩小，不放大",
        },
        "resolution": {
            "default": "768x448",
            "presets": ["768x448", "16:9", "9:16", "1:1", "4:3", "3:4", "720p", "WxH"],
            "limits": "参考图 latent 参与每一步采样，单卡短视频对照用 768x448；"
                      "画布两轴 32 对齐，面积上限约 1.03 MP",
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
        "diffusion": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        "text_encoder": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "vae_video": "minimax_h3_video_vae_int8_convrot.safetensors",
        "vae_audio": "minimax_h3_audio_vae_fp32.safetensors",
        "lora": "pika_h3_flex_ref2va_v1_bf16.safetensors",
    },
    "reserve_vram_gb": 3.0,
    "notes": [
        "必须给 image_in；只要文字请换 t1。",
        "声音由模型联合生成，v0.1 不接受 audio_in。",
    ],
}, capability="reference_image_to_video", image_role="reference_image")


def play(run):
    rt = run.rt
    clip = run.clip()
    vae_video = run.vae("vae_video")

    reference = media.load_image(rt, run.image_paths[0])

    # The v0.1 sampler used a reference latent cast to the model dtype.
    model = run.unet() if run.params["scheduler"] != "pika" else None
    cond, latent, frame_count = run.condition(
        h3.cond_ref_av, clip, vae_video, run.prompt, reference, run.width, run.height, run.frames,
        dtype=model.model_dtype() if model is not None else None,
    )
    if model is None:
        model = run.unet()
    samples = run.sample(run.with_lora(model), cond, latent)
    audio = run.decode_audio(run.vae("vae_audio"), samples)
    frames = run.decode_frames(vae_video, samples)

    if frames.shape[0] != frame_count:
        run.meta["frames_note"] = "VAE 解出 {} 帧，期望 {}".format(frames.shape[0], frame_count)
    return run.save_video(frames, audio)


MIN_REFERENCE_VIDEO_FRAMES = 5

REFERENCES = derived_video_tone(
    TONE, tone_id="t2", name="Pika 多参考生视频",
    purpose="用按顺序提供的多张图片和一段可选动作底片，生成带同期声的短视频",
    capability="multimedia_reference_to_video", image_role="reference_image",
    prompt_format={
        "required": True, "name": "MiniMax H3 Ref2VA",
        "instruction": "使用 Ref2VA 六段结构。图片按输入顺序引用为 <Picture N>，参考视频引用为 <Video 1>。",
    },
    image_control={"min_items": 1, "max_items": 9,
                   "note": "按引用顺序提供一到九张图片的绝对路径或图像 Artifact。",
                   "limits": "保持宽高比，按生成画布面积缩小参考图。"},
    video_control={"min_frames": MIN_REFERENCE_VIDEO_FRAMES,
                   "note": "可选的一段本地视频绝对路径，按 <Video 1> 引用。读取画面并按 24 fps 取样。"},
    notes=["参考视频只提供视觉条件，模型联合生成输出声音。",
           "参考视频取片首，最长取到输出帧数，模型按 17k+5 帧网格向下对齐。"],
)


def _condition_references(rt, clip, vae, prompt, width, height, length, images, video):
    from comfy_extras.nodes_minimax_h3 import MiniMaxH3ReferenceToVideo

    return MiniMaxH3ReferenceToVideo.execute(
        clip=clip, vae=vae, prompt=prompt, width=width, height=height, length=length,
        ref_images={f"ref_image_{index}": image for index, image in enumerate(images, 1)},
        ref_videos={"ref_video_1": video} if video is not None else None,
    ).result


def play_references(run):
    images = [media.load_image(run.rt, path) for path in run.image_paths]
    video = None
    if run.video_path:
        try:
            video = media.load_reference_video(run.rt, run.video_path, fps=h3.FPS, max_frames=run.frames,
                                               max_pixels=h3.MAX_PIXELS)
        except (OSError, ValueError, ImportError, RuntimeError) as exc:
            raise ParamError("BAD_INPUT", f"Unreadable reference video {run.video_path}: {exc}") from exc
        if video.shape[0] < MIN_REFERENCE_VIDEO_FRAMES:
            raise ParamError("BAD_INPUT", f"Reference video must provide at least {MIN_REFERENCE_VIDEO_FRAMES} frames")
    vae = run.vae("vae_video")
    cond, latent = run.condition(_condition_references, run.clip(), vae, run.prompt, run.width, run.height,
                                 run.frames, images, video)
    del images, video
    return h3.finish_conditioned_video(run, vae, cond, latent)


VIDEO_MODES = {"images": ("haishen", "comfy"), "video_reference": ("haishen", "comfy")}
_CAPABILITIES = {"images": "reference_image_to_video", "video_reference": "multimedia_reference_to_video"}


def input_mode(image_in, video_in):
    return "video_reference" if video_in is not None else "images"


def play_haishen(run):
    conditions = {"references": run.image_paths}
    if run.video_path:
        conditions["reference_video"] = run.video_path
    return haishen.render(run, **conditions)


def video_route(mode, backend, *, single_reference=False, cfg=None):
    if mode == "images" and single_reference:
        legacy, render = TONE, play
    else:
        legacy, render = REFERENCES, play_references
    prompt = TONE["prompt_format"] if mode == "images" else legacy["prompt_format"]
    if backend == "haishen":
        spec = deepcopy(haishen_contract.REFERENCES)
        render = play_haishen
        spec["haishen_capability"] = "ref2va"
        if mode == "video_reference":
            spec["haishen_capability"] = "ref2va_video"
            spec["inputs"]["required"].append("video_in")
            spec["inputs"]["fields"]["video_in"] = deepcopy(legacy["inputs"]["fields"]["video_in"])
            spec["inputs"]["fields"]["video_in"]["required"] = True
            spec["controls"]["video_in"] = deepcopy(legacy["controls"]["video_in"])
            spec["notes"].extend(legacy["notes"])
    else:
        spec = deepcopy(legacy)
        if "video_in" in spec["inputs"]["optional"]:
            spec["inputs"]["optional"].remove("video_in")
            if mode == "video_reference":
                spec["inputs"]["required"].append("video_in")
                spec["inputs"]["fields"]["video_in"]["required"] = True
            else:
                spec["inputs"]["fields"].pop("video_in")
                spec["controls"].pop("video_in")

    name = "H3 参考生视频"
    purpose = "按有序参考图片生成带同期声的视频" if mode == "images" and not single_reference else legacy["purpose"]
    capability = _CAPABILITIES[mode]
    spec["capabilities"][0] = capability
    spec["tags"][2] = capability
    spec.update(name=name, mode=mode, prompt_format=deepcopy(prompt), purpose=purpose)
    spec["controls"]["prompt"]["note"] = prompt["instruction"]
    return spec, render


def expand_public_spec(spec):
    shape = REFERENCES
    spec["purpose"] = "按有序图片和可选参考视频生成带同期声的视频"
    spec["inputs"] = deepcopy(shape["inputs"])
    for key in ("image_in", "video_in"):
        if key in shape["controls"]:
            spec["controls"][key] = deepcopy(shape["controls"][key])
    spec["capabilities"] = list(_CAPABILITIES.values()) + ["joint_audio"]
