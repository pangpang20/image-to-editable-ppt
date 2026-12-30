from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MODEL_ENV_VARS = ("SAM2_MODEL", "LAMA_MODEL", "GROUNDING_DINO_MODEL")
META = {
    "source": "DSY-Xueai/image2editable",
    "version": "v0.2.0",
    "commit": "1a2ee66f99a534de2a88bb44d9358154748045ce",
    "license": "MIT",
    "interface": {
        "describe": "adapter.py --describe --json-out",
        "probe": "adapter.py probe --json-out",
        "convert": "adapter.py convert --images <paths...> --output <pptx> --json-out",
    },
    "engines": ["upstream", "fallback"],
}


def probe_models() -> dict[str, Any]:
    models: dict[str, Any] = {}
    missing: list[str] = []
    for variable in MODEL_ENV_VARS:
        raw = (os.environ.get(variable) or "").strip()
        exists = bool(raw) and Path(raw).exists()
        models[variable] = {"env_set": bool(raw), "path": raw, "exists": exists}
        if not exists:
            missing.append(variable)
    return {"models": models, "missing": missing}


def probe_upstream() -> dict[str, Any]:
    reasons: list[str] = []
    if not (HERE / "image2editable" / "cli.py").is_file():
        reasons.append("upstream_source_missing")
    if importlib.util.find_spec("pptx") is None:
        reasons.append("python_pptx_missing")
    if importlib.util.find_spec("torch") is None:
        reasons.append("torch_missing")
    has_ocr = bool(shutil.which("tesseract")) or importlib.util.find_spec("paddleocr") is not None
    if not has_ocr:
        reasons.append("ocr_missing")
    model_probe = probe_models()
    if model_probe["missing"]:
        reasons.append("runtime_models_missing:" + ",".join(model_probe["missing"]))
    return {
        "ready": not reasons,
        "reasons": reasons,
        "upstream_version": META["version"],
        "upstream_commit": META["commit"],
        "models": model_probe["models"],
        "missing_models": model_probe["missing"],
    }


def run_upstream(images: list[str], output: str, lang: str) -> dict[str, Any]:
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    env_path = str(HERE)
    cmd = [
        sys.executable,
        "-m",
        "image2editable.cli",
        "convert",
        *images,
        "-o",
        str(out),
        "--lang",
        lang,
        "--slide-size",
        "16:9",
    ]
    proc = subprocess.run(cmd, cwd=str(HERE), capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "upstream failed").strip()[-500:])
    if not out.is_file():
        raise RuntimeError("upstream exited 0 but no output file")
    return {
        "ok": True,
        "pptx": str(out),
        "pages": len(images),
        "order": list(images),
        "engine": "upstream",
        "upstream_version": META["version"],
        "upstream_commit": META["commit"],
        "component_path": env_path,
    }


def run_fallback(images: list[str], output: str) -> dict[str, Any]:
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import fallback

    return fallback.convert_images(images, output)


def emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="image2editable-adapter", description="Fixed-version image2editable component adapter with JSON interface")
    parser.add_argument("--describe", action="store_true", help="print component metadata as JSON")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    sub = parser.add_subparsers(dest="command")
    probe = sub.add_parser("probe", help="probe upstream readiness")
    probe.add_argument("--json-out", action="store_true")
    conv = sub.add_parser("convert", help="convert images to an editable pptx")
    conv.add_argument("--images", nargs="+", required=True)
    conv.add_argument("--output", required=True)
    conv.add_argument("--engine", choices=("auto", "upstream", "fallback"), default="auto")
    conv.add_argument("--lang", default="ch")
    conv.add_argument("--json-out", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.describe:
        payload = dict(META)
        payload["component_path"] = str(HERE)
        emit(payload)
        return 0
    if args.command == "probe":
        emit(probe_upstream())
        return 0
    if args.command == "convert":
        probe = probe_upstream()
        engine = args.engine
        try:
            if engine == "upstream" or (engine == "auto" and probe["ready"]):
                if not probe["ready"]:
                    emit({"ok": False, "error": "UPSTREAM_UNAVAILABLE", "reasons": probe["reasons"]})
                    print("UPSTREAM_UNAVAILABLE: " + ",".join(probe["reasons"]), file=sys.stderr)
                    return 3
                payload = run_upstream(args.images, args.output, args.lang)
                payload["upstream_probe"] = probe
                payload["degraded"] = False
            else:
                payload = run_fallback(args.images, args.output)
                payload["upstream_probe"] = probe
                payload["degraded"] = True
                payload["degraded_reason"] = probe["reasons"]
                payload["missing_models"] = probe["missing_models"]
        except Exception as exc:
            emit({"ok": False, "error": "CONVERT_FAILED", "reason": str(exc)})
            print(f"CONVERT_FAILED: {exc}", file=sys.stderr)
            return 2
        emit(payload)
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())