from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAGIC = {
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "gif": [b"GIF87a", b"GIF89a"],
    "bmp": [b"BM"],
    "tif": [b"II*\x00", b"MM\x00*"],
}
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(\s*<?([^)>\s]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
HTML_IMG_RE = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"'][^>]*>", re.IGNORECASE)
BARE_URL_RE = re.compile(r"https?://[^\s<>\"')]+?\.(?:png|jpe?g|webp|bmp|gif|tiff?)(?:\?[^\s<>\"')]*)?", re.IGNORECASE)


def _is_image_ext(target: str) -> bool:
    parsed = urllib.parse.urlparse(target)
    path = parsed.path if parsed.scheme else target
    return Path(path).suffix.lower() in IMAGE_EXTS


def extract_candidates(body: str) -> list[dict[str, Any]]:
    found: list[tuple[int, dict[str, Any]]] = []
    spans: list[tuple[int, int]] = []
    for match in MD_IMAGE_RE.finditer(body):
        spans.append(match.span())
        found.append(
            (
                match.start(),
                {
                    "target": match.group(2).strip(),
                    "alt": match.group(1).strip(),
                    "kind": "image",
                    "source": "markdown_image",
                },
            )
        )
    for match in HTML_IMG_RE.finditer(body):
        spans.append(match.span())
        alt_match = re.search(r"\balt\s*=\s*[\"']([^\"']*)[\"']", match.group(0), re.IGNORECASE)
        found.append(
            (
                match.start(),
                {
                    "target": match.group(1).strip(),
                    "alt": alt_match.group(1).strip() if alt_match else "",
                    "kind": "image",
                    "source": "html_img",
                },
            )
        )
    for match in MD_LINK_RE.finditer(body):
        spans.append(match.span())
        target = match.group(2).strip()
        if _is_image_ext(target):
            found.append(
                (
                    match.start(),
                    {
                        "target": target,
                        "alt": match.group(1).strip(),
                        "kind": "image",
                        "source": "markdown_link",
                    },
                )
            )
        elif _looks_like_file_link(target):
            found.append(
                (
                    match.start(),
                    {
                        "target": target,
                        "alt": match.group(1).strip(),
                        "kind": "attachment",
                        "source": "markdown_link",
                    },
                )
            )
    for match in BARE_URL_RE.finditer(body):
        if any(start <= match.start() and match.end() <= end for start, end in spans):
            continue
        found.append(
            (
                match.start(),
                {
                    "target": match.group(0).strip(),
                    "alt": "",
                    "kind": "image",
                    "source": "bare_url",
                },
            )
        )
    found.sort(key=lambda item: item[0])
    seen_positions: set[int] = set()
    result: list[dict[str, Any]] = []
    for pos, candidate in found:
        if pos in seen_positions:
            continue
        seen_positions.add(pos)
        result.append(candidate)
    return result


def _looks_like_file_link(target: str) -> bool:
    if target.startswith("#") or target.startswith("mailto:"):
        return False
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme in ("http", "https"):
        suffix = Path(parsed.path).suffix.lower()
        return bool(suffix) and suffix not in {".html", ".htm"}
    suffix = Path(target).suffix.lower()
    return bool(suffix)


def _image_magic_ok(data: bytes) -> tuple[bool, str]:
    for kind, signatures in MAGIC.items():
        for sig in signatures:
            if data.startswith(sig):
                return True, kind
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True, "webp"
    return False, ""


def _validate_extension(target: str) -> str:
    parsed = urllib.parse.urlparse(target)
    path = parsed.path if parsed.scheme else target
    suffix = Path(path).suffix.lower()
    if suffix in IMAGE_EXTS:
        return ""
    return f"unsupported_extension:{suffix or 'none'}"


def _resolve_local(target: str, body_dir: Path | None) -> Path | None:
    raw = urllib.parse.unquote(target)
    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate if candidate.exists() else None
    options = []
    if body_dir is not None:
        options.append(body_dir / candidate)
    options.append(Path.cwd() / candidate)
    for option in options:
        if option.exists():
            return option
    return options[0] if options else None


