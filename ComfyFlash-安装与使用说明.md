# ComfyFlash 新版安装与使用说明

适用于 Windows x64、NVIDIA CUDA 显卡和支持本地文件、终端操作的 AI Agent。本文以海神 v0.1.11 和配套的 ComfyFlash 新版为例。不同 Agent 的界面和授权方式会有差异，按实际检测结果操作。

## 1. 下载 ComfyFlash

从 [ComfyFlash 项目主页](https://github.com/bt420000-collab/ComfyFlash) 下载带海神支持的版本并解压。[下载 v0.3.0 源码 ZIP](https://github.com/bt420000-collab/ComfyFlash/archive/refs/tags/v0.3.0.zip)。 打开解压目录，确认能直接看到 `AGENTS.md`、`engine/agent.py` 和 `engine/haishen.py`。如果解压出了两层同名文件夹，选里面这一层。

准备 [Python 3.10 或更高版本](https://www.python.org/downloads/windows/)。让 Agent 打开 ComfyFlash 目录，或把目录的绝对路径交给它。下文使用三个示例路径，按自己的机器替换。

| 用途 | 示例路径 |
| --- | --- |
| ComfyFlash 程序 | `D:\ComfyFlash` |
| 模型根目录，可复用已有模型库 | `D:\H3` |
| 创作项目和成品 | `D:\CF-Demo` |

## 2. 把这段话发给 Agent

> 请读取 D:\ComfyFlash 的 AGENTS.md 和 docs/API.md，帮我在 D:\CF-Demo 登记 ComfyFlash。先检查显卡、驱动、Python、可用磁盘空间和已有模型。这次只需要用海神 t1 生成第一条有声视频。已有 ComfyUI 就复用合适的环境和模型，没有就按纯海神方式配置。模型根目录用 D:\H3，如发现已有模型库，请先告诉我。列出缺失文件、下载来源、大小和目标位置，等我确认后再补齐。下载后校验文件，重新登记，检查 t1 的文字分支并预检。告诉我实际后端和仍缺的依赖，先不生成。

确认清单后回复：

> 同意下载和安装刚才列出的缺项。保留已有模型和配置，完成后请重新登记并报告结果。

Agent 需要本地命令、目录读写和下载权限。若客户端要求授权，按提示核对操作。没有网络权限时，可用下面的链接手动下载，再让 Agent 接着检查。已有可用环境可直接跳到第 5 节。

## 3. 下载清单与文件位置

### 运行环境

| 项目 | 下载与放置 |
| --- | --- |
| 海神引擎 | 在 [Haishen 发布页](https://github.com/bt420000-collab/Haishen/releases/tag/v0.1.11) 的 Assets 下载 `haishen.exe`，按发布说明校验 SHA256，放入 `D:\ComfyFlash\engine\Haishen\`。源码 ZIP 不含可直接运行的发布程序。 |
| 显卡与运行库 | 检查 [NVIDIA 驱动](https://www.nvidia.com/Download/index.aspx)、[CUDA 13 的 cuBLAS 与 cuBLASLt](https://developer.nvidia.com/cuda-toolkit-archive)、[Microsoft VC++ x64 运行库](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist)。已有可用组件可复用。 |
| 媒体工具 | 从 [FFmpeg 下载页](https://ffmpeg.org/download.html) 选择 Windows 构建，将含 `ffmpeg.exe` 和 `ffprobe.exe` 的 bin 目录加入 PATH。重新打开终端或 Agent，检查 `ffmpeg -version` 和 `ffprobe -version`。 |
| Python 媒体依赖 | 纯海神使用 Pillow、PyAV、NumPy、psutil。让 Agent 在实际用于登记的 Python 环境中检查，缺少时用该解释器执行 `python -m pip install Pillow av numpy psutil`。 |
| ComfyUI（可选） | 只跑本例的纯海神 t1 可以省略。使用 Legacy 兼容后端或依赖它的图片功能时，按 [ComfyUI 官方指南](https://docs.comfy.org/installation) 准备支持 H3 的环境。 |

### 第一条视频需要哪些模型

从零准备 t1 约需 **39.76 GiB**，共五个模型文件，不含软件和下载缓存。已有同名同版本文件先校验复用。保留文件原名，子目录只放一层。

| 来源 | 需要下载的文件 | 放入模型根目录下 |
| --- | --- | --- |
| [海神正式权重](https://huggingface.co/moe-kill/ComfyFlash-H3-Haishen/tree/main/diffusion_models) | `haishen_fl2va_nvfp4_formal.safetensors`、`haishen_fl2va_base_formal.safetensors` | `diffusion_models/` |
| [H3 文本编码器](https://huggingface.co/ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot/tree/main) | `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors` | `text_encoders/` |
| [H3 视频与音频 VAE](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/vae) | `minimax_h3_video_vae_int8_convrot.safetensors`、`minimax_h3_audio_vae_fp32.safetensors` | `vae/` |

海神两份专用权重合计约 12.03 GiB，按 [SHA256SUMS](https://huggingface.co/moe-kill/ComfyFlash-H3-Haishen/blob/main/SHA256SUMS) 核对。正式权重已合并 Pika，本例无需另下 Pika LoRA。

## 4. 登记与核对

以下是给 Agent 或手动安装用户的核对步骤。选一种方式即可。命令从 ComfyFlash 根目录执行，`python` 指已配好依赖的解释器。

**没有 ComfyUI，使用纯海神。** 在首次登记前，让 Agent 创建 `models/config.json`。已有配置请备份并按需合并，不要覆盖。如果希望保留原来的双引擎配置，可将下例另存成 `models/native.json`，并在每条命令的子命令后加 `--config models/native.json`。

```json
{
  "comfyui_models_path": "D:/H3",
  "tone_backends": {"t1": "haishen"}
}
```

这里的 `comfyui_models_path` 指模型根目录。纯海神配置省略 `comfyui_root`，也不传 `--comfyui-root`。只给模型路径、未声明后端时，首次登记仍可能去查找 ComfyUI。

```powershell
python -B engine/agent.py register --project "D:/CF-Demo"
```

**已有 ComfyUI，需要兼容后端。** 复用实际的 ComfyUI 目录、模型根目录和推理解释器。以下按便携版举例。保留配置中的其他选项，将 `tone_backends` 中的 `t1` 设为 `auto` 可优先尝试海神。

```powershell
python -B engine/agent.py register --project "D:/CF-Demo" --comfyui-root "D:/ComfyUI/ComfyUI" --models-path "D:/H3" --python "D:/ComfyUI/python_embeded/python.exe"
```

只在当前对话使用可以省略 `--project`。Claude Code 项目登记时追加 `--agent claude-code`。其他 Agent 可直接读取登记返回的指南和命令。双引擎登记可能另列传统模型需求，按报告确认，不要把纯海神的五个文件当成全部功能的安装包。

**检查结果。** 让 Agent 使用登记返回的解释器和配置执行 `tone-list`、`tone-info t1`，确认显卡可用、t1 已就绪、文字分支能走海神。登记成功只说明环境检查通过，最终以实际生成和播放为准。

## 5. 生成第一条有声视频

把下面这段需求发给 Agent。它是创作描述，Agent 会依照当前模式的提示词指南整理请求。

> 用 ComfyFlash 的 t1 生成一条约 5 秒的横屏有声视频。傍晚，一只橘猫趴在木窗台上。雨滴敲响玻璃，猫耳朵动了一下，抬头看着水珠滑落。固定近景，室内暖光，窗外冷蓝色。保留雨声，不加音乐。使用 16:9，种子 2026。请先按文字模式查提示词指南，预检确认走海神后再生成。成品放到 D:\CF-Demo\rain-cat.mp4。若走 Legacy，请先停下说明原因。完成后给我成品路径、实际后端和音轨检查结果。

Agent 应先保存请求并用 `play --dry-run` 预检。预检显示 `backend=haishen`、`mode=text` 后再执行正式生成。预检不会生成 MP4。

播放成品，确认猫的动作、雨声和画面都正常。检查交付元数据中的 `backend` 和可能出现的 `backend_fallback`，以最终记录为准。还可以让 Agent 从 `artifact.inspection` 找到联系表、尾帧和音轨报告。媒体推理在本机进行，Agent 客户端仍可能对对话和工具调用计费。

## 6. 继续使用

后续直接把素材路径和创作需求交给 Agent。需要新功能时先让它检查对应的 Tone，缺什么再补什么。

| 想做什么 | 交给 Agent 的素材 | 额外准备 |
| --- | --- | --- |
| t1 首帧或首尾帧生视频 | 一张首帧，或按首帧、尾帧顺序给两张图 | 复用以上权重。首尾帧需要海神支持 |
| t2 参考生视频 | 1–9 张有序参考图，可附参考视频 | 在同一海神仓库补齐 ref2va 的 base 和 nvfp4 两份权重 |
| t3 文生图、t4 图片编辑 | 文字，或主图加编辑要求 | 检查 ComfyUI 和 [H3 图片模型](https://huggingface.co/Comfy-Org/MiniMax-H3-Image) |
| t7 视频 2× 超分 | 本地源视频 | 按 [RelayVSR](https://huggingface.co/Comfy-Org/RelayVSR) 目录补齐模型，检查所选后端是否具备运行组件 |
| t8 动作迁移 | 参考图和动作视频 | 按实际配方取海神仓库 tara_pika 或 tara_dmd 的 base 和 nvfp4，先检查引擎能力 |

## 7. 遇到问题时

- **找不到海神或缺 DLL**　确认程序路径和 CUDA 13、VC++ x64 运行库。已安装在别处，可让 Agent 将 `COMFYFLASH_HAISHEN_EXE` 指向实际的 exe。
- **下载后仍报缺模型**　检查模型根目录是否误指向了 `diffusion_models` 子目录，文件是否多套了一层文件夹，或被浏览器加上了 `(1)`。重新核对文件大小与哈希。
- **已登记但后端是 comfy**　这是 Legacy 路径。让 Agent 查看 t1 模型状态、引擎能力和回退原因，确保登记、预检和正式执行用了同一份配置。
- **预检通过但生成失败**　保留错误信息和 `run_id`，请 Agent 检查显存、内存和磁盘空间。可先缩短时长或按当前分支支持的规格减小画面，再重新预检。
