from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.error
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
TRUSTED_HOSTS = {
    "github.com",
    "www.github.com",
    "api.github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "camo.githubusercontent.com",
    "user-images.githubusercontent.com",
    "private-user-images.githubusercontent.com",
    "avatars.githubusercontent.com",
    "github.githubassets.com",
}
CREDENTIAL_HOSTS = {"github.com", "www.github.com", "api.github.com", "raw.githubusercontent.com"}
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 5
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(\s*<?([^)>\s]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
HTML_IMG_RE = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"'][^>]*>", re.IGNORECASE)
BARE_URL_RE = re.compile(
    r"(?:https?://[^\s<>\"')]+?\.(?:png|jpe?g|webp|bmp|gif|tiff?)(?:\?[^\s<>\"')]*)?"
    r"|https?://(?:www\.)?github\.com/user-attachments/assets/[0-9A-Fa-f-]+)",
    re.IGNORECASE,
)


def _is_github_attachment_url(target: str) -> bool:
    parsed = urllib.parse.urlparse(target)
    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in {"github.com", "www.github.com", "api.github.com"}:
        return False
    parts = [part for part in parsed.path.split("/") if part]
    return len(parts) >= 3 and parts[0] == "user-attachments" and parts[1] == "assets"


def _is_image_ext(target: str) -> bool:
    parsed = urllib.parse.urlparse(target)
    path = parsed.path if parsed.scheme else target
    return Path(path).suffix.lower() in IMAGE_EXTS or _is_github_attachment_url(target)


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
    if _is_github_attachment_url(target):
        return ""
    parsed = urllib.parse.urlparse(target)
    path = parsed.path if parsed.scheme else target
    suffix = Path(path).suffix.lower()
    if suffix in IMAGE_EXTS:
        return ""
    return f"unsupported_extension:{suffix or 'none'}"


def _allowed_host(host: str) -> bool:
    normalized = host.lower().rstrip(".")
    return normalized in TRUSTED_HOSTS or normalized.endswith(".githubusercontent.com")


