# HTTPS fetch proxy

The z/VM 6.3 guest cannot complete a modern TLS handshake (TLS 1.2 ceiling,
no SNI or ECDHE). `https_proxy.py` runs on the workstation, terminates TLS
there, and speaks plain HTTP to the guest. The guest only needs `HTTPGET`.

This is separate from `github_tls_bridge.py`: the bridge enforces GitHub
smart-HTTP policy and credentials. This proxy fetches arbitrary public HTTPS
resources with GET and HEAD.

## Run

```sh
.venv/bin/python https_proxy.py \
  --bind 192.168.200.1 --port 8444 \
  --allow-peer 192.168.200.2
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

## Wire protocol

The guest sends an absolute-form request to the proxy:

```http
GET https://example.com/path?q=1 HTTP/1.1
Host: example.com
```

The proxy checks that `Host` matches the target, resolves the target, verifies
that every resolved address is allowed, connects with SNI and certificate
verification, and forwards an origin-form request upstream:

```http
GET /path?q=1 HTTP/1.1
Host: example.com
Accept-Encoding: identity
Connection: close
```

Only `User-Agent`, `Accept`, and `Range` are copied from the guest. Credentials
and cookies are not forwarded.

## Safety rails

| Rail | Default | Override |
|---|---|---|
| Listen address | tunnel IP `192.168.200.1:8444` | `--bind`, `--port` |
| Client | guest peer only | `--allow-peer ""` accepts any |
| Target address | public (`ipaddress.is_global`) | `--allow-cidr 10.0.0.0/8` |
| Target host | any public host | `--allow-host example.com` |
| Methods | GET, HEAD | not configurable |
| Request body | refused | not configurable |
| TLS verification | required | `--ca-file` for a private CA |

The proxy resolves the name, checks the resolved addresses, and connects to a
checked address, so a DNS answer that changes later cannot redirect the
connection to a private address. It does not follow redirects itself.

## Limits

- GET and HEAD only; no POST or PUT.
- Responses are streamed unchanged. `HTTPGET` still treats the body as text
  and translates it to EBCDIC, so binary downloads are not supported yet.
- No per-request authentication token. Access control is the tunnel address
  and the allowed peer.
- Upstream timeouts default to 15 s connect, 60 s idle, 300 s total.

## Tests

```sh
.venv/bin/python -m unittest -q test_https_proxy
```

The suite starts a local TLS server with a throwaway certificate and checks
GET, HEAD, redirect-free relay, body rejection, Host mismatch, method
rejection, peer rejection, host allowlisting, and the private-address guard.
