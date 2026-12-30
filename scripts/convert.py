from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ADAPTER = ROOT / "components" / "image2editable" / "adapter.py"


def convert(images: list[str], output: str, engine: str = "auto") -> tuple[int, dict[str, Any]]:
    cmd = [
        sys.executable,
        str(ADAPTER),
        "convert",
        "--images",
        *images,
        "--output",
        output,
        "--engine",
        engine,
        "--json-out",
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    try:
        payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    except json.JSONDecodeError:
        payload = {"ok": False, "error": "ADAPTER_OUTPUT_INVALID", "raw": proc.stdout[-500:]}
    return proc.returncode, payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="convert.py", description="Convert images to an editable PPTX (one image per slide, merged in input order)")
    parser.add_argument("--images", nargs="+", required=True, help="input image paths in slide order")
    parser.add_argument("--output", required=True, help="output PPTX path")
    parser.add_argument("--engine", choices=("auto", "upstream", "fallback"), default="auto", help="conversion engine selection")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for image in args.images:
        if not Path(image).is_file():
            print(f"CONVERT_FAILED: image not found: {image}", file=sys.stderr)
            print(json.dumps({"ok": False, "error": "CONVERT_FAILED", "reason": f"image not found: {image}"}, ensure_ascii=False))
            return 2
    rc, payload = convert(args.images, args.output, args.engine)
    print(json.dumps(payload, ensure_ascii=False))
    if rc != 0 or not payload.get("ok"):
        reason = payload.get("reason") or payload.get("error") or "unknown"
        print(f"CONVERT_FAILED: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())