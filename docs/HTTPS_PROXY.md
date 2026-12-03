# HTTPS proxy

The z/VM 6.3 guest cannot complete a modern TLS handshake (TLS 1.2 ceiling,
no SNI or ECDHE). `https_proxy.py` runs on the workstation, terminates TLS
there, and speaks plain HTTP to the guest. The guest needs only `HTTPGET` or
the cms-git client.

This is separate from `github_tls_bridge.py`: the bridge enforces GitHub
smart-HTTP policy and credentials. This proxy fetches arbitrary public HTTPS
resources with GET, HEAD, and POST.

## Run

```sh
.venv/bin/python https_proxy.py \
  --bind 192.168.200.1 --port 8444 \
  --allow-peer 192.168.200.2
```

For cms-git push, add `--forward-authorization` so the guest-supplied GitHub
credential reaches the target. For large packs, raise `--total-timeout`.

```sh
.venv/bin/python https_proxy.py \
  --bind 192.168.200.1 --port 8444 --allow-peer 192.168.200.2 \
  --forward-authorization --max-body 1073741824 --total-timeout 3600
```

Defaults match the tunnel: bind `192.168.200.1:8444`, accept only the guest
peer `192.168.200.2`, verify upstream certificates, and allow any host that
resolves to a public address.

## Guest use

```text
HTTPGET https://example.com/ -p 192.168.200.1:8444 -o EXAMPLE.HTML
HTTPGET https://api.github.com/ -p 192.168.200.1:8444 -o GHAPI.JSON
```

`-p` defaults to port `8444` if omitted. Redirects are followed by `HTTPGET`;
the proxy relays the 3xx response unchanged.

cms-git now defaults to `192.168.200.1:8444` in `GIT.EXEC` (`readbridge`).
Override with one `GITBRIDG CONFIG` record:

```text
BRIDGE 192.168.200.1 8444
```

## Wire protocol

The guest may send an absolute-form request:

```http
GET https://example.com/path?q=1 HTTP/1.1
Host: example.com
```

It may also send an origin-form request whose `Host` header names the target,
which is what cms-git does:

```http
GET /owner/repo.git/info/refs?service=git-upload-pack HTTP/1.1
Host: github.com
```

The proxy checks the target, resolves it, verifies that every resolved address
is allowed, connects with SNI and certificate verification, and forwards an
origin-form request upstream:

```http
GET /path?q=1 HTTP/1.1
Host: example.com
Accept-Encoding: identity
Connection: close
```

Only `User-Agent`, `Accept`, `Range`, and `Content-Type` are copied from the
guest. `Authorization` is copied only with `--forward-authorization`. Cookies
are never forwarded.

POST bodies use `Content-Length`; chunked request bodies are refused. The
proxy streams the body upstream without buffering it whole and caps it with
`--max-body` (default 256 MiB).

## Safety rails

| Rail | Default | Override |
|---|---|---|
| Listen address | tunnel IP `192.168.200.1:8444` | `--bind`, `--port` |
| Client | guest peer only | `--allow-peer ""` accepts any |
| Target address | public (`ipaddress.is_global`) | `--allow-cidr 10.0.0.0/8` |
| Target host | any public host | `--allow-host example.com` |
| Methods | GET, HEAD, POST | not configurable |
| Request body | Content-Length, capped | `--max-body` |
| Guest Authorization | dropped | `--forward-authorization` |
| TLS verification | required | `--ca-file` for a private CA |

The proxy resolves the name, checks the resolved addresses, and connects to a
checked address, so a DNS answer that changes later cannot redirect the
connection to a private address. It does not follow redirects itself.

## Limits

- GET, HEAD, and POST only; no PUT or DELETE.
- Chunked request bodies are refused.
- Responses are streamed unchanged. `HTTPGET` translates text to EBCDIC by
  default; `HTTPGET -b` writes the body bytes unchanged, so binary downloads
  are supported. Binary output is split into 32768-byte CMS records.
- No per-request authentication token. Access control is the tunnel address
  and the allowed peer.
- Upstream timeouts default to 15 s connect, 60 s idle, 300 s total.

## Tests

```sh
.venv/bin/python -m unittest -q test_https_proxy
```

The suite starts a local TLS server with a throwaway certificate and checks
GET, HEAD, POST, origin-form requests, body rejection, body-size refusal,
Authorization forwarding, Host mismatch, method rejection, peer rejection,
host allowlisting, and the private-address guard.