def _ip_is_public(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return bool(address.is_global) and not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def _resolve_host_ips(host: str) -> tuple[list[str], str]:
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except Exception:
        return [], "dns_resolution_failed"
    ips: list[str] = []
    for info in infos:
        try:
            ips.append(str(info[4][0]))
        except Exception:
            continue
    if not ips:
        return [], "dns_resolution_failed"
    return ips, ""


def _validate_remote(target: str) -> str:
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme.lower() not in ("http", "https"):
        return "unsupported_scheme"
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return "missing_host"
    if not _allowed_host(host):
        return "blocked_host"
    ips, error = _resolve_host_ips(host)
    if error:
        return error
    for ip in ips:
        if not _ip_is_public(ip):
            return "blocked_ip"
    return ""


def _allowed_roots(body_dir: Path | None) -> list[Path]:
    roots: list[Path] = []
    if body_dir is not None:
        try:
            roots.append(body_dir.resolve())
        except OSError:
            pass
    try:
        roots.append(Path.cwd().resolve())
    except OSError:
        pass
    return roots


def _resolve_local(target: str, body_dir: Path | None) -> tuple[Path | None, str]:
    raw = urllib.parse.unquote(target)
    candidate = Path(raw)
    options: list[Path] = []
    if candidate.is_absolute():
        options.append(candidate)
    else:
        if body_dir is not None:
            options.append(body_dir / candidate)
        options.append(Path.cwd() / candidate)
    roots = _allowed_roots(body_dir)
    for option in options:
        try:
            resolved = option.resolve()
        except OSError:
            continue
        if not resolved.exists():
            continue
        if not any(resolved.is_relative_to(root) for root in roots):
            return None, "path_outside_allowed_root"
        if not resolved.is_file():
            return None, "missing_file"
        return resolved, ""
    return None, "missing_file"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download(target: str, destination: Path) -> tuple[str, str]:
    current = target
    initial_host = (urllib.parse.urlparse(target).hostname or "").lower().rstrip(".")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    hops = 0
    while True:
        reason = _validate_remote(current)
        if reason:
            raise ValueError(f"blocked_url:{reason}")
        parsed = urllib.parse.urlparse(current)
        host = (parsed.hostname or "").lower().rstrip(".")
        headers = {"User-Agent": "issue-to-ppt-workflow/1.0"}
        if token and host in CREDENTIAL_HOSTS and host == initial_host:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(current, headers=headers)
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            with opener.open(request, timeout=30) as response:
                content_type = response.headers.get("Content-Type", "")
                content_length = response.headers.get("Content-Length")
                if content_length:
                    try:
                        declared = int(content_length)
                    except ValueError:
                        declared = 0
                    if declared > MAX_DOWNLOAD_BYTES:
                        raise ValueError("download_too_large")
                total = 0
                chunks: list[bytes] = []
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise ValueError("download_too_large")
                    chunks.append(chunk)
                data = b"".join(chunks)
                final_url = response.geturl()
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                return content_type, final_url
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                hops += 1
                if hops > MAX_REDIRECTS:
                    raise ValueError("too_many_redirects") from exc
                location = exc.headers.get("Location") if exc.headers else None
                if not location:
                    raise ValueError("redirect_missing_location") from exc
                current = urllib.parse.urljoin(current, location)
                continue
            raise ValueError(f"http_error:{exc.code}") from exc


def _original_name(target: str) -> str:
    parsed = urllib.parse.urlparse(target)
    name = Path(parsed.path).name if parsed.scheme else Path(target).name
    return urllib.parse.unquote(name or "image")


def _standardized_name(index: int, ext: str) -> str:
    suffix = ext if ext.startswith(".") else f".{ext}"
    return f"image_{index:03d}{suffix.lower()}"


def _extension_from_kind(kind: str) -> str:
    if kind == "jpg":
        return ".jpg"
    return f".{kind}" if kind else ".png"


def _content_type_ok(content_type: str) -> bool:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if not media_type:
        return True
    if media_type.startswith("image/"):
        return True
    return media_type in {"application/octet-stream", "binary/octet-stream"}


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
            "original_name": _original_name(target),
            "standardized_name": "",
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
        parsed = urllib.parse.urlparse(target)
        scheme = parsed.scheme.lower()
        is_remote = scheme in ("http", "https")
        if scheme and not is_remote and len(scheme) > 1:
            item["reason"] = "unsupported_scheme"
            images.append(item)
            errors.append({"index": index, "url": target, "reason": item["reason"]})
            continue
        if is_remote:
            remote_error = _validate_remote(target)
            if remote_error:
                item["reason"] = f"blocked_url:{remote_error}"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            if download_dir is None:
                item["valid"] = True
                item["reason"] = "remote_pending_download"
                images.append(item)
                continue
            destination = download_dir / f"image_{index:03d}.download"
            try:
                content_type, _ = _download(target, destination)
            except Exception as exc:
                destination.unlink(missing_ok=True)
                item["reason"] = f"download_failed:{exc}"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            data = destination.read_bytes()
            magic_ok, kind = _image_magic_ok(data)
            if not magic_ok:
                destination.unlink(missing_ok=True)
                item["reason"] = "invalid_image_content"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            if not _content_type_ok(content_type):
                destination.unlink(missing_ok=True)
                item["reason"] = "invalid_content_type"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            original_suffix = Path(item["original_name"]).suffix.lower()
            extension = original_suffix if original_suffix in IMAGE_EXTS else _extension_from_kind(kind)
            standardized = _standardized_name(index, extension)
            destination.replace(download_dir / standardized)
            item["valid"] = True
            item["standardized_name"] = standardized
            item["path"] = str(download_dir / standardized)
            item["reason"] = ""
            images.append(item)
        else:
            resolved, local_error = _resolve_local(target, body_dir)
            if resolved is None:
                item["reason"] = local_error or "missing_file"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            data = resolved.read_bytes()
            magic_ok, kind = _image_magic_ok(data)
            if not magic_ok:
                item["reason"] = "invalid_image_content"
                images.append(item)
                errors.append({"index": index, "url": target, "reason": item["reason"]})
                continue
            extension = resolved.suffix.lower() if resolved.suffix.lower() in IMAGE_EXTS else _extension_from_kind(kind)
            standardized = _standardized_name(index, extension)
            if download_dir is not None:
                destination = download_dir / standardized
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                item["path"] = str(destination)
            else:
                item["path"] = str(resolved)
            item["standardized_name"] = standardized
            item["valid"] = True
            item["reason"] = ""
            images.append(item)
    return {
        "ok": not errors,
        "title": title,
        "images": images,
        "order": [item["url"] for item in images],
        "naming_map": [
            {
                "index": item["index"],
                "original_name": item["original_name"],
                "standardized_name": item["standardized_name"],
                "url": item["url"],
                "valid": item["valid"],
            }
            for item in images
        ],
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
