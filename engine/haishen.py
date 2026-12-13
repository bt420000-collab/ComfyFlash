"""Haishen 原生推理后端 —— Comfy Flash 的 Tone 通过它调用独立引擎。

分工：Comfy Flash 负责请求、模型资产、调度、进度显示与媒体交付；Haishen 只负责推理。
这里不新增 HTTP 服务、不重复实现调度器、不引用 ComfyUI 节点：

* 每张卡按需启动一个常驻 Worker（``haishen.exe worker``），连续多个镜头复用同一个进程；
* 任务通过文件队列提交，终态读 ``<out>.result.json``，进度来自任务 trace；
* 取消写控制文件；失败带引擎原文返回，不做「换后端再生成一次」的回退；
* 引擎写出的 MP4 直接交给 Comfy Flash 的交付路径，不把整片解码成 float32 张量；
* 传统 Tone 与海神 Tone 切换时由这里交接显卡：海神任务开始前释放本进程里的模型，
  传统任务开始前停掉这张卡上驻留的 Worker。

模型权重不放在引擎目录里：路径全部来自 Comfy Flash 的模型配置（``run._path(role)``）。
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from weakref import WeakSet

from . import artifact
from .setup_checks import nvidia_inventory

LOGGER = logging.getLogger(__name__)

ENGINE_DIR = Path(__file__).resolve().parent / "Haishen"
EXE_NAME = "haishen.exe"

#: 引擎固定六步采样；Fast 档只是把稀疏注意力的起点从第 2 步提前到第 1 步。
STEPS = 6
SPARSE_START_FRACTION = {"balanced": 0.2, "fast": 0.16}

#: 已验证的生产口径（docs/production.md）：一致模式是引擎默认，不带标志。
ATTENTION = "int8fp8"
SPARSE = "sol"
DEFAULT_POLICY = "eco"

_LOCK = threading.RLock()
_WORKERS: dict[int, "Worker"] = {}
_RELAY_WORKERS: dict[int, "RelayWorker"] = {}
_DESCRIBED: dict[tuple, dict] = {}
_JOB_COUNTER = 0


class HaishenError(Exception):
    """引擎侧失败。code 会进入 Comfy Flash 结果的 error.code。"""

    def __init__(self, message, *, code="HAISHEN_FAILED", detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


# ------------------------------------------------------------------ 引擎与环境
def engine_path(cfg=None) -> Path:
    override = os.getenv("COMFYFLASH_HAISHEN_EXE")
    path = Path(override).expanduser() if override else ENGINE_DIR / EXE_NAME
    if not path.is_file():
        raise HaishenError(
            f"找不到 Haishen 引擎：{path}。把正式发布版部署到 {ENGINE_DIR}，或用 COMFYFLASH_HAISHEN_EXE 指向它。",
            code="HAISHEN_MISSING",
        )
    return path


def card_index(cfg) -> int:
    """本进程绑定的物理卡序号。Agent 给子进程设了 CUDA_VISIBLE_DEVICES 时以它为准。"""
    device = str((cfg or {}).get("device", "cuda:0"))
    if not device.startswith("cuda:") or not device[5:].isdigit():
        raise HaishenError("海神需要配置 CUDA 设备 cuda:N", code="HAISHEN_DEVICE")
    index = int(device[5:])
    visible = os.getenv("CUDA_VISIBLE_DEVICES")
    if visible is None:
        return index
    cards = [token.strip() for token in visible.split(",")]
    ordinal = 0 if len(cards) == 1 else index
    if ordinal < len(cards):
        token = cards[ordinal]
        if token.isdigit():
            return int(token)
        if token.lower().startswith("gpu-"):
            for gpu in nvidia_inventory():
                if gpu["uuid"].lower().startswith(token.lower()):
                    return gpu["index"]
    raise HaishenError(f"{device} 无法匹配 CUDA_VISIBLE_DEVICES", code="HAISHEN_DEVICE")


def models_root(cfg) -> Path:
    """引擎只从 --models 目录取资产；配置把某一类资产指到别处时明确拒绝，而不是悄悄换资产。"""
    root = Path(str(cfg.get("comfyui_models_path") or Path(cfg["comfyui_root"]) / "models")).expanduser()
    for kind, configured in (cfg.get("_dirs") or {}).items():
        if Path(str(configured)).resolve() != (root / kind).resolve():
            raise HaishenError(
                f"Haishen 只从 --models 目录取资产，但配置把 {kind} 指到了 {configured}；"
                f"请把它放回 {root / kind} 或改用 model_dirs 之外的目录整体。",
                code="HAISHEN_ASSETS",
            )
    return root


def policy(cfg) -> str:
    return str((cfg.get("haishen") or {}).get("policy") or DEFAULT_POLICY)


def budget_gib(cfg) -> int:
    value = (cfg.get("haishen") or {}).get("budget_gib", 14)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 256:
        raise HaishenError("haishen.budget_gib 必须是 1 到 256 的整数", code="BAD_PARAM")
    return value


def _engine_env() -> dict:
    """引擎按物理序号选卡，所以不能继承 Agent 给本进程设的 CUDA_VISIBLE_DEVICES。"""
    env = dict(os.environ)
    env.pop("CUDA_VISIBLE_DEVICES", None)
    return env


def _run_engine(args, timeout=15) -> str:
    try:
        done = subprocess.run([str(a) for a in args], env=_engine_env(), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HaishenError(f"无法运行 Haishen 引擎：{error}", code="HAISHEN_MISSING") from error
    if done.returncode != 0:
        raise HaishenError("Haishen 引擎返回失败：{}".format((done.stderr or done.stdout).strip()[-800:]),
                           code="HAISHEN_FAILED")
    return done.stdout.strip()


def _physical_device(pci_bus_id):
    """Bind identity to the engine's PCI bus, independently of CUDA/NVML ordering."""
    def normalized(value):
        try:
            domain, bus, slot_function = str(value).strip().split(":")
            slot, function = slot_function.split(".")
            return tuple(int(part, 16) for part in (domain, bus, slot, function))
        except (TypeError, ValueError):
            return None
    wanted = normalized(pci_bus_id)
    if wanted is None:
        return {}
    try:
        result = subprocess.run(["nvidia-smi", "--query-gpu=pci.bus_id,uuid,driver_version",
                                 "--format=csv,noheader,nounits"], check=True, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=8)
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) == 3 and normalized(parts[0]) == wanted:
                return {"uuid": parts[1], "driver_version": parts[2]}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {}


