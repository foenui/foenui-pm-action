#!/usr/bin/env python3
"""Offline integration tests for the Foenui PM composite action upload script."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTION_SCRIPT = ROOT / "action" / "upload.sh"


class MockPackageAPI(BaseHTTPRequestHandler):
    expected_sha = ""
    expected_bytes = b""
    mismatch = False
    requests = []

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        content_type = self.headers.get("Content-Type", "")
        message = BytesParser(policy=policy.default).parsebytes(
            f"MIME-Version: 1.0\r\nContent-Type: {content_type}\r\n\r\n".encode() + body
        )
        fields = {}
        file_bytes = None
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            payload = part.get_payload(decode=True) or b""
            if name == "file":
                file_bytes = payload
            else:
                fields[name] = payload.decode("utf-8")
        type(self).requests.append((self.path, fields, file_bytes, self.headers.get("Authorization", "")))
        actual = type(self).expected_sha
        if type(self).mismatch:
            actual = "0" * 64
        response = {
            "success": True,
            "sha256": actual,
            "url": "https://files.example.test/package/user/alice/demo/1.0.0/linux/amd64/demo.tar.gz",
            "checksum_url": "https://files.example.test/package/user/alice/demo/1.0.0/linux/amd64/demo.tar.gz.sha",
            "size": len(type(self).expected_bytes),
        }
        encoded = json.dumps(response).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, _format: str, *_args: object) -> None:
        return


class UploadActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("curl") or not shutil.which("sha256sum"):
            raise unittest.SkipTest("curl and sha256sum are required")
        cls.server = HTTPServer(("127.0.0.1", 0), MockPackageAPI)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.api_url = f"http://127.0.0.1:{cls.server.server_port}/api/v1"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.artifact = self.base / "demo.tar.gz"
        self.payload = b"binary sample for immutable Foenui PM upload\n\x00"
        self.artifact.write_bytes(self.payload)
        self.digest = hashlib.sha256(self.payload).hexdigest()
        MockPackageAPI.expected_sha = self.digest
        MockPackageAPI.expected_bytes = self.payload
        MockPackageAPI.mismatch = False
        MockPackageAPI.requests = []
        self.output = self.base / "github-output.txt"
        self.event = self.base / "event.json"
        self.event.write_text(json.dumps({"repository": {"owner": {"type": "User"}}}))
        self.env = {
            **os.environ,
            "INPUT_SOURCE": str(self.artifact),
            "INPUT_OWNER": "alice",
            "INPUT_ORGANIZATION": "auto",
            "INPUT_REPOSITORY_OWNER_TYPE": "User",
            "INPUT_PACKAGE": "demo",
            "INPUT_VERSION": "1.0.0",
            "INPUT_OS": "linux",
            "INPUT_ARCH": "amd64",
            "INPUT_OVERWRITE": "false",
            "INPUT_FILENAME": "",
            "INPUT_TOKEN": "fpm_test_upload_token",
            "INPUT_API_URL": self.api_url,
            "GH_API_TOKEN": "ghs_test",
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_EVENT_PATH": str(self.event),
            "GITHUB_REPOSITORY": "alice/demo",
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_action(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(ACTION_SCRIPT)],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def test_owner_type_auto_uploads_checksum_and_outputs(self) -> None:
        result = self.run_action()
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(len(MockPackageAPI.requests), 1)
        path, fields, file_bytes, auth = MockPackageAPI.requests[0]
        self.assertEqual(path, "/api/v1/packages/upload")
        self.assertEqual(fields["owner"], "alice")
        self.assertEqual(fields["organization"], "false")
        self.assertEqual(fields["overwrite"], "false")
        self.assertEqual(fields["expected_sha256"], self.digest)
        self.assertEqual(file_bytes, self.payload)
        self.assertEqual(auth, "Bearer fpm_test_upload_token")
        output = self.output.read_text()
        self.assertIn(f"url=https://files.example.test/package/user/alice/demo/1.0.0/linux/amd64/demo.tar.gz\n", output)
        self.assertIn(f"checksum_url=https://files.example.test/package/user/alice/demo/1.0.0/linux/amd64/demo.tar.gz.sha\n", output)
        self.assertIn(f"sha256={self.digest}\n", output)
        self.assertIn(f"size={len(self.payload)}\n", output)

    def test_nightly_version_is_forwarded_verbatim(self) -> None:
        self.env["INPUT_VERSION"] = "nightly"
        result = self.run_action()
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        path, fields, _, _ = MockPackageAPI.requests[0]
        self.assertEqual(path, "/api/v1/packages/upload")
        self.assertEqual(fields["version"], "nightly")
        self.assertEqual(fields["overwrite"], "false")

    def test_server_checksum_mismatch_fails_action(self) -> None:
        MockPackageAPI.mismatch = True
        result = self.run_action()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("server SHA-256 does not match", result.stderr)

    def test_overwrite_true_is_rejected_without_http_request(self) -> None:
        self.env["INPUT_OVERWRITE"] = "true"
        result = self.run_action()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("artifacts are immutable", result.stderr)
        self.assertEqual(MockPackageAPI.requests, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
