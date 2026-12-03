"""Tests for the generic HTTPS proxy."""
from __future__ import annotations

import http.server
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import https_proxy

BODY = b"hello over tls\n"
CERT_CONF = """\
[req]
distinguished_name = dn
x509_extensions = v3
prompt = no
[dn]
CN = localhost
[v3]
subjectAltName = DNS:localhost,IP:127.0.0.1
basicConstraints = critical,CA:TRUE
"""


class _TlsHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _reply(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/auth":
            self._reply(self.headers.get("Authorization", "none").encode())
        else:
            self._reply(BODY)

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self._reply(b"posted:" + self.rfile.read(length))


def _certificate(directory: Path) -> tuple[Path, Path]:
    conf = directory / "openssl.cnf"
    conf.write_text(CERT_CONF)
    cert = directory / "cert.pem"
    key = directory / "key.pem"
    result = subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-days", "1", "-config", str(conf), "-keyout", str(key),
         "-out", str(cert)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise unittest.SkipTest(f"openssl cannot make a test certificate: "
                                f"{result.stderr.strip()[:120]}")
    return cert, key


class HttpsProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cert, cls.key = _certificate(Path(cls.tmp.name))
        cls.tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.tls_context.load_cert_chain(cls.cert, cls.key)
        cls.upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                       _TlsHandler)
        cls.upstream.socket = cls.tls_context.wrap_socket(
            cls.upstream.socket, server_side=True)
        cls.upstream_port = cls.upstream.server_address[1]
        cls.upstream_thread = threading.Thread(target=cls.upstream.serve_forever,
                                               daemon=True)
        cls.upstream_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.upstream.shutdown()
        cls.upstream.server_close()
        cls.tmp.cleanup()

    def start(self, *extra):
        args = https_proxy.parse_args([
            "--bind", "127.0.0.1", "--allow-peer", "",
            "--allow-cidr", "127.0.0.1/32", "--ca-file", str(self.cert),
            *extra,
        ])
        https_proxy.validate_args(args)
        context = ssl.create_default_context(cafile=str(self.cert))
        server = https_proxy.Server(("127.0.0.1", 0), args, context)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def exchange(self, port: int, request: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(request)
            sock.shutdown(socket.SHUT_WR)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        return b"".join(chunks)

    def request(self, port: int, *, method: str = "GET",
                target: str | None = None, host: str | None = None,
                headers: bytes = b"", body: bytes = b"") -> bytes:
        if target is None:
            target = f"https://127.0.0.1:{self.upstream_port}/hello"
        if host is None:
            host = f"127.0.0.1:{self.upstream_port}"
        head = (f"{method} {target} HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                "User-Agent: test\r\n"
                "Accept: */*\r\n").encode()
        return self.exchange(port, head + headers + b"\r\n" + body)

    def fetch(self, port: int, host: str | None = None,
              method: str = "GET", extra: bytes = b"") -> bytes:
        return self.request(port, method=method, host=host, headers=extra)

    def test_get_through_tls(self):
        response = self.fetch(self.start())
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:80])
        self.assertTrue(response.endswith(BODY), response[-80:])

    def test_head_through_tls(self):
        response = self.fetch(self.start(), method="HEAD")
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:80])
        self.assertNotIn(BODY, response)

    def test_post_through_tls(self):
        payload = b"want deadbeef\n"
        response = self.request(
            self.start(), method="POST",
            target=f"https://127.0.0.1:{self.upstream_port}/upload",
            headers=f"Content-Type: text/plain\r\n"
                    f"Content-Length: {len(payload)}\r\n".encode(),
            body=payload)
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:80])
        self.assertTrue(response.endswith(b"posted:" + payload),
                        response[-120:])

    def test_origin_form_get(self):
        response = self.request(self.start(), target="/hello")
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:80])
        self.assertTrue(response.endswith(BODY), response[-80:])

    def test_origin_form_post(self):
        payload = b"abc"
        response = self.request(
            self.start(), method="POST", target="/upload",
            headers=f"Content-Length: {len(payload)}\r\n".encode(),
            body=payload)
        self.assertTrue(response.endswith(b"posted:" + payload),
                        response[-120:])

    def test_post_without_length_rejected(self):
        response = self.request(self.start(), method="POST", target="/upload")
        self.assertIn(b"411", response)

    def test_post_too_large_rejected(self):
        port = self.start("--max-body", "1024")
        response = self.request(
            port, method="POST", target="/upload",
            headers=b"Content-Length: 2048\r\n", body=b"x" * 2048)
        self.assertIn(b"413", response)

    def test_authorization_not_forwarded(self):
        response = self.request(self.start(), target="/auth",
                                headers=b"Authorization: Basic xyz\r\n")
        self.assertTrue(response.endswith(b"none"), response[-80:])

    def test_authorization_forwarded(self):
        response = self.request(self.start("--forward-authorization"),
                                target="/auth",
                                headers=b"Authorization: Basic xyz\r\n")
        self.assertTrue(response.endswith(b"Basic xyz"), response[-80:])

    def test_plain_http_target_rejected(self):
        port = self.start()
        response = self.request(
            port, target=f"http://127.0.0.1:{self.upstream_port}/")
        self.assertIn(b"400", response)

    def test_private_target_rejected_without_cidr(self):
        args = https_proxy.parse_args([
            "--bind", "127.0.0.1", "--allow-peer", "",
            "--ca-file", str(self.cert),
        ])
        https_proxy.validate_args(args)
        server = https_proxy.Server(
            ("127.0.0.1", 0), args,
            ssl.create_default_context(cafile=str(self.cert)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        response = self.fetch(server.server_address[1])
        self.assertIn(b"403", response)

    def test_get_body_rejected(self):
        response = self.fetch(self.start(), extra=b"Content-Length: 3\r\n")
        self.assertIn(b"400", response)

    def test_duplicate_host_rejected(self):
        port = self.start()
        target = f"https://127.0.0.1:{self.upstream_port}/hello"
        request = (f"GET {target} HTTP/1.1\r\n"
                   f"Host: 127.0.0.1:{self.upstream_port}\r\n"
                   f"Host: 127.0.0.1:{self.upstream_port}\r\n\r\n").encode()
        self.assertIn(b"400", self.exchange(port, request))

    def test_transfer_encoding_rejected(self):
        response = self.fetch(self.start(),
                              extra=b"Transfer-Encoding: chunked\r\n")
        self.assertIn(b"400", response)

    def test_host_mismatch_rejected(self):
        response = self.fetch(self.start(), host="example.com")
        self.assertIn(b"400", response)

    def test_method_rejected(self):
        response = self.fetch(self.start(), method="PUT")
        self.assertIn(b"405", response)

    def test_peer_rejected(self):
        port = self.start("--allow-peer", "10.9.9.9")
        response = self.fetch(port)
        self.assertIn(b"403", response)

    def test_host_allowlist(self):
        port = self.start("--allow-host", "example.com")
        response = self.fetch(port)
        self.assertIn(b"403", response)


if __name__ == "__main__":
    unittest.main()
