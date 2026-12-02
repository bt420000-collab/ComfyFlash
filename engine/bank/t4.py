"""t4 · H3 图片编辑，支持有序的多图参考。

沿用 ComfyUI 的 MiniMaxH3ImageConditioning。每张图都进入 Qwen 视觉通道，
也经过 Image VAE 编码为采样所用的参考 latent。提示词中用 <Picture N> 按输入顺序引用。

默认画布以首图的比例匹配参考尺寸区间（resolution="match"）。
指定像素尺寸可用 WxH（两轴为 32 的倍数），例如 1376x768。
"""

from __future__ import annotations

from .. import h3, media

from .h3_contract import h3_tone

TONE = h3_tone({
    "id": "t4",
    "name": "H3 图片编辑",
    "purpose": "用主图和可选的其他参考图生成一张编辑后的图片",
    "output": "image",
    "inputs": {"required": ["prompt", "image_in"], "optional": []},
    "prompt_format": {
        "required": True,
        "name": 'MiniMax H3-Image Edit',
        "instruction": "按官方 H3-Image 编辑规则写一个连续英文段落。用 <Picture N> 按输入顺序标注主图和各参考图的用途，并描述目标画面、保留内容和具体改动。",
    },
    "controls": {
        "prompt": {"note": "按 H3-Image Edit 指南写一个连续英文段落。用 <Picture N> 按输入顺序指定各图用途。"},
        "image_in": {
            "max_items": 16,
            "min_items": 1,
            "note": "1–16 张图的有序列表，元素为绝对路径或图像 Artifact。单图也可直接传路径或 Artifact。",
            "limits": "每张图的 Qwen 视觉输入对齐短边 1024，VAE 参考短边为 1024–2048。",
        },
        "resolution": {
            "default": "match",
            "presets": ["match", "1k", "2k", "max", "16:9", "9:16", "1:1", "4:3", "3:4", "WxH"],
            "limits": "match=按首图比例，将短边标准化到 1024–2048 并对齐 32 像素。"
                      "如需指定画布可用 WxH（两轴均须为 32 的倍数）。1k=1024x1024（单图在 16GB 显卡实测可用）。"
                      "2k / max 更吃显存",
        },
        "seed": {"default": None, "limits": "None=随机（结果里回传实际种子）；整数=固定"},
    },
    "advanced": {
        "steps": {"default": 6, "choices": [6], "note": "PDD 六头蒸馏，只支持 6 步"},
        "cfg": {"default": 1.0, "min": 1.0, "max": 2.0},
        "sampler": {"default": "euler", "choices": ["euler"]},
        "scheduler": {"default": "simple", "choices": ["simple"]},
        "prompt_prefix": {
            "default": "Edit <Picture 1>. ",
            "note": "prompt 里没有 <Picture 时自动加在最前面；写成空串即完全不动 prompt",
        },
    },
    "models": {
        "diffusion": "minimax_h3_image_pruned_int8_convrot.safetensors",
        "text_encoder": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "vae_image": "minimax_h3_image_vae_fp16.safetensors",
    },
    "notes": [
        "必须给 image_in；纯文字出图请换 t3。",
        "图像 Tone 不使用 duration，传了会直接报错。",
    ],
}, capability="image_edit", image_role="edit_source")


def play(run):
    rt = run.rt
    vae_image = run.vae("vae_image")

    prompt = run.prompt
    if "<Picture" not in prompt:
        prompt = str(run.params.get("prompt_prefix") or "") + prompt
    run.prompt = prompt

    images = [media.load_image(rt, path) for path in run.image_paths]

    cond, latent = run.condition(
        h3.cond_image, run.clip(), vae_image, prompt, run.width, run.height, images=images,
    )
    del images
    samples = run.sample(run.unet(), cond, latent)
    image = run.decode_frames(vae_image, samples)
    return run.save_image(image[0])