def describe(cfg, *, device=None) -> dict:
    """部署在位的引擎是什么、能做什么。供 tone_info 与交付元数据使用，按进程缓存。"""
    exe = engine_path(cfg)
    device = card_index(cfg) if device is None else device
    key = (str(exe), device, policy(cfg), budget_gib(cfg))
    with _LOCK:
        if key in _DESCRIBED:
            return _DESCRIBED[key]
    build = _run_engine([exe, "--version", "--verbose"])
    try:
        caps = json.loads(_run_engine([exe, "capabilities", "--device", device, "--policy", policy(cfg), "--budget-gib", budget_gib(cfg)]))
    except ValueError as exc:
        raise HaishenError("海神能力查询未返回有效 JSON", code="HAISHEN_FAILED") from exc
    if not isinstance(caps, dict):
        raise HaishenError("海神能力查询未返回对象", code="HAISHEN_FAILED")
    info = {
        "name": "haishen",
        "path": str(exe),
        "version": caps.get("version"),
        "build": build,
        "capabilities": caps.get("capabilities"),
        "relayvsr": caps.get("relayvsr"),
        "limits": caps.get("limits"),
        "sampling": caps.get("sampling"),
        "output": caps.get("output"),
        "policy": caps.get("policy"),
        "budget_gib": budget_gib(cfg),
        "planned_cuda_limit_bytes": caps.get("planned_cuda_limit_bytes"),
        "device": {k: (caps.get("device") or {}).get(k) for k in (
            "index", "name", "pci_bus_id", "compute_capability", "total_bytes", "free_bytes",
        )},
    }
    info["device"].update(_physical_device(info["device"].get("pci_bus_id")))
    with _LOCK:
        _DESCRIBED[key] = info
    return info


def check_capability(cfg, capability):
    models_root(cfg)
    info = describe(cfg)
    if capability not in (info.get("capabilities") or []):
        raise HaishenError(f"Haishen {info.get('version')} 不提供 {capability}", code="HAISHEN_CAPABILITY")
    return info


