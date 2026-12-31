"""Offline compatibility check using the installed MaaCore and its own samples."""
from __future__ import annotations

import ctypes
import json
import math
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict

from .inference import prepare_inference
from .models import InferenceConfig


class OcrRequest(InferenceConfig):
    model_config = ConfigDict(extra="forbid", strict=True)
    client: Literal["Official", "Bilibili", "YoStarEN", "YoStarJP", "YoStarKR", "txwy"] = "Official"


class OcrUnavailable(Exception):
    pass


def _require(condition):
    if not condition:
        raise OcrUnavailable("内置 OCR 样例不完整或格式不受支持，请核对核心与资源版本。")


def _cases(resource: Path, client: str) -> list[dict]:
    folder = resource / "ocr_compat"
    manifest = folder / "cases.json"
    _require(folder.resolve().parent == resource.resolve() and not folder.is_symlink())
    _require(manifest.is_file() and not manifest.is_symlink() and manifest.stat().st_size <= 256 * 1024)
    doc = json.loads(manifest.read_bytes())
    _require(isinstance(doc, dict) and doc.get("version") in (1, 2))
    items = doc.get("cases")
    _require(isinstance(items, list) and 0 < len(items) <= 128)
    selected = {}
    for case in items:
        _require(isinstance(case, dict))
        clients = case.get("clients", [])
        _require(isinstance(clients, list) and all(isinstance(c, str) for c in clients))
        if clients and not {client.lower(), "all"}.intersection(c.lower() for c in clients):
            continue
        key, name = case.get("id"), case.get("image")
        _require(isinstance(key, str) and re.fullmatch(r"[\w.-]{1,80}", key) and key not in selected)
        _require(isinstance(name, str) and re.fullmatch(r"ocr_compat/[\w.-]+\.png", name))
        image = resource / name
        _require(image.is_file() and not image.is_symlink() and 0 < image.stat().st_size <= 16 * 1024**2)
        _require(all(type(case.get(field, False)) is bool for field in ("use_char_model", "without_det")))
        if "roi" in case:
            roi = case["roi"]
            _require(isinstance(roi, list) and len(roi) == 4 and all(type(n) is int and 0 <= n <= 65535 for n in roi))
        expected, score = case.get("expected_texts"), case.get("min_score", .8)
        _require(isinstance(expected, list) and len(expected) <= 64
                 and all(isinstance(t, str) and len(t) <= 512 for t in expected))
        _require(type(score) in (int, float) and 0 <= score <= 1)
        selected[key] = case
    _require(selected)
    return list(selected.values())


def _request(resource: Path, cases: list[dict], client: str) -> bytes:
    fields = ("id", "image", "roi", "use_char_model", "without_det")
    request = {"resource_dir": str(resource.resolve()),
               "cases": [{k: c[k] for k in fields if k in c} for c in cases]}
    if client not in ("Official", "Bilibili"):
        request["global_client"] = client
    return json.dumps(request, ensure_ascii=False).encode()


def _backend(value):
    return {"cpu": "CPU", "ncnn_cpu": "CPU (NCNN)", "webgpu": "WebGPU"}.get(str(value).lower(), "未知")


def _evaluate(case: dict, detail: dict) -> dict:
    raw = detail.get("results")
    valid = isinstance(raw, list) and len(raw) <= 64 and all(
        isinstance(line, dict) and isinstance(line.get("text"), str) and len(line["text"]) <= 512
        and type(line.get("score")) in (int, float) and math.isfinite(line["score"]) for line in raw)
    expected, threshold = case["expected_texts"], case.get("min_score", .8)
    actual = [line["text"] for line in raw] if valid else []
    minimum = min((line["score"] for line in raw), default=None) if valid else None
    reason = ""
    if not valid or detail.get("ok") is not True:
        reason = "核心未返回有效识别结果"
    elif len(actual) != len(expected):
        reason = "行数不符"
    elif any("".join(a.split()) != "".join(b.split()) for a, b in zip(actual, expected)):
        reason = "文字或顺序不符"
    elif minimum is not None and minimum < threshold:
        reason = "置信度不足"
    elapsed = detail.get("elapsed_ms")
    return {"id": case["id"], "passed": not reason, "reason": reason, "minimum": minimum,
            "threshold": threshold, "backend": _backend(detail.get("active_backend")),
            "fallback": detail.get("fell_back_to_cpu") is True,
            "ms": elapsed if type(elapsed) is int and elapsed >= 0 else None,
            "expected": expected, "actual": actual}


