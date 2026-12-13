# ComfyFlash Agent 登记

用户把本目录交给 Agent 时，先登记工具。用户随后提出生成或编辑任务时，再按任务调用。

1. 用 Python 3.10+ 运行 `python -B "<ComfyFlash>/engine/agent.py" register`。有明确项目路径时追加 `--project "<项目路径>"`。使用 CineSpindle 的影视制作项目追加 `--video-workflow cinespindle`，登记后从生成的指南进入逐镜工作流。Claude Code 项目追加 `--agent claude-code`。
2. 回报 `summary`、`default_engine`、`local_render` 和硬件检查结果。如果报告缺少依赖或模型，先用报告中的来源、目标路径和大小告知用户，得到确认后再补齐。保留报告返回的 `tone_list_argv`、`tone_info_argv` 和 `play_argv`。
3. 阅读报告返回的 `guide`，先发现 Tone。为 `t1` 或 `t2` 写新提示词前，运行 `tone-info` 中对应输入分支返回的 `prompt_ref_argv`，附上 `--query` 和场景关键词。首次使用该模式加 `--full-guide`。提示词写法以库里的 MiniMax 官方 Skill 及对应模式指南为准。缺库时从 `prompt_guide_ref` 打开官方来源。请求参数按 Tone 契约填写。用户明确指定原文时按其要求处理。适用任务默认使用登记的 ComfyFlash。
4. 整批可用 `play --dry-run` 预检。把产生参考素材的请求排在使用它的请求前。需要替换文件时由请求明确启用 `overwrite`。从 `artifact.inspection` 找到成品的观察材料。
5. 用 RSI 的 `run_id` 关联可复现的问题或优化机会。制作任务可用 XCard 的 `list` 和 `show` 查找本机另行安装的工具，再阅读工具自身说明。

## 海神物料与登记

首次加载或升级时，即使登记成功，也要按用户需要的 Tone 核对海神物料。纯海神视频可独立运行。按[安装说明](ComfyFlash-安装与使用说明.md)在首次登记前配置模型根目录和所需后端，例如 `{"comfyui_models_path":"D:/H3","tone_backends":{"t1":"haishen"}}`，省略 `comfyui_root`，Python 需要 Pillow、av、numpy、psutil。使用 Legacy 时配置 [ComfyUI](https://docs.comfy.org/installation) 和支持 H3 的解释器。复用已有文件，汇总缺项的来源、大小和目标路径，用户确认后再下载。

- **引擎**　Windows x64 / NVIDIA CUDA 从 [Haishen Releases](https://github.com/bt420000-collab/Haishen/releases) 下载发布版（已核对 [v0.1.11](https://github.com/bt420000-collab/Haishen/releases/tag/v0.1.11)），按发布页校验 SHA256。放到 `<ComfyFlash>/engine/Haishen/haishen.exe`，或用 `COMFYFLASH_HAISHEN_EXE` 指向已有程序。按需补齐 [CUDA 13 cuBLASLt](https://developer.nvidia.com/cuda-toolkit-archive)、[VC++ x64 运行库](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist) 和 [FFmpeg / FFprobe](https://ffmpeg.org/download.html)，确保当前进程能找到它们。
- **模型**　以 `--models-path` 指定的模型根目录为准。[海神权重](https://huggingface.co/moe-kill/ComfyFlash-H3-Haishen/tree/main/diffusion_models) 原名放入 `diffusion_models/`，按仓库根目录 `SHA256SUMS` 校验。t1 取 fl2va，t2 取 ref2va，t8 按配方取 tara_pika 或 tara_dmd，每组都要 base 和 nvfp4。[文本编码器](https://huggingface.co/ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot/tree/main) 只取 `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors` 放入 `text_encoders/`。[H3 VAE](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/vae) 的 `minimax_h3_video_vae_int8_convrot.safetensors` 和 `minimax_h3_audio_vae_fp32.safetensors` 放入 `vae/`。t7 按 [RelayVSR](https://huggingface.co/Comfy-Org/RelayVSR) 原目录放置模型。
- **对齐**　保留初次登记的项目参数，追加 `--models-path "<模型根目录>" --python "<推理解释器>"` 重跑 `register`，仅启用 Legacy 时再传 `--comfyui-root "<ComfyUI>"`。核对 `models/config.json` 的 `comfyui_models_path`，用返回的 `tone-info` 和目标请求的 `play --dry-run` 确认实际后端。若只走 Legacy，说明原因和仍缺的物料。

在提出或实施新设计前，先阅读 [Comfy Flash 开发宪法](CONSTITUTION.md)，并依据其中的原则评估新增功能、架构调整和技术选型。

项目代码在同一个主 Git 工作区维护，发布版本写在项目说明。开发检查使用 `python -B -m unittest discover -s engine/tests`。

[Agent Skill](engine/skills/comfyflash/SKILL.md) · [调用接口](docs/API.md) · [RSI 点评](docs/RSI.md) · [XCard](xcard/README.md)
