from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "components" / "image2editable"
MODEL_ENV_VARS = ("SAM2_MODEL", "LAMA_MODEL", "GROUNDING_DINO_MODEL")


def _version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None
    except Exception:
        return None


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def check_models() -> dict[str, Any]:
    models: dict[str, Any] = {}
    missing: list[str] = []
    for variable in MODEL_ENV_VARS:
        raw = (os.environ.get(variable) or "").strip()
        exists = bool(raw) and Path(raw).exists()
        models[variable] = {"env_set": bool(raw), "path": raw, "exists": exists}
        if not exists:
            missing.append(variable)
    return {"models": models, "missing": missing}


def check_environment() -> dict[str, Any]:
    warnings: list[str] = []
    models = check_models()
    source_present = (COMPONENT / "image2editable" / "cli.py").is_file()
    dependencies = {
        "python-pptx": _version("python-pptx") or (None if not _module_available("pptx") else "unknown"),
        "Pillow": _version("Pillow") or (None if not _module_available("PIL") else "unknown"),
        "torch": _version("torch") or (None if not _module_available("torch") else "unknown"),
        "pypdfium2": _version("pypdfium2") or (None if not _module_available("pypdfium2") else "unknown"),
    }
    tools = {
        "tesseract": bool(shutil.which("tesseract")),
        "soffice": bool(shutil.which("soffice") or shutil.which("libreoffice")),
    }
    ocr_available = tools["tesseract"] or _module_available("paddleocr")
    reasons: list[str] = []
    if not source_present:
        reasons.append("upstream_source_missing")
    if dependencies["python-pptx"] is None:
        reasons.append("python_pptx_missing")
    if dependencies["torch"] is None:
        reasons.append("torch_missing")
    if not ocr_available:
        reasons.append("ocr_missing")
    if models["missing"]:
        reasons.append("runtime_models_missing:" + ",".join(models["missing"]))
    if not source_present:
        warnings.append("upstream_source_missing")
    if dependencies["torch"] is None:
        warnings.append("torch_missing")
    if not ocr_available:
        warnings.append("ocr_missing")
    if models["missing"]:
        warnings.append("runtime_models_missing:" + ",".join(models["missing"]))
    if not tools["soffice"]:
        warnings.append("preview_degraded:libreoffice_missing")
    if dependencies["python-pptx"] is None:
        warnings.append("python_pptx_missing:conversion_blocked")
    upstream_ready = not reasons
    return {
        "ok": True,
        "python": {"version": platform.python_version(), "executable": sys.executable},
        "dependencies": dependencies,
        "tools": tools,
        "models": models["models"],
        "missing_models": models["missing"],
        "upstream": {
            "source_present": source_present,
            "component_path": str(COMPONENT),
            "ready": upstream_ready,
            "reasons": reasons,
        },
        "upstream_ready": upstream_ready,
        "preview_renderer": "libreoffice+pypdfium2" if (tools["soffice"] and dependencies["pypdfium2"]) else "fallback_structural",
        "degraded": not upstream_ready,
        "warnings": warnings,
        "note": (
            "upstream ready"
            if upstream_ready
            else "upstream image2editable runtime is not ready; missing models/dependencies are reported as-is"
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="env_check.py", description="Report Python/dependency/model environment status for image-to-editable-ppt without faking readiness")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    parser.add_argument("--out", default=None, help="write JSON result to file as well")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = check_environment()
    text = json.dumps(payload, ensure_ascii=False)
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(text)
    if not payload["upstream_ready"]:
        print("ENV_NOT_READY: " + "; ".join(payload["upstream"]["reasons"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())