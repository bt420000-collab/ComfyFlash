# ComfyFlash

**简体中文** | [English](README.en.md)

![ComfyFlash 概念图，展示 Agent 调用本地推理引擎生成图片和视频](docs/assets/comfyflash-home-hero.png)

**v0.3.0** · 让 AI Agent 在你的电脑上生成图片和视频。

你可以用自然语言告诉 Agent 想做什么，比如用一张照片生成视频、修改图片，或将视频的宽和高各放大到原来的两倍。Agent 会选择相应的功能和参数，调用 ComfyFlash 在本机完成任务，并返回成品和检查结果。

ComfyFlash 支持海神原生引擎和 Legacy（ComfyUI）后端。生成时无需启动 ComfyUI 服务，也不会调用云端图片或视频生成 API。Agent 的对话和工具调用仍可能产生费用，具体取决于你使用的客户端。

## 快速开始

把 ComfyFlash 的**本地绝对路径**交给有本机命令权限的 Agent。它会按登记说明检查环境、模型和 GPU，回报已就绪的能力。指定项目时会安装该项目的 Agent 技能。完成后，适用任务可默认调用 ComfyFlash。[Agent 登记说明](AGENTS.md)

> 可直接告诉 Agent「请按 [海神物料与登记](AGENTS.md#海神物料与登记) 检查本机，列出缺项，确认后从[海神发布页](https://github.com/bt420000-collab/Haishen/releases)和[模型仓库](https://huggingface.co/moe-kill/ComfyFlash-H3-Haishen)补齐所需文件，重新登记并核实实际后端。」

也可以从仓库根目录手动登记：

```text
python -B engine/agent.py register
```

使用 Python 3.10+ 和兼容的 NVIDIA CUDA 环境。纯海神可独立运行视频任务，首次登记前请按[安装与使用说明](ComfyFlash-安装与使用说明.md)指定模型目录和后端。需要 Legacy 时再配置 ComfyUI。旧版 t5 和 t6 请求请分别迁移到 t1 和 t2，详见[变更记录](CHANGELOG.md)。测试环境与硬件记录见[实测报告](docs/TEST_REPORT.md)。[ComfyUI 安装指南](https://docs.comfy.org/installation)

[安装视频（哔哩哔哩）](https://www.bilibili.com/video/BV1oysv6xE3j) · [一句话复刻和超清示例](https://www.bilibili.com/video/BV1421pzuEN7/)

登记成功后，本机设置写入 `models/config.json`。可用 `--comfyui-root`、`--models-path`、`--python` 指定已有安装。缺权重时，登记报告给出下载来源、大小和目标路径，得到用户确认后才下载。独立的 XCard 工具可放在 `xcard/<工具名>/` 下供 Agent 发现。[配置示例](models/config.example.json) · [XCard 接口](xcard/README.md)

## 生成能力

| Tone | 功能 | 输入 | 输出 |
| --- | --- | --- | --- |
| `t1` | H3 文字与关键帧生视频 | 提示词、可选首帧和尾帧 | 带模型同期声的视频 |
| `t2` | H3 参考生视频 | 提示词、1–9 张参考图，可选一段参考视频 | 带模型同期声的视频 |
| `t3` | H3 文生图 | 提示词 | 图片 |
| `t4` | H3 图片编辑 | 提示词、1–16 张有序参考图 | 图片 |
| `t7` | 视频超分 | 本地源视频 | RelayVSR 2×，保留源帧率和音轨 |
| `t8` | H3 TARA 动作迁移 | 参考图、动作视频、提示词 | 按动作视频的表演和时序生成，沿用源音轨 |

```text
python -B engine/agent.py tone-list
python -B engine/agent.py tone-info t2
python -B engine/agent.py preflight --request "D:/MyProject/shot.json"
python -B engine/agent.py play --request "D:/MyProject/shot.json"
```

首次使用一种 Tone 时，打开 `tone-info` 返回的提示词指南并按该模式制作请求。运行多个请求时，可用 `play --dry-run` 预检整批。视频成功后会交付联系表、尾帧、音轨报告和元数据。Python 应用也可直接调用 `Flash`。[CLI、Python 与请求示例](docs/API.md) · [H3 提示词指南](engine/skills/comfyflash/SKILL.md#prepare-the-prompt)

配置本地 H3 导演数据集后，Agent 写视频提示词前会按场景查找官方写作指南和镜头参考。将另行取得的兼容 SQLite 库放在 `engine/skills/h3vmaster.sqlite`。源码下载包提供查库工具和官方指南链接。[数据集与调用说明](docs/API.md#h3-视频提示词参考)

## 运行记录与许可

本地 RSI 记录运行摘要和 Agent 点评，支持迁移、查询与备份。运行记录、模型和机器配置保存在本地。[RSI 使用和维护说明](docs/RSI.md)

ComfyFlash 源码采用 GPL-3.0。模型、LoRA 和依赖遵循各自许可。[LICENSE](LICENSE) · [来源与许可](NOTICE.md) · [版本记录](CHANGELOG.md)
