"""Generic HTTPS fetch proxy for the z/VM guest.

The guest speaks plain HTTP to this process.  This process makes the TLS
connection, verifies the upstream certificate, and streams the response back.
Only GET and HEAD are accepted and request bodies are refused.  Targets must
resolve to public addresses unless --allow-cidr explicitly permits an
internal range.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import socket
import socketserver
import ssl
import threading
import time
import urllib.parse

from github_tls_bridge import (
    BridgeError,
    build_request_head,
    header_get,
    header_values,
    log,
    parse_request_head,
    read_request_head,
    relay,
    send_error,
)

MAX_HEADER_DEFAULT = 65536
ALLOWED_METHODS = {"GET", "HEAD"}
FORWARDED_HEADERS = {"user-agent", "accept", "range"}


def target_url(target: str) -> tuple[str, int, str]:
    """Return (host, port, origin-form path) for an absolute https URL."""
    try:
        parsed = urllib.parse.urlsplit(target)
    except ValueError as exc:
        raise BridgeError(400, "malformed target URL") from exc
    if parsed.scheme.lower() != "https":
        raise BridgeError(400, "target must be an absolute https URL")
    if parsed.username or parsed.password:
        raise BridgeError(400, "credentials in target URL are not allowed")
    if parsed.fragment:
        raise BridgeError(400, "fragment in target URL is not allowed")
    host = parsed.hostname
    if not host:
        raise BridgeError(400, "target URL has no host")
    try:
        port = parsed.port or 443
    except ValueError as exc:
        raise BridgeError(400, "target URL has a bad port") from exc
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    return host, port, path


def check_host_header(headers, host: str, port: int) -> None:
    values = header_values(headers, "host")
    if len(values) != 1:
        raise BridgeError(400, "exactly one Host header is required")
    value = values[0]
    try:
        parsed = urllib.parse.urlsplit("//" + value)
    except ValueError as exc:
        raise BridgeError(400, "malformed Host header") from exc
    if (parsed.hostname or "").lower() != host.lower():
        raise BridgeError(400, "Host header does not match target")
    if parsed.port not in (None, port):
        raise BridgeError(400, "Host header port does not match target")


def check_no_body(headers) -> None:
    if header_get(headers, "transfer-encoding"):
        raise BridgeError(400, "request bodies are not supported")
    lengths = header_values(headers, "content-length")
    if len(lengths) > 1:
        raise BridgeError(400, "duplicate Content-Length")
    if lengths and lengths[0] != "0":
        raise BridgeError(400, "request bodies are not supported")


def address_allowed(ip, nets) -> bool:
    return ip.is_global or any(ip in net for net in nets)


def resolve(host: str, port: int, nets) -> list[tuple[int, tuple]]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise BridgeError(502, "cannot resolve target") from exc
    if not infos:
        raise BridgeError(502, "cannot resolve target")
    out = []
    for family, _, _, _, sockaddr in infos:
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except ValueError as exc:
            raise BridgeError(502, "bad target address") from exc
        if not address_allowed(ip, nets):
            raise BridgeError(403, "target address is not allowed")
        out.append((family, sockaddr))
    return out


def connect(host: str, port: int, args) -> socket.socket:
    addrs = resolve(host, port, args.allow_nets)
    last: OSError | None = None
    for family, sockaddr in addrs:
        raw = socket.socket(family, socket.SOCK_STREAM)
        raw.settimeout(args.connect_timeout)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            raw.connect(sockaddr)
            return raw
        except OSError as exc:
            last = exc
            raw.close()
    raise BridgeError(502, f"cannot connect: {last}" if last else "cannot connect")


def forward(client: socket.socket, addr: tuple, args, context: ssl.SSLContext) -> None:
    peer = f"{addr[0]}:{addr[1]}"
    if args.allow_peer and addr[0] != args.allow_peer:
        raise BridgeError(403, "peer is not allowed")
    client.settimeout(args.idle_timeout or None)
    head, _rest = read_request_head(client, args.max_header)
    method, target, _version, headers = parse_request_head(head)
    if method not in ALLOWED_METHODS:
        raise BridgeError(405, "only GET and HEAD are supported")
    host, port, path = target_url(target)
    check_host_header(headers, host, port)
    check_no_body(headers)
    if args.allow_host and host.lower() not in args.allow_host:
        raise BridgeError(403, "target host is not allowed")

    upstream = connect(host, port, args)
    tls = None
    try:
        try:
            tls = context.wrap_socket(upstream, server_hostname=host)
        except ssl.SSLError as exc:
            raise BridgeError(502, "upstream TLS failed") from exc
        tls.settimeout(args.idle_timeout or None)
        out = [(name, value) for name, value in headers
               if name.lower() in FORWARDED_HEADERS]
        host_header = host if ":" not in host else f"[{host}]"
        if port != 443:
            host_header = f"{host_header}:{port}"
        out.insert(0, ("Host", host_header))
        out.append(("Accept-Encoding", "identity"))
        out.append(("Connection", "close"))
        tls.sendall(build_request_head(method, path, "HTTP/1.1", out))
        deadline = (time.monotonic() + args.total_timeout
                    if args.total_timeout else None)
        received = relay(tls, client, f"peer={peer} upstream>client",
                         args.idle_timeout, deadline)
        log(f"fetch peer={peer} host={host} bytes={received}")
    finally:
        closing = tls if tls is not None else upstream
        try:
            closing.close()
        except OSError:
            pass


class Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        server = self.server
        if not server.slots.acquire(blocking=False):
            send_error(self.request, 503, "busy")
            return
        try:
            try:
                forward(self.request, self.client_address, server.args,
                        server.context)
            except BridgeError as exc:
                log(f"reject peer={self.client_address[0]}:{self.client_address[1]} "
                    f"status={exc.status} reason={exc.reason}")
                send_error(self.request, exc.status, exc.reason)
            except (OSError, TimeoutError) as exc:
                log(f"connection peer={self.client_address[0]} failed: {exc}")
            except Exception as exc:  # keep the proxy alive
                log(f"connection peer={self.client_address[0]} internal error: "
                    f"{type(exc).__name__}")
                send_error(self.request, 500, "internal error")
        finally:
            server.slots.release()


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def __init__(self, address, args, context):
        self.args = args
        self.context = context
        self.slots = threading.BoundedSemaphore(args.max_connections)
        super().__init__(address, Handler)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bind", default=os.environ.get("HTTPS_PROXY_BIND",
                                                     "192.168.200.1"))
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("HTTPS_PROXY_PORT", "8444")))
    ap.add_argument("--allow-peer", default=os.environ.get("HTTPS_PROXY_PEER",
                                                           "192.168.200.2"),
                    help="only accept this client address; empty accepts any")
    ap.add_argument("--allow-host", action="append", default=[],
                    help="target hostname allowed (repeatable); default any")
    ap.add_argument("--allow-cidr", action="append", default=[],
                    help="permit an internal target range (repeatable)")
    ap.add_argument("--ca-file", default=os.environ.get("HTTPS_PROXY_CA_FILE"),
                    help="optional CA bundle for upstream certificates")
    ap.add_argument("--max-header", type=int, default=MAX_HEADER_DEFAULT)
    ap.add_argument("--max-connections", type=int, default=8)
    ap.add_argument("--connect-timeout", type=float, default=15.0)
    ap.add_argument("--idle-timeout", type=float, default=60.0)
    ap.add_argument("--total-timeout", type=float, default=300.0)
    args = ap.parse_args(argv)
    args.allow_host = {value.lower() for value in args.allow_host}
    try:
        args.allow_nets = [ipaddress.ip_network(value, strict=False)
                           for value in args.allow_cidr]
    except ValueError as exc:
        raise SystemExit(f"invalid --allow-cidr: {exc}") from exc
    return args


def validate_args(args: argparse.Namespace) -> None:
    if not 0 < args.port < 65536:
        raise SystemExit("--port must be between 1 and 65535")
    if args.max_header < 1024:
        raise SystemExit("--max-header must be at least 1024")
    if not 1 <= args.max_connections <= 1024:
        raise SystemExit("--max-connections must be between 1 and 1024")
    if not 0 < args.connect_timeout <= 86400:
        raise SystemExit("--connect-timeout must be in (0, 86400]")
    for name in ("idle_timeout", "total_timeout"):
        if not 0 <= getattr(args, name) <= 86400:
            raise SystemExit(f"--{name.replace('_', '-')} must be in [0, 86400]")
    if args.idle_timeout and args.connect_timeout > args.idle_timeout:
        raise SystemExit("--connect-timeout must not exceed --idle-timeout")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    validate_args(args)
    context = ssl.create_default_context(cafile=args.ca_file)
    server = Server((args.bind, args.port), args, context)
    log(f"listening {args.bind}:{args.port} https peer={args.allow_peer or '*'}"
        f" hosts={len(args.allow_host) or 'any'}"
        f" extra_nets={len(args.allow_nets)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
