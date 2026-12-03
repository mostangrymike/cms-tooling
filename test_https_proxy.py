"""Tests for the generic HTTPS fetch proxy."""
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

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()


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

    def fetch(self, port: int, host: str | None = None,
              method: str = "GET", extra: bytes = b"") -> bytes:
        target = f"https://127.0.0.1:{self.upstream_port}/hello"
        host = host if host is not None else f"127.0.0.1:{self.upstream_port}"
        request = (f"{method} {target} HTTP/1.1\r\n"
                   f"Host: {host}\r\n"
                   "User-Agent: test\r\n"
                   "Accept: */*\r\n").encode() + extra + b"\r\n"
        return self.exchange(port, request)

    def test_get_through_tls(self):
        response = self.fetch(self.start())
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:80])
        self.assertTrue(response.endswith(BODY), response[-80:])

    def test_head_through_tls(self):
        response = self.fetch(self.start(), method="HEAD")
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:80])
        self.assertNotIn(BODY, response)

    def test_plain_http_target_rejected(self):
        port = self.start()
        request = (f"GET http://127.0.0.1:{self.upstream_port}/ HTTP/1.1\r\n"
                   f"Host: 127.0.0.1:{self.upstream_port}\r\n\r\n").encode()
        self.assertIn(b"400", self.exchange(port, request))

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

    def test_body_rejected(self):
        response = self.fetch(self.start(), extra=b"Content-Length: 3\r\n")
        self.assertIn(b"400", response)

    def test_host_mismatch_rejected(self):
        response = self.fetch(self.start(), host="example.com")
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

    def test_method_rejected(self):
        response = self.fetch(self.start(), method="POST")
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
