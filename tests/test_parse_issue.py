import email.message
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("parse_issue_mod", ROOT / "scripts" / "parse_issue.py")
parse_mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(parse_mod)


def run_script(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


class ParseIssueTest(unittest.TestCase):
    def test_order_preserved(self):
        proc = run_script(
            "scripts/parse_issue.py",
            "--body",
            "tests/fixtures/issue_two_images.md",
            "--json-out",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        names = [Path(item["url"]).name for item in payload["images"]]
        self.assertEqual(names, ["page_a.png", "page_b.png"])
        self.assertTrue(all(item["valid"] for item in payload["images"]))

    def test_invalid_attachment_fails_with_code(self):
        proc = run_script(
            "scripts/parse_issue.py",
            "--body",
            "tests/fixtures/issue_invalid_attachment.md",
            "--json-out",
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("INVALID_ATTACHMENT", proc.stderr)

    def test_download_validates_and_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_script(
                "scripts/parse_issue.py",
                "--body",
                "tests/fixtures/issue_two_images.md",
                "--download-dir",
                tmp,
                "--json-out",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            saved = [Path(item["path"]).name for item in payload["images"]]
            self.assertEqual(saved, ["image_001.png", "image_002.png"])
            self.assertEqual(
                [item["original_name"] for item in payload["images"]],
                ["page_a.png", "page_b.png"],
            )
            self.assertEqual(
                [(item["original_name"], item["standardized_name"]) for item in payload["naming_map"]],
                [("page_a.png", "image_001.png"), ("page_b.png", "image_002.png")],
            )
            for item in payload["images"]:
                self.assertTrue(Path(item["path"]).is_file())

    def test_body_from_stdin(self):
        body = "# t\n![one](tests/fixtures/images/page_a.png)\n"
        proc = subprocess.run(
            [sys.executable, "scripts/parse_issue.py", "--body", "-", "--json-out"],
            cwd=ROOT,
            input=body,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(len(payload["images"]), 1)
        self.assertEqual(Path(payload["images"][0]["url"]).name, "page_a.png")

    def test_loopback_url_rejected_without_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = "# t\n![evil](http://127.0.0.1:8765/evil.png)\n"
            proc = subprocess.run(
                [
                    sys.executable,
                    "scripts/parse_issue.py",
                    "--body",
                    "-",
                    "--download-dir",
                    tmp,
                    "--json-out",
                ],
                cwd=ROOT,
                input=body,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("INVALID_ATTACHMENT", proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIn("blocked_url", payload["errors"][0]["reason"])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_private_ip_on_trusted_host_is_blocked(self):
        infos = [(parse_mod.socket.AF_INET, parse_mod.socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]
        with mock.patch.object(parse_mod.socket, "getaddrinfo", return_value=infos):
            self.assertEqual(parse_mod._validate_remote("https://github.com/a.png"), "blocked_ip")

    def test_absolute_local_path_outside_root_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "secret.png"
            outside.write_bytes((ROOT / "tests" / "fixtures" / "images" / "page_a.png").read_bytes())
            download_dir = Path(tmp) / "downloads"
            download_dir.mkdir()
            body = f"# t\n![secret]({outside})\n"
            proc = subprocess.run(
                [
                    sys.executable,
                    "scripts/parse_issue.py",
                    "--body",
                    "-",
                    "--download-dir",
                    str(download_dir),
                    "--json-out",
                ],
                cwd=ROOT,
                input=body,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["errors"][0]["reason"], "path_outside_allowed_root")
            self.assertEqual(list(download_dir.iterdir()), [])

    def test_github_attachment_url_without_extension_is_allowed(self):
        url = "https://github.com/user-attachments/assets/1234abcd-1234-1234-1234-1234567890ab"
        png = (ROOT / "tests" / "fixtures" / "images" / "page_a.png").read_bytes()

        def fake_download(target, destination):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(png)
            return "image/png", target

        infos = [(parse_mod.socket.AF_INET, parse_mod.socket.SOCK_STREAM, 6, "", ("140.82.112.3", 0))]
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(parse_mod.socket, "getaddrinfo", return_value=infos):
                with mock.patch.object(parse_mod, "_download", side_effect=fake_download):
                    payload = parse_mod.parse_issue(f"# t\n![shot]({url})\n", None, None, Path(tmp))
            self.assertTrue(payload["ok"], payload)
            self.assertTrue(payload["images"][0]["valid"])
            saved = Path(payload["images"][0]["path"])
            self.assertEqual(saved.suffix, ".png")
            self.assertTrue(saved.is_file())

    def test_invalid_content_type_rejected(self):
        url = "https://github.com/user-attachments/assets/1234abcd-1234-1234-1234-1234567890ab"
        png = (ROOT / "tests" / "fixtures" / "images" / "page_a.png").read_bytes()

        def fake_download(target, destination):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(png)
            return "text/html", target

        infos = [(parse_mod.socket.AF_INET, parse_mod.socket.SOCK_STREAM, 6, "", ("140.82.112.3", 0))]
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(parse_mod.socket, "getaddrinfo", return_value=infos):
                with mock.patch.object(parse_mod, "_download", side_effect=fake_download):
                    payload = parse_mod.parse_issue(f"# t\n![shot]({url})\n", None, None, Path(tmp))
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["errors"][0]["reason"], "invalid_content_type")

    def test_redirect_strips_authorization_cross_domain_and_blocks_untrusted(self):
        png = (ROOT / "tests" / "fixtures" / "images" / "page_a.png").read_bytes()

        class FakeResponse:
            def __init__(self, data, final_url):
                self._data = data
                self._offset = 0
                self.url = final_url
                self.headers = {"Content-Type": "image/png"}

            def read(self, size=-1):
                if self._offset >= len(self._data):
                    return b""
                end = len(self._data) if size < 0 else self._offset + size
                chunk = self._data[self._offset:end]
                self._offset = end
                return chunk

            def geturl(self):
                return self.url

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeOpener:
            def __init__(self, requests):
                self.requests = requests
                self.calls = 0

            def open(self, request, timeout=30):
                self.requests.append(request)
                self.calls += 1
                if self.calls == 1:
                    headers = email.message.Message()
                    headers["Location"] = "https://private-user-images.githubusercontent.com/1/image.png"
                    raise urllib.error.HTTPError(request.full_url, 302, "Found", headers, None)
                return FakeResponse(png, request.full_url)

        infos = [(parse_mod.socket.AF_INET, parse_mod.socket.SOCK_STREAM, 6, "", ("140.82.112.3", 0))]
        requests = []
        opener = FakeOpener(requests)
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "001_attachment"
            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "token-value"}, clear=False):
                with mock.patch.object(parse_mod.socket, "getaddrinfo", return_value=infos):
                    with mock.patch.object(parse_mod.urllib.request, "build_opener", return_value=opener):
                        content_type, _ = parse_mod._download(
                            "https://github.com/user-attachments/assets/1234abcd-1234-1234-1234-1234567890ab",
                            destination,
                        )
            self.assertEqual(content_type, "image/png")
            self.assertTrue(destination.is_file())
        self.assertEqual(len(requests), 2)
        self.assertIsNotNone(requests[0].get_header("Authorization"))
        self.assertIsNone(requests[1].get_header("Authorization"))

        blocked_opener = FakeOpener([])
        blocked_headers = email.message.Message()
        blocked_headers["Location"] = "https://evil.example/image.png"

        def raise_evil(request, timeout=30):
            raise urllib.error.HTTPError(request.full_url, 302, "Found", blocked_headers, None)

        blocked_opener.open = raise_evil
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(parse_mod.socket, "getaddrinfo", return_value=infos):
                with mock.patch.object(parse_mod.urllib.request, "build_opener", return_value=blocked_opener):
                    with self.assertRaises(ValueError) as ctx:
                        parse_mod._download("https://github.com/a.png", Path(tmp) / "out.png")
            self.assertIn("blocked_url:blocked_host", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()