def _run(core: Path, work: Path, config: OcrRequest) -> dict:
    resource = core / "resource"
    cases = _cases(resource, config.client)
    opts = InferenceConfig(backend=config.backend, device=config.device)
    lib = prepare_inference(core, opts, work)
    if lib is None:
        lib = ctypes.CDLL(str(core / "libMaaCore.so"))
        lib.AsstSetUserDir.argtypes = [ctypes.c_char_p]
        lib.AsstSetUserDir.restype = ctypes.c_bool
        if not lib.AsstSetUserDir(str(work).encode()):
            raise OcrUnavailable("核心无法使用临时自检目录。")
    if not hasattr(lib, "AsstEvalOcr"):
        raise OcrUnavailable("当前核心缺少 AsstEvalOcr，请更新核心后重试。")
    callback_type = ctypes.CFUNCTYPE(None, ctypes.c_int32, ctypes.c_char_p, ctypes.c_void_p)
    items, summaries = [], []
    invalid = False

    @callback_type
    def receive(_msg, data, _arg):
        nonlocal invalid
        try:
            if not data or len(data) > 256 * 1024 or len(items) > len(cases) or len(summaries) > 1:
                invalid = True
                return
            event = json.loads(data)
            if event["what"] == "OcrEvalItem":
                items.append(event["details"])
            elif event["what"] == "OcrEvalSummary":
                summaries.append(event["details"])
        except Exception:
            invalid = True  # Never raise across the native callback.

    lib.AsstEvalOcr.argtypes = [ctypes.c_char_p, callback_type, ctypes.c_void_p]
    lib.AsstEvalOcr.restype = ctypes.c_bool
    ok = lib.AsstEvalOcr(_request(resource, cases, config.client), receive, None)
    if (invalid or len(summaries) != 1 or not isinstance(summaries[0], dict)
            or summaries[0].get("total") != len(cases) or len(items) != len(cases)
            or any(not isinstance(d, dict) or d.get("id") != c["id"] or d.get("index") != i
                   or d.get("total") != len(cases) or type(d.get("fell_back_to_cpu")) is not bool
                   for i, (d, c) in enumerate(zip(items, cases)))):
        raise OcrUnavailable("核心未完成全部自检样例，请检查 OCR 模型与驱动。")
    results = [_evaluate(c, d) for c, d in zip(cases, items)]
    summary = summaries[0]
    models = {key: val for key in ("word_ocr", "char_ocr")
              if isinstance(val := summary.get(key), dict)}
    fallback = any(r["fallback"] for r in results) or any(v.get("fell_back_to_cpu") is True for v in models.values())
    passed = sum(r["passed"] for r in results)
    accurate = bool(ok and summary.get("all_ok") is True and passed == len(results))
    expected = {"auto": "WebGPU", "webgpu": "WebGPU", "cpu": "CPU"}.get(opts.backend)
    allowed = {"CPU", "CPU (NCNN)"} if expected == "CPU" else {expected}
    matches = (all(r["backend"] in allowed for r in results)
               and all(_backend(v.get("active_backend")) in allowed for v in models.values()))
    return {"config": config.model_dump(), "results": results, "passed": passed, "accurate": accurate,
            "fallback": fallback, "ok": accurate and not fallback and (not expected or matches)}


def check_ocr(core: Path, config: OcrRequest) -> dict:
    if platform.system() != "Linux" or not (core / "libMaaCore.so").is_file():
        raise OcrUnavailable("需要正在使用的 Linux 官方核心。")
    with tempfile.TemporaryDirectory(prefix="maa-ocr-") as path:
        output = Path(path) / "result.json"
        try:
            proc = subprocess.run([sys.executable, "-m", "app.ocr_check", str(core.resolve()), path,
                                   config.model_dump_json()], cwd=Path(__file__).resolve().parents[1],
                                  timeout=90, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, check=False)
            if proc.returncode or not output.is_file() or output.stat().st_size > 1024**2:
                raise OcrUnavailable("自检进程异常退出，请检查推理后端、驱动与设备序号。")
            result = json.loads(output.read_bytes())
        except subprocess.TimeoutExpired:
            raise OcrUnavailable("OCR 自检超过 90 秒，已结束自检进程。") from None
        except (OSError, ValueError):
            raise OcrUnavailable("无法启动自检或读取自检结果。") from None
        if "error" in result:
            raise OcrUnavailable(result["error"])
        return result


if __name__ == "__main__":
    directory = Path(sys.argv[2])
    try:
        report = _run(Path(sys.argv[1]), directory, OcrRequest.model_validate_json(sys.argv[3]))
    except OcrUnavailable as exc:
        report = {"error": str(exc)}
    except (KeyError, ValueError, RuntimeError, TypeError, OSError, AttributeError):
        report = {"error": "无法加载自检样例或初始化推理后端，请核对核心、资源和设备。"}
    (directory / "result.json").write_text(json.dumps(report, allow_nan=False), encoding="utf-8")