def validate_request(cfg, capability, req):
    info = check_capability(cfg, capability)
    if capability == "relayvsr_x2":
        supports = info.get("relayvsr") or {}
        maximum = supports.get("max_output_dimension", 0)
        width, height = req["width"], req["height"]
        count = req.get("aligned_frame_count")
        size = width * height * 3 * (count or 1)
        if max(width, height) > maximum or size > supports.get("max_output_rgb_bytes", 0):
            raise HaishenError("源片 2× 输出超出原生 RelayVSR 的画布或 RGB 容量", code="HAISHEN_LIMIT")
        if (req.get("source_audio_stream_count") or 0) > 1 or (req.get("source_audio_channels") or 0) > 2:
            raise HaishenError("原生 RelayVSR 支持一条单声道或立体声音轨", code="HAISHEN_LIMIT")
        if req.get("source_attached_picture") or req.get("source_component_bits", 8) > 8 or req.get("source_hdr_transfer"):
            raise HaishenError("原生 RelayVSR 需要首视频流为 8 位 SDR 画面", code="HAISHEN_LIMIT")
        rate = req.get("source_audio_sample_rate")
        if rate and rate not in supports.get("aac_sample_rates", ()):
            raise HaishenError("原生 RelayVSR 无法为该源音频采样率编码 AAC", code="HAISHEN_LIMIT")
        ratio = req.get("source_rate_ratio")
        if Path(req["output"]).suffix.lower() == ".mkv" and ratio and ratio not in supports.get("mkv_frame_rates", ()):
            raise HaishenError("原生 RelayVSR 无法在 MKV 中保持该分数帧率，可使用 MP4 或 MOV", code="HAISHEN_LIMIT")
        return info
    tara_sampling = {"tara_pika": (6, 1.0, "lcm", "pika"), "tara_dmd": (8, 1.0, "euler", "simple")}
    if capability in tara_sampling:
        params = req.get("advanced") or {}
        actual = tuple(params.get(key) for key in ("steps", "cfg", "sampler", "scheduler"))
        if actual != tara_sampling[capability]:
            raise HaishenError("请求的采样参数与原生 TARA 配方不匹配", code="HAISHEN_SAMPLING")
    _check_limits(req, info.get("limits") or {})
    return info


# ------------------------------------------------------------------ Worker
class Worker:
    """一张卡上的常驻引擎进程：读队列、渲染、写结果。"""

    def __init__(self, device, recipe, exe, models, options, root):
        self.device = device
        self.recipe = recipe
        self.exe = exe
        self.models = models
        self.options = options
        self.dir = Path(root) / f"w{int(time.time() * 1000)}"
        self.queue = self.dir / "queue.jsonl"
        self.control = self.dir / "control"
        self.log = self.dir / "worker.jsonl"
        self.console = self.dir / "console.log"
        self.process: subprocess.Popen | None = None
        self._job = None
        self.started_at = 0.0

    def start(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.control.mkdir(exist_ok=True)
        self.queue.write_text("", encoding="utf-8")
        args = [str(self.exe), "worker", "--models", str(self.models), "--jobs", str(self.queue),
                "--control", str(self.control), "--log", str(self.log), "--device", str(self.device),
                "--watch", *[str(option) for option in self.options]]
        handle = self.console.open("ab")
        try:
            self.process = subprocess.Popen(args, env=_engine_env(), stdin=subprocess.DEVNULL,
                                            stdout=handle, stderr=subprocess.STDOUT, cwd=str(self.dir))
            if os.name == "nt":
                from ._windows_job import WorkerJob
                self._job = WorkerJob(self.process.pid)
        except OSError as error:
            if self.process is not None and self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=30)
            code = "HAISHEN_MISSING" if self.process is None else "HAISHEN_FAILED"
            raise HaishenError(f"无法启动 Haishen Worker：{error}", code=code) from error
        finally:
            handle.close()
        self.started_at = time.time()
        LOGGER.info("haishen worker started on card %s (%s), pid %s", self.device, self.recipe,
                    self.process.pid)

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def console_tail(self, limit=2000) -> str:
        try:
            return self.console.read_text(encoding="utf-8", errors="replace")[-limit:]
        except OSError:
            return ""

    def stop(self, timeout=180):
        if self.process is None:
            return
        try:
            if self.process.poll() is None:
                try:
                    append_control(self.control / "stop", "stop")
                    self.process.wait(timeout=timeout)
                except (OSError, subprocess.TimeoutExpired):
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                        self.process.wait(timeout=30)
        finally:
            if self._job is not None:
                self._job.close()
                self._job = None
        LOGGER.info("haishen worker on card %s stopped", self.device)

    def append_control(self, name, line):
        append_control(self.control / name, line)


def append_control(path: Path, line: str):
    """控制文件按「读全量 → 改 → 原子替换」写入，追加一行不会破坏已有内容。"""
    existing = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    if line in existing:
        return
    existing.append(line)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(existing) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _scratch_root(cfg, device) -> Path:
    base = Path((cfg.get("haishen") or {}).get("scratch") or Path(tempfile.gettempdir()) / "comfyflash-haishen")
    return base / f"card{device}-{os.getpid()}"


def _ensure_worker(cfg, device, recipe, exe, models, options):
    """连续镜头复用同一个 Worker；配方或进程变了才换。返回 (worker, 是否复用)。"""
    root = _scratch_root(cfg, device)
    with _LOCK:
        if relay := _RELAY_WORKERS.pop(device, None):
            relay.stop()
        current = _WORKERS.get(device)
        if (current is not None and current.alive()
                and (current.recipe, current.exe, current.models, current.options) == (recipe, exe, models, options)):
            return current, True
        if current is not None:
            current.stop()
            _WORKERS.pop(device, None)
        worker = Worker(device, recipe, exe, models, options, root)
        worker.start()
        _WORKERS[device] = worker
        return worker, False