def _download(target: str, destination: Path) -> None:
    request = urllib.request.Request(target, headers={"User-Agent": "issue-to-ppt-workflow/1.0"})
    parsed = urllib.parse.urlparse(target)
    token = ""
    if parsed.hostname in {"github.com", "api.github.com", "raw.githubusercontent.com"}:
        import os

        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)


def _sanitized_name(index: int, target: str) -> str:
    parsed = urllib.parse.urlparse(target)
    name = Path(parsed.path).name if parsed.scheme else Path(target).name
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name or "image")
    return f"{index:03d}_{name}"


def parse_issue(body: str, title: str | None, body_dir: Path | None, download_dir: Path | None) -> dict[str, Any]:
    if title is None:
        heading = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        if heading:
            title = heading.group(1).strip()
        else:
            lines = [line.strip() for line in body.splitlines() if line.strip()]
            title = lines[0] if lines else ""
    candidates = extract_candidates(body)
    images: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidates, start=1):
        target = candidate["target"]
        item: dict[str, Any] = {
            "index": index,
            "url": target,
            "alt": candidate["alt"],
            "kind": candidate["kind"],
            "source": candidate["source"],
            "valid": False,
            "reason": "",
            "path": "",
        }
        if candidate["kind"] != "image":
            item["reason"] = "unsupported_attachment_type"
            images.append(item)
            errors.append({"index": index, "url": target, "reason": item["reason"]})
            continue
        ext_error = _validate_extension(target)
        if ext_error:
            item["reason"] = ext_error
            images.append(item)
            errors.append({"index": index, "url": target, "reason": item["reason"]})
            continue
        is_remote = urllib.parse.urlparse(target).scheme in ("http", "https")
        if is_remote:
            if download_dir is None:
                item["valid"] = True
                item["reason"] = "remote_pending_download"
                images.append(item)
                continue
            destination = download_dir / _sanitized_name(index, target)
            try:
                _download(target, destination)
            except Exception as exc:
                item["reason"] = f"download_failed:{exc}"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            data = destination.read_bytes()
            magic_ok, _ = _image_magic_ok(data)
            if not magic_ok:
                destination.unlink(missing_ok=True)
                item["reason"] = "invalid_image_content"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            item["valid"] = True
            item["path"] = str(destination)
            item["reason"] = ""
            images.append(item)
        else:
            resolved = _resolve_local(target, body_dir)
            if resolved is None or not resolved.is_file():
                item["reason"] = "missing_file"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            data = resolved.read_bytes()
            magic_ok, _ = _image_magic_ok(data)
            if not magic_ok:
                item["reason"] = "invalid_image_content"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            if download_dir is not None:
                destination = download_dir / _sanitized_name(index, target)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                item["path"] = str(destination)
            else:
                item["path"] = str(resolved)
            item["valid"] = True
            item["reason"] = ""
            images.append(item)
    return {
        "ok": not errors,
        "title": title,
        "images": images,
        "order": [item["url"] for item in images],
        "errors": errors,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="parse_issue.py", description="Parse image attachments from an Issue body in appearance order and validate them")
    parser.add_argument("--body", required=True, help="markdown/body file path, or - for stdin")
    parser.add_argument("--title", default=None, help="issue title override")
    parser.add_argument("--download-dir", default=None, help="directory to save validated images")
    parser.add_argument("--json-out", action="store_true", help="emit JSON result")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.body == "-":
        body = sys.stdin.read()
        body_dir = None
    else:
        body_path = Path(args.body)
        if not body_path.is_file():
            print(f"BODY_NOT_FOUND: {args.body}", file=sys.stderr)
            return 2
        body = body_path.read_text(encoding="utf-8", errors="replace")
        body_dir = body_path.resolve().parent
    download_dir = Path(args.download_dir) if args.download_dir else None
    payload = parse_issue(body, args.title, body_dir, download_dir)
    print(json.dumps(payload, ensure_ascii=False))
    if payload["errors"]:
        for error in payload["errors"]:
            print(f"INVALID_ATTACHMENT: index={error['index']} url={error['url']} reason={error['reason']}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())