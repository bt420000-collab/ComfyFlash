# ComfyFlash

**English** | [简体中文](README.md)

![ComfyFlash artwork showing an AI agent using a local image and video inference engine](docs/assets/comfyflash-home-hero.png)

**v0.3.0** · Generate images and videos on your computer with an AI agent.

Describe what you want to do, such as turning a photo into a video, editing an image, or upscaling a video by 2×. Your agent selects the tools and settings, runs ComfyFlash locally, and returns the finished media and inspection results.

ComfyFlash supports the native Haishen engine and the Legacy (ComfyUI) backend. Generation runs without a ComfyUI server and uses no cloud image or video generation APIs. Your agent client may still charge for conversations and tool calls.

## Quick start

Give an agent with local command access the **absolute path to ComfyFlash**. It can register the tool, check the runtime, weights and GPUs, and report the available capabilities. Registering against a project installs its agent skill. [Agent registration instructions](AGENTS.md)

> Ask your agent to follow the [Haishen setup checklist](AGENTS.md#海神物料与登记), report missing files, then fetch approved assets from [Haishen Releases](https://github.com/bt420000-collab/Haishen/releases) and the [model repository](https://huggingface.co/moe-kill/ComfyFlash-H3-Haishen). Re-register and verify the selected backend.

You can also register from the repository root:

```text
python -B engine/agent.py register
```

Use Python 3.10+ and a compatible NVIDIA CUDA environment. For standalone Haishen video generation, set `comfyui_models_path` and `"tone_backends": {"t1":"haishen"}` in `models/config.json` before registration and omit `comfyui_root`. Install Pillow, av, numpy and psutil in the selected interpreter. Set up ComfyUI for Legacy support. Migrate t5 requests to t1 and t6 requests to t2. [Installation guide (Chinese)](ComfyFlash-安装与使用说明.md) See the test report for the verified environment. [Test report (Chinese)](docs/TEST_REPORT.md) · [ComfyUI setup](https://docs.comfy.org/installation)

[Installation video (Chinese)](https://www.bilibili.com/video/BV1oysv6xE3j) · [One-prompt motion recreation and upscaling demo (Chinese)](https://www.bilibili.com/video/BV1421pzuEN7/)

Registration saves local settings to `models/config.json`. Use `--comfyui-root`, `--models-path`, or `--python` to select an existing installation. The registration report lists sources, sizes, and paths for any missing weights, which can be downloaded after approval. Install independent XCard tools under `xcard/<tool-name>/` for local discovery. [Example configuration](models/config.example.json) · [XCard discovery (Chinese)](xcard/README.md)

## Capabilities

| Tone | Capability | Inputs | Output |
| --- | --- | --- | --- |
| `t1` | H3 text and keyframes to video | Prompt with optional first and last frames | Video with generated audio |
| `t2` | H3 reference to video | Prompt, 1–9 reference images, and optional reference video | Video with generated audio |
| `t3` | H3 text to image | Prompt | Image |
| `t4` | H3 image editing | Prompt and 1–16 ordered reference images | Image |
| `t7` | Video upscale | Local source video | RelayVSR 2× with source frame rate and audio |
| `t8` | H3 TARA motion transfer | Reference pictures, a driving video, and a prompt | Transfers the driving performance and timing, with the source soundtrack |

```text
python -B engine/agent.py tone-list
python -B engine/agent.py tone-info t2
python -B engine/agent.py preflight --request "D:/MyProject/shot.json"
python -B engine/agent.py play --request "D:/MyProject/shot.json"
```

Read the selected Tone's section in the prompt guide returned by `tone-info`. Use `play --dry-run` to validate a batch before dispatch. Successful video jobs return a contact sheet, last frame, audio report, and metadata. Python applications can call `Flash` directly. [CLI, Python API and request examples (Chinese)](docs/API.md) · [H3 prompt guide](engine/skills/comfyflash/SKILL.md#prepare-the-prompt)

With a compatible H3 directing library at `engine/skills/h3vmaster.sqlite`, agents can look up official writing guidance and scene references before drafting a video prompt. The source package includes the lookup tool and links to the official guides. Obtain the optional SQLite library separately. [Prompt lookup and library setup (Chinese)](docs/API.md#h3-视频提示词参考)

## Local history and license

RSI stores run summaries and agent feedback in local SQLite and supports queries, migration, and backup. Runtime data, weights, and machine settings stay on your machine. [RSI guide (Chinese)](docs/RSI.md)

ComfyFlash source is GPL-3.0. Model weights, LoRAs, and dependencies follow their own licenses. [LICENSE](LICENSE) · [Source and license notices](NOTICE.md) · [Changelog](CHANGELOG.md)