def release_card(engine):
    """把卡交还给传统路径：这张卡上不能留着驻留的 Haishen Worker。"""
    with _LOCK:
        if not (_WORKERS or _RELAY_WORKERS) or engine._cfg.get("device") == "cpu":
            return
        device = card_index(engine._cfg)
        for pool in (_WORKERS, _RELAY_WORKERS):
            if worker := pool.pop(device, None):
                worker.stop()


def prepare_card(engine):
    """把卡交给原生 Worker：本进程里不能留着占显存的模型。"""
    runtime = engine._rt
    if runtime is not None:
        try:
            runtime.offload_all()
        except Exception:  # 释放失败不应该拦住任务，引擎自己会按预算规划
            LOGGER.warning("could not offload ComfyUI models before a Haishen run", exc_info=True)
    engine._cache.clear()
    engine._tick.clear()


def stop_all():
    with _LOCK:
        workers = [*_WORKERS.values(), *_RELAY_WORKERS.values()]
        _WORKERS.clear()
        _RELAY_WORKERS.clear()
    for worker in workers:
        try:
            worker.stop()
        except Exception:
            LOGGER.warning("could not stop a Haishen worker", exc_info=True)


atexit.register(stop_all)


class RelayWorker:
    """One per-card RelayVSR context and a serial request/receipt pipe."""

    def __init__(self, exe, key):
        self.key = key
        self.sessions = WeakSet()
        self.responses = queue.SimpleQueue()
        self.log = tempfile.TemporaryFile()
        self.job = None
        try:
            self.process = subprocess.Popen([exe, "relayvsr-worker"], env=_engine_env(),
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if os.name == "nt":
                from ._windows_job import WorkerJob
                self.job = WorkerJob(self.process.pid)
        except OSError:
            if getattr(self, "process", None):
                self.process.kill()
                self.process.wait()
            self.log.close()
            raise
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                if line.startswith(b"relayvsr-receipt "):
                    self.responses.put(line.removeprefix(b"relayvsr-receipt "))
        finally:
            self.responses.put(None)

    def execute(self, args, timeout):
        self.process.stdin.write(json.dumps(args).encode("utf-8") + b"\n")
        self.process.stdin.flush()
        try:
            response = self.responses.get(timeout=timeout)
        except queue.Empty as error:
            raise HaishenError(f"RelayVSR 超过 {timeout:.0f} 秒", code="HAISHEN_TIMEOUT") from error
        if response is None:
            self.log.seek(0, os.SEEK_END)
            self.log.seek(max(0, self.log.tell() - 2500))
            raise HaishenError("RelayVSR 进程退出：" + self.log.read().decode("utf-8", "replace"))
        receipt = json.loads(response)
        if not receipt["ok"]:
            raise HaishenError(f"RelayVSR 运行失败：{receipt['error']}")
        return receipt["record"]

    def stop(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if self.job:
                self.job.close()
            else:
                self.process.kill()
            self.process.wait(timeout=30)
        finally:
            if self.job:
                self.job.close()
        self.reader.join(timeout=2)
        self.process.stdout.close()
        self.log.close()


def _relay_worker(run, info):
    device = info["device"]["index"]
    exe = info["path"]
    key = (exe, str(models_root(run.engine._cfg)), info["budget_gib"])
    with _LOCK:
        if h3 := _WORKERS.pop(device, None):
            h3.stop()
        current = _RELAY_WORKERS.get(device)
        if current and current.key == key and current.process.poll() is None:
            current.sessions.add(run.engine)
            return current
        if current:
            _RELAY_WORKERS.pop(device).stop()
        worker = RelayWorker(exe, key)
        worker.sessions.add(run.engine)
        _RELAY_WORKERS[device] = worker
        return worker


def release_relay_session(engine):
    with _LOCK:
        for device, worker in tuple(_RELAY_WORKERS.items()):
            worker.sessions.discard(engine)
            if not worker.sessions:
                _RELAY_WORKERS.pop(device).stop()


# ------------------------------------------------------------------ 进度
class Progress:
    """把任务 trace 变成几行进度，写到真正的 stderr（_play 会把 sys.stderr 重定向走）。"""

    LABELS = {"text_encode": "文本编码", "condition_encode": "条件编码", "video_vae_decode": "视频解码",
              "audio_vae_decode": "音频解码", "media_encode": "封装", "complete": "完成"}

    def __init__(self, tone, job_id):
        self.tone = tone
        self.job_id = job_id
        self.started = time.time()
        self.offset = 0
        self.pending = ""
        self.steps = 0

    def poll(self, trace: Path):
        try:
            with trace.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(self.offset)
                chunk = handle.read()
                self.offset = handle.tell()
        except OSError:
            return
        if not chunk:
            return
        text = self.pending + chunk
        lines = text.split("\n")
        self.pending = lines.pop()
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            name = event.get("event")
            if name == "dit_step":
                self.steps += 1
                steps = (event.get("data") or {}).get("steps") or STEPS
                self.say(f"DiT {self.steps}/{steps}")
            elif name in self.LABELS:
                self.say(self.LABELS[name])

    def say(self, text):
        stream = sys.__stderr__ or sys.stderr
        if stream is None:
            return
        try:
            stream.write(f"[haishen] {self.tone} {self.job_id}: {text}（{time.time() - self.started:.1f}s）\n")
            stream.flush()
        except (OSError, ValueError):
            pass


# ------------------------------------------------------------------ 提交与等待
def _next_job_id(tone) -> str:
    global _JOB_COUNTER
    with _LOCK:
        _JOB_COUNTER += 1
        counter = _JOB_COUNTER
    return f"cf-{tone}-{int(time.time() * 1000)}-{counter}"


def _submit(worker: Worker, line: dict):
    text = json.dumps(line, ensure_ascii=False) + "\n"
    with worker.queue.open("a", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def _read_record(path: Path, job_id: str, out: Path, submitted_at: float):
    """只认本任务的终态记录：提交之前写的旧记录、别的任务的记录都不算。"""
    try:
        stat = path.stat()
    except OSError:
        return None
    if stat.st_mtime < submitted_at:
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if record.get("job") not in (None, "", job_id):
        return None
    if record.get("out") and Path(str(record["out"])) != out:
        return None
    return record


def _wait(worker: Worker, line: dict, submitted_at: float, tone: str, timeout: float):
    out = Path(line["out"])
    # 引擎把输出的扩展名换掉再接后缀：<stem>.result.json / <stem>.jsonl。
    result_path = out.with_suffix(".result.json")
    trace = out.with_suffix(".jsonl")
    progress = Progress(tone, line["id"])
    deadline = time.time() + timeout
    try:
        while True:
            if not worker.alive():
                raise HaishenError(
                    "Haishen Worker 在任务 {} 结束前退出（退出码 {}）".format(line["id"], worker.process.returncode),
                    detail=worker.console_tail(),
                )
            record = _read_record(result_path, line["id"], out, submitted_at)
            if record is not None:
                return record, progress
            progress.poll(trace)
            if time.time() > deadline:
                raise HaishenError(f"Haishen 任务 {line['id']} 超过 {timeout:.0f} 秒仍未结束", code="HAISHEN_TIMEOUT")
            time.sleep(0.25)
    except KeyboardInterrupt:
        worker.append_control("cancel", line["id"])
        acknowledged = None
        until = time.time() + 180
        while time.time() < until:
            acknowledged = _read_record(result_path, line["id"], out, submitted_at)
            if acknowledged is not None:
                break
            time.sleep(0.25)
        raise HaishenError(
            "Haishen 任务 {} 已取消{}".format(
                line["id"], "" if acknowledged else "（引擎尚未确认，卡片可能仍在收尾）"),
            code="HAISHEN_CANCELLED",
        ) from None


# ------------------------------------------------------------------ 交付
def _engine_block(info, worker, job_id, assets, record, conditions, tier, reused):
    sampling = {"steps": STEPS, "attention": ATTENTION, "sparse": SPARSE,
                "sparse_start_fraction": SPARSE_START_FRACTION[tier], "tier": tier,
                "consistent_gemm": True, "policy": info.get("policy")}
    tara = conditions.get("capability")
    if tara in ("tara_pika", "tara_dmd"):
        dmd = tara == "tara_dmd"
        sampling = {"steps": 8 if dmd else 6, "attention": "bf16", "sparse": None,
                    "preset": "dmd" if dmd else "pika", "sampler": "euler" if dmd else "lcm",
                    "scheduler": "simple" if dmd else "pika", "cfg": 1.0,
                    "temporal_version": "native_temporal_v1", "consistent_gemm": True,
                    "policy": info.get("policy")}
    return {
        **info,
        "recipe": worker.recipe,
        "worker_pid": worker.process.pid if worker.process else None,
        "worker_reused": reused,
        "job": record.get("job") or job_id,
        "elapsed_s": record.get("elapsed_s"),
        "sampling": sampling,
        "conditions": conditions,
        "assets": {key: str(value) for key, value in assets.items()},
        "record": record,
    }


def _deliver(run, media: Path, record: dict, worker: Worker, info: dict, conditions: dict, tier: str,
             *, job_id: str, assets: dict, reused: bool):
    frames = int(record.get("frames") or run.frames)
    width = int(record.get("width") or run.width)
    height = int(record.get("height") or run.height)
    rate = run.req["fps"]
    details = run._artifact_details()
    for source, condition in zip(details["provenance"]["inputs"], conditions["inputs"]):
        source["role"] = condition["role"]
    details["engine"] = _engine_block(info, worker, job_id, assets, record, conditions, tier, reused)
    details["runtime"] = {"name": info["name"], "version": info["version"], "device": info["device"]}
    details.update(width=width, height=height, frames=frames, duration=round(frames / rate, 3), fps=rate,
                   requested_duration_s=run.req["requested_duration_s"],
                   requested_frame_count=run.req["requested_frame_count"],
                   aligned_frame_count=run.frames, decoded_frame_count=frames, trimmed_frame_count=0,
                   actual_frame_count=frames, actual_duration_s=frames / rate)
    started = time.perf_counter()
    with run.attempt.measure("delivery"):
        delivered = artifact.deliver_video_file(
            media, run.output, details, fps=rate, count=frames, width=width, height=height,
            audio_required=run.spec["outputs"].get("audio_required", False) or bool(run.req.get("source_audio")),
            inspection_frames=run.req["inspection_frames"], overwrite=run.req["overwrite"],
        )
    elapsed = round(time.perf_counter() - started, 2)
    trace = Path(str(record.get("trace") or media.with_suffix(".jsonl")))
    if trace.is_file():
        # 引擎 trace 是复现与质量比较的证据，跟着成片一起留一份。
        try:
            sidecar = Path(f"{run.output}.haishen.jsonl")
            sidecar.write_bytes(trace.read_bytes())
            delivered["inspection"]["engine_trace"] = str(sidecar)
        except OSError:
            LOGGER.warning("could not copy the Haishen trace beside %s", run.output, exc_info=True)
    run.meta.update(
        width=width, height=height, frames=frames, duration=round(frames / rate, 3), fps=rate,
        timing_s={**delivered["timing_s"], "delivery": elapsed},
        artifact=delivered, validation=delivered["validation"], audio_report=delivered["audio"],
        inspection={**delivered["inspection"], "source": "engine_media_file",
                    "frame_samples": len(delivered["inspection"]["samples"])},
        runtime=details["runtime"], engine=details["engine"],
    )
    return delivered["path"]


def _source_soundtrack(media, source, *, frames, fps, source_audio):
    """Keep native video packets and the source-audio prefix; silent input stays silent."""
    media, source = Path(media), Path(source)
    destination = media.with_name(media.stem + ".source.mp4")
    if destination.exists():
        raise HaishenError(f"源音轨封装目标已存在：{destination}", code="HAISHEN_FAILED")
    duration = frames / fps
    args = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-i", str(media)]
    if source_audio:
        args += ["-i", str(source), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                 "-c:a", "aac", "-b:a", "192k", "-af",
                 f"asetpts=PTS-STARTPTS,apad=whole_dur={duration:.12f},atrim=duration={duration:.12f}"]
    else:
        args += ["-map", "0:v:0", "-c:v", "copy", "-an"]
    args += ["-t", f"{duration:.12f}", "-movflags", "+faststart", str(destination)]
    result = subprocess.run(args, capture_output=True, text=True, env=_engine_env(),
                            timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        destination.unlink(missing_ok=True)
        raise HaishenError("源音轨封装失败：" + result.stderr[-1500:], code="HAISHEN_FAILED")
    return destination


# ------------------------------------------------------------------ Tone 入口
def render_relayvsr(run):
    """Restore source frames without starting ComfyUI or the H3 generation worker."""
    cfg = run.engine._cfg
    info = validate_request(cfg, "relayvsr_x2", run.req)
    reuse = info["relayvsr"].get("worker_reuse", False)
    if not reuse:
        release_card(run.engine)
    device = info["device"]
    run.attempt.device.update({**device, "total_vram_bytes": device.get("total_bytes")})
    args = [info["path"], "relayvsr", "--input", run.video_path, "--models", str(models_root(cfg)),
            "--seed", str(run.seed), "--device", str(device["index"]), "--budget-gib", str(info["budget_gib"]),
            "--detail", str(run.params["detail"]), "--protect-source", str(run.params["protect_source"]).lower()]
    timeout = float((cfg.get("haishen") or {}).get("timeout_s", 7200))
    with tempfile.TemporaryDirectory(prefix="comfyflash-relayvsr-") as tmp:
        output = Path(tmp)/Path(run.output).name
        args += ["--out", str(output)]
        try:
            with run.timed_stage("relayvsr"):
                if reuse:
                    record = _relay_worker(run, info).execute(args[2:], timeout)
                else:
                    if os.name == "nt":
                        from ._windows_job import run_worker
                        result = run_worker(args, env=_engine_env(), timeout=timeout)
                    else:
                        result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", env=_engine_env(), timeout=timeout)
                    if result.returncode:
                        message = (result.stderr or result.stdout)[-2500:]
                        raise HaishenError(f"RelayVSR 运行失败：{message}")
                    record = json.loads(result.stdout)
                frames, width, height = (int(record[key]) for key in ("frames", "width", "height"))
                ratio = [record["fps_num"], record["fps_den"]]
                fps = ratio[0] / ratio[1]
                if ((width, height, fps) != (run.width, run.height, run.req["fps"]) or
                        (run.frames is not None and frames != run.frames) or
                        (run.req.get("source_rate_ratio") and ratio != run.req["source_rate_ratio"]) or
                        bool(record["source_audio"]) != bool(run.req["source_audio"])):
                    raise HaishenError("RelayVSR 成片尺寸、帧数、帧率或音轨与源片规格不符")
        except subprocess.TimeoutExpired as error:
            raise HaishenError(f"RelayVSR 超过 {timeout:.0f} 秒", code="HAISHEN_TIMEOUT") from error
        except (HaishenError, KeyboardInterrupt):
            if reuse:
                release_card(run.engine)
            raise
        except (OSError, ValueError, TypeError, KeyError) as error:
            if reuse:
                release_card(run.engine)
            raise HaishenError(f"RelayVSR 运行回执无效：{error}") from error
        run.frames = frames
        duration = frames / fps
        sampling = {key: run.params[key] for key in ("steps", "cfg", "sampler", "scheduler", "detail", "protect_source")}
        engine = {**info, "recipe": "relayvsr-x2", "worker_reused": record.get("worker_reused", False),
                  "sampling": sampling, "record": record}
        runtime = {"name": info["name"], "version": info["version"], "device": device}
        run.meta.update(width=width, height=height, frames=frames, fps=fps, duration=round(duration, 3),
                        requested_frame_count=frames, aligned_frame_count=frames, requested_duration_s=duration,
                        decoded_frame_count=frames, trimmed_frame_count=0, actual_frame_count=frames,
                        actual_duration_s=duration, upscale_factor=2, sampling=sampling, engine=engine)
        if run.params["protect_source"]:
            run.meta["source_protected_frames"] = record["source_protected_frames"]
        details = {**run._artifact_details(), "runtime": runtime}
        with run.timed_stage("delivery"):
            delivered = artifact.deliver_video_file(output, run.output, details, fps=fps, count=frames, width=width,
                         height=height, audio_required=record["source_audio"],
                         inspection_frames=run.req["inspection_frames"], overwrite=run.req["overwrite"])
        run.meta.update(artifact=delivered, validation=delivered["validation"], audio_report=delivered["audio"],
                        inspection={**delivered["inspection"], "source": "engine_media_file",
                                    "frame_samples": len(delivered["inspection"]["samples"])}, runtime=runtime)
    return delivered["path"]


def render(run, *, first_frame=None, last_frame=None, references=(), reference_video=None,
           motion_transfer=False, reference_image_size="match"):
    """用原生引擎生成纯文本、关键帧或参考图视频。"""
    references = [str(path) for path in references]
    if (first_frame or last_frame) and (references or reference_video):
        raise HaishenError("首尾帧条件与参考图不能同时给出", code="BAD_INPUT")

    cfg = run.engine._cfg
    exe = engine_path(cfg)
    models = models_root(cfg)
    device = card_index(cfg)
    capability = "ref2va" if references or reference_video else "fl2va" if first_frame or last_frame else "t2va"
    # Tone 声明了 dit_base 就是走打包权重（NVFP4）路径：权重已合并 Pika，这条路径不加载 LoRA。
    packed = bool((run.spec.get("models") or {}).get("dit_base"))
    tara = run.spec["haishen_capability"] if motion_transfer else None
    tara_preset = "dmd" if tara == "tara_dmd" else "pika"
    recipe = f"tara-{tara_preset}-nvfp4" if motion_transfer else capability if not packed else f"{capability}-nvfp4"
    tier = str(run.params.get("sampling_tier", "balanced"))
    if tier not in SPARSE_START_FRACTION:
        raise HaishenError(f"未知的采样档位 {tier!r}", code="BAD_PARAM")

    assets = {"text_encoder": run._path("text_encoder")}
    options = ["--attention", ATTENTION, "--sparse", SPARSE, "--policy", policy(cfg),
               "--text-encoder", assets["text_encoder"], "--budget-gib", str(budget_gib(cfg))]
    if motion_transfer:
        options = ["--attention", "bf16", "--policy", policy(cfg),
                   "--text-encoder", assets["text_encoder"], "--budget-gib", str(budget_gib(cfg))]
    if packed:
        assets.update(nvfp4=run._path("diffusion"), dit=run._path("dit_base"))
        options += ["--nvfp4", assets["nvfp4"], "--dit", assets["dit"]]
    else:
        assets.update(dit=run._path("diffusion"), lora=run._path("lora"))
        options += ["--dit", assets["dit"], "--lora", assets["lora"]]

    info = validate_request(cfg, tara or ("ref2va_video" if reference_video else capability), run.req)

    actual_device = info.get("device") or {}
    run.attempt.device.update({key: value for key, value in {
        "index": device, "uuid": actual_device.get("uuid"), "name": actual_device.get("name"),
        "driver_version": actual_device.get("driver_version"),
        "pci_bus_id": actual_device.get("pci_bus_id"), "total_vram_bytes": actual_device.get("total_bytes"),
    }.items() if value is not None})
    worker, reused = _ensure_worker(cfg, device, recipe, exe, models, options)
    job_id = _next_job_id(run.spec["id"])
    out = worker.dir / f"{job_id}.mp4"
    for stale in (out, out.with_suffix(".result.json"), out.with_suffix(".jsonl")):
        if stale.exists():
            stale.unlink()
    line = {
        "id": job_id,
        "prompt": run.prompt,
        "seed": int(run.seed),
        "width": int(run.width),
        "height": int(run.height),
        "frames": int(run.frames),
        "out": str(out),
    }
    if first_frame:
        line["first_frame"] = str(first_frame)
    if last_frame:
        line["last_frame"] = str(last_frame)
    if references:
        line["reference"] = references
    if reference_video:
        line["reference_video"] = str(reference_video)
    if motion_transfer:
        line.update(native_temporal=True, reference_image_size=reference_image_size)
        if tara_preset == "dmd":
            line["tara_preset"] = "dmd"
    if tier != "balanced":
        line["sparse_start_fraction"] = SPARSE_START_FRACTION[tier]
    submitted_at = time.time()

    with run.timed_stage("haishen_render"):
        _submit(worker, line)
        record, _ = _wait(worker, line, submitted_at, run.spec["id"],
                          timeout=float((cfg.get("haishen") or {}).get("timeout_s", 7200)))
    status = record.get("status")
    if status != "done":
        raise HaishenError(
            "Haishen 任务 {} 终态为 {}：{}".format(job_id, status, record.get("error") or record.get("reason") or "未给出原因"),
            code="HAISHEN_CANCELLED" if status == "cancelled" else "HAISHEN_FAILED",
            detail=json.dumps(record, ensure_ascii=False)[:2000],
        )
    if not out.is_file() or out.stat().st_size == 0:
        raise HaishenError(f"Haishen 记录任务 {job_id} 为 done，但没有写出媒体：{out}", code="HAISHEN_FAILED")

    conditions = {
        "capability": capability,
        "inputs": [{"role": role, "path": str(path)} for role, path in
                   _condition_inputs(first_frame, last_frame, references, reference_video)],
    }
    if motion_transfer:
        conditions.update(capability=tara, reference_image_size=reference_image_size)
        conditions["inputs"] = ([{"role": "identity_reference", "path": str(p)} for p in references]
                                + [{"role": "motion_guide", "path": str(reference_video)}])
        with run.timed_stage("source_audio_mux"):
            out = _source_soundtrack(out, reference_video, frames=run.frames, fps=run.req["fps"],
                                     source_audio=run.req.get("source_audio", False))
        run.meta["motion_transfer"] = {"mode": "tara", "reference_frames": run.frames,
            "source_audio": bool(run.req.get("source_audio")), "attention_backend": "native BF16 temporal flash",
            "temporal_version": "native_temporal_v1", "preset": tara_preset}
    return _deliver(run, out, record, worker, info, conditions, tier,
                    job_id=job_id, assets=assets, reused=reused)


def _check_limits(req, limits):
    """引擎自己声明的硬上限：超了在提交前就拒绝，不让它跑到一半才失败。"""
    if not limits:
        return
    for name in ("frames", "width", "height"):
        value, low, high = req[name], f"min_{name}", f"max_{name}"
        if low in limits and value < limits[low]:
            raise HaishenError(f"{name}={value} 低于引擎下限 {limits[low]}", code="BAD_PARAM")
        if high in limits and value > limits[high]:
            raise HaishenError(f"{name}={value} 超过引擎上限 {limits[high]}", code="BAD_PARAM")
    width, height = req["width"], req["height"]
    if "max_pixels" in limits and width * height > limits["max_pixels"]:
        raise HaishenError(f"画布 {width}x{height} 超过引擎面积上限 {limits['max_pixels']}", code="BAD_PARAM")


def _condition_inputs(first_frame, last_frame, references, reference_video=None):
    if references or reference_video:
        items = [("reference_image", path) for path in references]
        if reference_video:
            items.append(("reference_video", str(reference_video)))
        return items
    items = []
    if first_frame:
        items.append(("first_frame", first_frame))
    if last_frame:
        items.append(("last_frame", last_frame))
    return items
