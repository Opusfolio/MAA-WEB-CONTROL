from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import subprocess
from pathlib import Path
from threading import Lock
from typing import Any

from .models import InferenceConfig
from .storage import _replace_with_retry


_APPLIED: dict[str, InferenceConfig] = {}
_CONFIG_ERRORS: dict[str, str] = {}
_LOCK = Lock()
CPU_OPTION = 1
GPU_OPTION = 2


def inference_devices() -> dict:
    """The order of system Vulkan adapters need not match Dawn's high-performance order."""
    devices = []
    if platform.system() != "Linux":
        return {"devices": [], "source": "unsupported"}
    try:
        result = subprocess.run(["/usr/bin/vulkaninfo", "--summary"], timeout=6, check=False,
                                env={**os.environ, "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            for block in re.split(r"(?m)^\s*GPU\d+:\s*$", result.stdout.decode("utf-8", "replace"))[1:33]:
                name = re.search(r"(?m)^[ \t]*deviceName[ \t]*=[ \t]*([^\r\n]{1,160})", block)
                if name:
                    software = bool(re.search(r"deviceType\s*=\s*(?:VK_)?PHYSICAL_DEVICE_TYPE_CPU\b", block))
                    devices.append({"name": name[1].strip(), "software": software})
    except (OSError, subprocess.TimeoutExpired):
        pass
    if devices:
        return {"devices": devices, "source": "vulkan"}
    # Without vulkan-tools only list render nodes. Absence is not proof of no GPU.
    for node in sorted(Path("/dev/dri").glob("renderD*"))[:32]:
        if re.fullmatch(r"renderD\d+", node.name):
            devices.append({"name": node.name, "accessible": os.access(node, os.R_OK | os.W_OK)})
    return {"devices": devices, "source": "drm" if devices else "unknown"}


def read_inference_config(root: Path) -> InferenceConfig:
    path = root / "data" / "inference.json"
    _CONFIG_ERRORS.pop(str(root.resolve()), None)
    if not path.exists():
        return InferenceConfig()
    try:
        return InferenceConfig.model_validate_json(path.read_text(encoding="utf-8"), context={"from_disk": True})
    except (OSError, ValueError):
        _CONFIG_ERRORS[str(root.resolve())] = "推理配置无法读取，已保留原文件并使用核心默认配置。"
        return InferenceConfig()


def inference_config_error(root: Path) -> str:
    return _CONFIG_ERRORS.get(str(root.resolve()), "")


def save_inference_config(root: Path, config: InferenceConfig) -> None:
    path = root / "data" / "inference.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config.model_dump(), indent=2) + "\n", encoding="utf-8")
    _replace_with_retry(tmp, path)


def prepare_inference(core_dir: Path, config: InferenceConfig, user_dir: Path) -> Any:
    """只加载动态库，在官方 Python wrapper 的首个 AsstLoadResource 之前设静态选项。"""
    key = str(core_dir.resolve())
    user_dir.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        if key in _APPLIED:
            if _APPLIED[key] != config:
                raise RuntimeError("推理设置已变更，请重启服务后生效。")
            return None
        library = None
        if config.backend != "default":
            system = platform.system()
            filename = {"Windows": "MaaCore.dll", "Linux": "libMaaCore.so", "Darwin": "libMaaCore.dylib"}.get(system)
            if filename is None:
                raise RuntimeError("当前操作系统不受支持")
            if system == "Windows":
                with os.add_dll_directory(key):
                    library = ctypes.WinDLL(str(core_dir / filename))
            else:
                library = ctypes.CDLL(str(core_dir / filename))
            user_setter = library.AsstSetUserDir
            user_setter.argtypes = [ctypes.c_char_p]
            user_setter.restype = ctypes.c_bool
            if not user_setter(str(user_dir.resolve()).encode("utf-8")):
                raise RuntimeError("MaaCore 拒绝设置用户目录。")
            setter = library.AsstSetStaticOption
            setter.argtypes = [ctypes.c_int, ctypes.c_char_p]
            setter.restype = ctypes.c_bool
            backend = config.backend
            value = "" if backend == "cpu" else str(config.device) if backend == "auto" else f"{backend}:{config.device}"
            if not setter(CPU_OPTION if backend == "cpu" else GPU_OPTION, value.encode()):
                raise RuntimeError("MaaCore 拒绝推理设置，请检查驱动和后端支持，未静默切换后端。")
        _APPLIED[key] = config.model_copy(deep=True)
        return library
